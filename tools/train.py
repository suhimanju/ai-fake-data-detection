"""
Train and validate a detector for one data type.

    python -m tools.train --datasets hackathon-videos                 # train on one dataset (its real and fake files)
    python -m tools.train --datasets part1,part2 --modality video     # combine several datasets
    python -m tools.train --datasets big --max-per-class 200          # a partial set: 200 real + 200 fake files
    python -m tools.train --datasets pics --modality image            # also audio, text
    python -m tools.train --datasets x --no-clip                      # forensic measurements only (no deep model)
    (the old names still work: --data train / --data sample)

Everything it produces goes to models/<type>/ (JSON reports, charts, the trained model).
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work


import argparse
import hashlib
import os
import json
import sys
import time

try:
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.metrics import log_loss, roc_auc_score
    from sklearn.model_selection import StratifiedKFold
except ImportError as _e:  # e.g. Windows Smart App Control blocked a library file
    from aivd.compat import explain_import_error
    explain_import_error(_e, "training")

from aivd import __version__
from aivd.config import get_settings, save_json
from aivd.detector import Detector
from aivd.evaluation import embedding_map, metrics_at, noun, save_plots, threshold_table
from aivd.extract import extract_item
from aivd.features import feature_catalog, load_extractors
from aivd.models import DESCRIPTIONS, build
from aivd import model_registry
from aivd.organize import LEGACY_TASKS, _quick_hash, manifest_files, organize


def fingerprint(s, extractors, modality):
    key = json.dumps({"m": modality, "f": [e.name for e in extractors], "n": s.sampling, "clip": s.clip["model_name"],
                      "audio": s.audio.get("embedding_model"), "text": s.text.get("perplexity_model")},
                     sort_keys=True)
    return hashlib.md5(key.encode()).hexdigest()[:10]


EXPLANATION_SCOPE = {
    "SHAP": "explains the forensic branch only (the hand-built measurements and the Random Forest or other "
            "forensic model): which measurements pushed p_fake up or down",
    "Frame scores and occlusion heatmap": "explain the pretrained-model branch: which sampled frames and which "
                                          "regions of a frame raised the AI score (a Grad-CAM-style map made by "
                                          "covering parts of the frame)",
    "Final p_fake": "the weighted blend of both branches, then calibrated; neither explanation alone covers it",
}

NO_DATA = 3        # exit code: no (or too few) labelled training files yet
MODEL_FAILED = 4   # exit code: the chosen pretrained model could not be loaded


def collect_files(datasets, modality, max_per_class=None, seed=42):
    """Labelled files of every chosen dataset (duplicates across datasets removed), optionally a random
    partial set of max_per_class real + max_per_class fake files. Returns (real, fake, origin, info)."""
    import random
    origin, seen = {}, {}
    real, fake = [], []
    per_ds = {}
    for ds in datasets:
        for lab, bucket in (("real", real), ("fake", fake)):
            n = 0
            for p in manifest_files(ds, modality, lab):
                h = _quick_hash(p)
                if h in seen:
                    continue
                seen[h] = p
                origin[p] = (ds, h)
                bucket.append(p)
                n += 1
            per_ds.setdefault(ds, {})[lab] = n
    info = {"available": {"real": len(real), "fake": len(fake)}, "per_dataset": per_ds, "partial": False}
    if max_per_class and (len(real) > max_per_class or len(fake) > max_per_class):
        rnd = random.Random(seed)
        real = sorted(rnd.sample(real, min(max_per_class, len(real))), key=lambda p: p.name)
        fake = sorted(rnd.sample(fake, min(max_per_class, len(fake))), key=lambda p: p.name)
        info["partial"] = True
        info["max_per_class"] = max_per_class
    return real, fake, origin, info


def check_data(datasets, modality, s, max_per_class=None, quiet=False):
    """Use only the labelled files the organiser took from data/raw/<dataset> (listed in its manifest)."""
    real_f, fake_f = s.label_folders(modality)
    real, fake, origin, info = collect_files(datasets, modality, max_per_class, s.models.get("random_seed", 42))
    need = max(1, int(s.models.get("min_files_per_class", 1)))
    names = ", ".join(datasets)
    if not quiet:
        extra = (f" (partial set: {len(real)} + {len(fake)} of {info['available']['real']} + {info['available']['fake']})"
                 if info["partial"] else "")
        print(f"Found {len(real)} real and {len(fake)} fake {modality} files in: {names}{extra}")
    if len(real) >= need and len(fake) >= need:
        return real, fake, origin, info
    if datasets == ["sample"]:
        print(f"[skip] The sample set has {len(real)} real and {len(fake)} fake {modality} files - too few to train "
              f"(at least {need} of each are needed). Training skipped.")
        sys.exit(0)
    print(f"""
[next step] Not enough labelled {modality} files to train yet: {len(real)} real and {len(fake)} fake
(at least {need} of each are needed). Datasets used: {names}
  What the app looks for: folders named like {real_f} (real) and {fake_f} (AI-generated), a labels.csv with the
  columns filename,label, or real / fake / ai in the file names. Files without a label cannot be trained on.
  Add data in the app: Datasets -> choose or create a dataset -> drop the files or ZIPs there (any nesting works).
  From the command line: python client/aivd_client.py train-from <folder or zip> --dataset <name>
  Check the folder names in configs/dataset_rules.json if you use other words.""")
    sys.exit(NO_DATA)


def _workers(n_files):
    """Files measured at once: AIVD_TRAIN_WORKERS (or AIVD_PREDICT_WORKERS), or automatic (half the cores, at most 4)."""
    v = os.environ.get("AIVD_TRAIN_WORKERS") or os.environ.get("AIVD_PREDICT_WORKERS") or "auto"
    if v.isdigit():
        return max(1, int(v))
    return 1 if n_files < 8 else max(1, min(4, (os.cpu_count() or 2) // 2))


def _slim(it):
    """What training needs from one measured file. The per-frame CLIP vectors and everything else is dropped, so memory
    stays small however many files there are (100,000 files = a few hundred MB, not many GB)."""
    emb = {}
    for k, v in (it.get("embeddings") or {}).items():
        try:
            emb[k] = {"mean": np.asarray(v["mean"], dtype=np.float32)}
        except Exception:  # noqa: BLE001
            pass
    return {"filename": it["filename"], "path": it.get("path"), "modality": it.get("modality"), "meta": it["meta"],
            "features": it["features"], "embeddings": emb, "errors": list(it.get("errors") or [])}


class FeatureCache:
    """The measurements already taken, kept in small numbered files (shards) next to the model.
    * Only NEW measurements are written, so saving 100,000 files never rewrites the old ones (no slow-down).
    * A shard is written to a temporary file first and then swapped in, so a stop at any moment loses nothing.
    * A damaged shard is set aside on its own; the rest is still used. The cache only saves time: when anything is
      wrong, files are simply measured again, so training never fails because of it.
    * A stopped training continues where it stopped: finished files are never measured twice."""

    def __init__(self, out_dir):
        self.dir = out_dir / "feature_cache"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data, self.new, self.last_flush = {}, {}, time.time()
        legacy = out_dir / "feature_cache.joblib"
        if legacy.exists():
            self._merge(legacy)
        for f in sorted(self.dir.glob("part-*.joblib")):
            self._merge(f)
        self.n_shards = len(list(self.dir.glob("part-*.joblib")))

    def _merge(self, f):
        try:
            d = joblib.load(f)
            if not isinstance(d, dict):
                raise ValueError("not a cache")
            self.data.update({k: _slim(v) for k, v in d.items()})
        except Exception as e:  # noqa: BLE001  (EOFError, UnpicklingError, MemoryError, ValueError ...)
            bad = f.with_name(f.name + ".damaged")
            try:
                f.replace(bad)
            except OSError:
                pass
            print(f"[warning] a part of the feature cache was damaged ({type(e).__name__}) and is ignored; "
                  f"those files are measured again. Kept as {bad.name}.", flush=True)

    def __contains__(self, k):
        return k in self.data

    def __getitem__(self, k):
        return self.data[k]

    def add(self, k, item):
        self.data[k] = item
        self.new[k] = item

    def flush(self, force=False, every=500, seconds=120):
        if not self.new or not (force or len(self.new) >= every or time.time() - self.last_flush > seconds):
            return
        self.n_shards += 1
        path = self.dir / f"part-{self.n_shards:06d}.joblib"
        tmp = path.with_name(path.name + ".tmp")
        try:
            joblib.dump(self.new, tmp)
            os.replace(tmp, path)
            self.new = {}
        except OSError as e:                      # a full disk must not stop training: keep going, try again later
            print(f"[warning] could not save the feature cache ({e}); training continues", flush=True)
        self.last_flush = time.time()


def gather(datasets, modality, files, extractors, s, out_dir):
    """Measure every file: several workers read files at the same time, the pretrained model (CLIP) then runs on many
    files in one batch, and the next batch is read while the current one is processed. Same numbers as one file at a
    time, much faster on a CPU, and the memory stays flat however large the data is."""
    from concurrent.futures import ThreadPoolExecutor

    from aivd.extract import extract_parts
    real, fake, origin = files
    cache = FeatureCache(out_dir)
    fp = fingerprint(s, extractors, modality)
    jobs = [(p, 0) for p in real] + [(p, 1) for p in fake]
    n = len(jobs)
    keys, failed = {}, []
    for p, lab in jobs:
        try:
            st = p.stat()
            keys[p] = f"{origin[p][0]}/{lab}/{p.name}/{st.st_size}/{int(st.st_mtime)}/{fp}"
        except OSError as e:
            failed.append(p.name)
            print(f"  [warning] cannot read {p.name}: {e}", flush=True)
    todo = [p for p, _ in jobs if p in keys and keys[p] not in cache]
    print(f"  {n} files: {n - len(todo) - len(failed)} already measured (cache), {len(todo)} to measure", flush=True)
    clip = next((e for e in extractors if getattr(e, "embedding_key", "") == "clip" and hasattr(e, "pixel_values")), None)
    emb_key = next((e.embedding_key for e in extractors if e.kind == "embedding"), None)
    workers, chunk_n = _workers(len(todo)), 64
    every = 1 if len(todo) <= 200 else 25 if len(todo) <= 5000 else 100
    t0, done = time.time(), 0

    def measure(p):
        try:
            item, pix = extract_parts(p, extractors, modality=modality, defer=clip)
            return p, item, pix, None
        except Exception as e:  # noqa: BLE001  - one unreadable file never stops the training
            return p, None, None, e

    def embed(results):
        group = [r for r in results if r[3] is None and r[2] is not None]
        if not group:
            return
        try:
            import torch
            emb = clip.embed_pixels(torch.cat([r[2] for r in group], dim=0)).astype(np.float32)
            pos = 0
            for r in group:
                k = len(r[2])
                mean = emb[pos:pos + k].mean(axis=0)
                pos += k
                r[1]["embeddings"]["clip"] = {"mean": (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float32)}
        except Exception:  # noqa: BLE001  - fall back to one file at a time (also when memory is short for a batch)
            for r in group:
                try:
                    fr = clip.embed_pixels(r[2]).astype(np.float32)
                    mean = fr.mean(axis=0)
                    r[1]["embeddings"]["clip"] = {"mean": (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float32)}
                except Exception as e:  # noqa: BLE001
                    r[1]["errors"].append(f"clip_embedding: {type(e).__name__}: {e}")

    pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 else None
    chunks = [todo[i:i + chunk_n] for i in range(0, len(todo), chunk_n)]
    submit = (lambda ch: [pool.submit(measure, p) for p in ch]) if pool else (lambda ch: [measure(p) for p in ch])
    resolve = (lambda fs: [f.result() for f in fs]) if pool else (lambda fs: fs)
    try:
        # keep the readers busy: up to `ahead` batches are being measured while the model works on the current one
        # (videos hold many frames per file, so they keep only one batch ahead to bound memory)
        ahead = 0 if not pool else 1 if modality == "video" else 2
        from collections import deque
        queue, nxt_i = deque(), 0
        for k in range(len(chunks)):
            while nxt_i < len(chunks) and len(queue) < ahead + 1:
                queue.append(submit(chunks[nxt_i])); nxt_i += 1
            cur = queue.popleft()
            results = resolve(cur)
            embed(results)
            for p, item, pix, err in results:
                done += 1
                if err is not None or item is None:
                    failed.append(p.name)
                    print(f"  [{done:3d}/{len(todo)}] {p.name[:48]:48s} FAILED ({err})", flush=True)
                    continue
                if emb_key and emb_key not in item["embeddings"]:
                    failed.append(p.name)                      # a file without its model fingerprint cannot be used for training
                    print(f"  [{done:3d}/{len(todo)}] {p.name[:48]:48s} FAILED (no model fingerprint: {item['errors'][-1:]})", flush=True)
                    continue
                cache.add(keys[p], _slim(item))
                if done % every == 0 or done == len(todo):
                    print(f"  [{done:3d}/{len(todo)}] {p.name[:48]:48s} ok  ~{(time.time() - t0) / done * (len(todo) - done) / 60:.1f} min left", flush=True)
            cache.flush()
    finally:
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
        cache.flush(force=True)                                # whatever was measured is kept, even if the run is stopped
    items, y, used = [], [], []
    bad = set(failed)
    for p, lab in jobs:
        if p in keys and keys[p] in cache and p.name not in bad and (not emb_key or emb_key in cache[keys[p]]["embeddings"]):
            items.append(cache[keys[p]]); y.append(lab); used.append(p)
    if failed:
        print(f"[warning] skipped {len(failed)} unreadable files" + (f": {failed[:20]}" + (" ..." if len(failed) > 20 else "") if failed else ""))
    return items, np.array(y), failed, used


def cv_oof(make, X, y, folds, seed, groups=None):
    """Out-of-fold probabilities. With `groups` (files of one source share a number) no source is ever on both sides
    of a split, which is the honest estimate; without them the split is random and can flatter the model."""
    if folds < 2:
        # Too few files for cross-validation (fewer than 2 of a class): fit and score on the same files.
        # This only proves the pipeline works; the numbers say nothing about real accuracy.
        return make().fit(X, y).predict_proba(X)[:, 1]
    if groups is not None:
        from sklearn.model_selection import StratifiedGroupKFold
        splits = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed).split(X, y, groups)
    else:
        splits = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed).split(X, y)
    oof = np.zeros(len(y))
    for tr, te in splits:
        m = make().fit(X.iloc[tr] if hasattr(X, "iloc") else X[tr], y[tr])
        oof[te] = m.predict_proba(X.iloc[te] if hasattr(X, "iloc") else X[te])[:, 1]
    return oof


def score(y, p, metric):
    p = np.clip(p, 0.02, 0.98)
    return log_loss(y, p, labels=[0, 1]) if metric == "log_loss" else -roc_auc_score(y, p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", default=None,
                    help="comma-separated dataset ids to train on (default: train). Each is a dataset made in the app "
                         "(Datasets page) or one of the fixed names train / sample")
    ap.add_argument("--data", default=None, help="old name of --datasets (a single dataset)")
    ap.add_argument("--max-per-class", type=int, default=None,
                    help="partial set: use at most this many real and this many AI files (random, repeatable)")
    ap.add_argument("--if-model-fails", default="continue", choices=["stop", "continue"],
                    help="stop (default) = do not train when the chosen pretrained model cannot be loaded, so a model "
                         "is never trained by accident without it; continue = train on the forensic measurements only")
    ap.add_argument("--modality", default=None, help="video (default), image, audio or text")
    ap.add_argument("--no-clip", action="store_true", help="same as --embedding-model none")
    ap.add_argument("--embedding-model", default=None,
                    help="pretrained model id from configs/models.json, or 'none' (default: the data type's default)")
    ap.add_argument("--model-source", default="auto", choices=["auto", "local", "online"],
                    help="local = use the copy in model_store (offline); online = load from Hugging Face; "
                         "auto = local copy if there is one")
    ap.add_argument("--check-data", action="store_true",
                    help="only check that the labelled files are in place (exit code 3 if not), then stop")
    args = ap.parse_args()
    s = get_settings()
    modality = args.modality or s.default_modality
    if modality not in s.modality_specs:
        sys.exit(f"[error] unknown or disabled data type '{modality}'. Enabled: {list(s.modality_specs)}")
    out_dir = s.models_dir_for(modality)
    out_dir.mkdir(parents=True, exist_ok=True)
    seed, metric = s.models["random_seed"], s.models["selection_metric"]

    datasets = [d.strip() for d in (args.datasets or args.data or "train").split(",") if d.strip()]
    print("=" * 72 + f"\nSTEP 1/6  Sorting the data of: {', '.join(datasets)} (files already sorted are skipped)")
    for ds in datasets:
        organize(ds, only_types=[modality])
    files = check_data(datasets, modality, s, args.max_per_class)          # before loading the slow models
    if args.check_data:
        print("[ok] Training files are in place.")
        return
    data_info = files[3]
    files = files[:3]

    print("=" * 72 + "\nSTEP 2/6  Loading feature plug-ins")
    model_id = "none" if args.no_clip else (args.embedding_model or model_registry.default_for(modality) or "none")
    try:
        chosen = model_registry.apply(s, model_id, args.model_source, modality)
    except (KeyError, FileNotFoundError) as e:
        sys.exit(f"[error] {e}")
    print(f"  pretrained model: {chosen['id']}" + (f" ({chosen['source']}: {chosen['ref']})" if chosen["ref"] else
                                                   " (forensic measurements only)"))
    extractors = load_extractors(s, modality, include_embeddings=chosen["id"] != "none")
    wanted = model_registry.FAMILY_PLUGIN.get(chosen["family"]) if chosen["id"] != "none" else None
    if wanted and not any(e.name == wanted for e in extractors):
        msg = (f"The pretrained model '{chosen['id']}' could not be loaded, so training with it is not possible "
               "(see the warning above for the reason; for a download problem see docs/AUTHENTICATION.md).")
        if args.if_model_fails == "stop":
            print(f"\n[error] {msg}\n  Nothing was trained. Fix the model access, or choose 'None (forensic "
                  "measurements only)' / --if-model-fails continue to train without it.")
            sys.exit(MODEL_FAILED)
        print(f"[warning] {msg} Continuing with forensic measurements only, as requested.")
        chosen = {"id": "none", "ref": None, "source": None, "family": None, "requested": chosen["id"]}
    catalog = feature_catalog(extractors)
    emb_ext = next((e for e in extractors if e.kind == "embedding"), None)

    print("=" * 72 + f"\nSTEP 3/6  Extracting features from every {modality} file")
    items, y, failed, used = gather(datasets, modality, files, extractors, s, out_dir)
    origin = files[2]
    excluded = set(s.features.get("exclude_from_model", []))
    feats = [f for f in catalog if f not in excluded]
    no_meta = [f for f in feats if catalog[f][1] not in ("File property", "Image provenance")] or feats
    X = pd.DataFrame([it["features"] for it in items]).reindex(columns=feats)
    E = np.stack([it["embeddings"][emb_ext.embedding_key]["mean"] for it in items]) if emb_ext else None
    if len(y) == 0 or len(np.bincount(y, minlength=2)) < 2 or np.bincount(y, minlength=2).min() == 0:
        sys.exit("[error] after measuring, no files of one class could be used (all were unreadable or missing). "
                 f"Skipped: {len(failed)}. See the warnings above; fix or replace those files and train again.")
    folds = int(min(s.models["cv_folds"], np.bincount(y).min()))
    if len(y) > 50000 and folds > 3:
        folds = 3
        print(f"  [info] {len(y)} files: using 3-fold cross-validation to keep the training time reasonable.", flush=True)

    if folds < 2:
        print("=" * 72 + "\nSTEP 4/6  Comparing algorithms - [warning] only 1 file in a class, so no cross-validation:\n"
              "          scores below are measured on the training files themselves and mean nothing.\n"
              "          This run only proves the app works end to end.")
    else:
        print("=" * 72 + f"\nSTEP 4/6  Comparing algorithms with {folds}-fold stratified cross-validation")
    # ---- data preparation core (Team Phoenix): fingerprints, data audit, leakage-free source groups
    from aivd.data_audit import audit
    from aivd.grouping import sensitivity, source_groups
    names = [it["filename"] for it in items]
    G = s.grouping
    PH, FE = None, None
    fp_info = {"note": f"keyframe fingerprints are only taken for video and image files (this is {modality})"}
    if modality in ("video", "image"):
        print("  [data audit] fingerprinting the middle keyframe of every file (pHash + frozen ResNet-18)", flush=True)
        try:
            from aivd.source_fingerprint import compute_fingerprints
            PH, FE, fp_info = compute_fingerprints(used, modality, s, out_dir)
            print(f"  [data audit] fingerprints ready ({fp_info.get('cache_hits', 0)} from cache, "
                  f"{fp_info.get('seconds', 0)} s; ResNet-18: {'yes' if FE is not None else 'no'})", flush=True)
        except Exception as e:  # noqa: BLE001  - the audit helps, it must never stop training
            fp_info = {"note": f"fingerprints failed ({type(e).__name__}: {e}); file names are used for grouping"}
            print(f"  [warning] {fp_info['note']}", flush=True)
    audit_info = audit(items, y, names, PH, FE, s)
    for msg in audit_info.get("warnings", []):
        print(f"  [data audit] {msg}", flush=True)
    gargs = {"min_groups": int(G["min_groups_per_class"]), "max_group_share": float(G["max_group_share"]),
             "phashes": PH, "phash_max": int(G["phash_max_distance"])}
    if FE is not None:
        groups, group_info = source_groups(names, FE, y, sim_threshold=float(G["cosine_threshold"]), **gargs)
    else:   # no ResNet-18 fingerprint: file names, pHash and (as before v3.6) the training model's embedding
        groups, group_info = source_groups(names, E, y, **gargs)
    group_info["fingerprints"] = fp_info
    if group_info.get("fallback") or folds < 2:
        groups = None
        print(f"  [info] validation split: random ({group_info.get('note') or 'too few files'})", flush=True)
    else:
        print(f"  [info] validation split: grouped by source - {group_info['n_groups']} groups for {len(y)} files "
              f"(largest {group_info['largest_group']}; {group_info['method']}), so no source is on both sides.", flush=True)
    comparison, oof = [], {}
    best = {}
    for branch, cands, data in [("forensic", s.models["forensic_candidates"], X),
                                ("embedding", s.models["embedding_candidates"] if E is not None else [], E)]:
        for name in cands:
            p = cv_oof(lambda: build(name, branch, seed, len(y)), data, y, folds, seed, groups)
            m = metrics_at(y, p)
            comparison.append({"branch": branch, "model": name, "AUC": round(m["AUC"], 4),
                               "LogLoss": round(m["LogLoss"], 4), "Accuracy": round(m["Accuracy"], 4),
                               "F1": round(m["F1"], 4)})
            print(f"  {branch:9s} {name:20s} AUC={m['AUC']:.3f}  LogLoss={m['LogLoss']:.3f}  Acc={m['Accuracy']:.3f}")
            if branch not in best or score(y, p, metric) < best[branch][2]:
                best[branch] = (name, p, score(y, p, metric))
    for c in comparison:
        c["selected"] = best.get(c["branch"], (None,))[0] == c["model"]
    oof["forensic"] = best["forensic"][1]
    oof["forensic_no_meta"] = cv_oof(lambda: build(best["forensic"][0], "forensic", seed, len(y)), X[no_meta], y, folds, seed, groups)
    w = 1.0
    if "embedding" in best:
        oof["embedding"] = best["embedding"][1]
        grid = {round(g, 1): score(y, g * oof["forensic"] + (1 - g) * oof["embedding"], metric)
                for g in np.arange(0, 1.01, 0.1)}
        w = min(grid, key=grid.get)
        oof["combined"] = w * oof["forensic"] + (1 - w) * oof["embedding"]
    else:
        oof["combined"] = oof["forensic"]
    # ---- calibration (Platt / isotonic vs none, chosen on the same folds) and the error-cost policy
    from aivd.calibration import calibrate, cost_policy, reliability
    from aivd.evaluation import calibration_plot, cost_plot
    raw = oof["combined"]
    calibrator, cal_report, calibrated = calibrate(y, raw, folds, seed, groups, tuple(s.calibration["methods"]),
                                                   int(s.calibration["bins"]))
    if cal_report["chosen"] != "none":
        oof["combined_raw"] = raw
        oof["combined"] = np.asarray(calibrated, dtype=float)
    print(f"  [calibration] " + ", ".join(f"{m}: Brier {r['brier']:.3f} ECE {r['ece']:.3f}"
                                          for m, r in cal_report["methods"].items() if "brier" in r)
          + f" -> using {cal_report['chosen']}", flush=True)
    policy = cost_policy(y, oof["combined"], float(s.costs["false_negative"]), float(s.costs["false_positive"]),
                         s.verdict["real_below"], s.verdict["ai_above"])
    print(f"  [cost] a missed fake costs {policy['cost_false_negative']:g}, a false alarm {policy['cost_false_positive']:g}: "
          f"lowest-cost single threshold {policy['best_threshold']:.2f}; with the uncertain band "
          f"{policy['three_tier']['review_share']:.0%} of files go to human review", flush=True)
    results = {k: {m: round(v, 4) if isinstance(v, float) else v for m, v in metrics_at(y, p).items()}
               for k, p in oof.items()}
    # the same chosen models with a plain random split: if this is much higher, the model was remembering sources
    random_split = None
    if groups is not None:
        pf = cv_oof(lambda: build(best["forensic"][0], "forensic", seed, len(y)), X, y, folds, seed)
        pr = pf if "embedding" not in best else w * pf + (1 - w) * cv_oof(
            lambda: build(best["embedding"][0], "embedding", seed, len(y)), E, y, folds, seed)
        random_split = {m: round(v, 4) if isinstance(v, float) else v for m, v in metrics_at(y, pr).items()}
        random_split["AUC_gap_vs_grouped"] = round(random_split["AUC"] - results.get("combined_raw", results["combined"])["AUC"], 4)
        print(f"  [check] random-split AUC {random_split['AUC']:.3f} vs grouped {results['combined']['AUC']:.3f} "
              f"(gap {random_split['AUC_gap_vs_grouped']:+.3f}; a large gap means sources leak across a random split)", flush=True)

    # ---- how much do the grouping thresholds matter? (pHash bits x cosine), grouped AUC of the chosen forensic model
    sens = []
    if folds >= 2 and (PH is not None or FE is not None):
        try:
            for r in sensitivity(names, FE if FE is not None else E, y, PH, G["sensitivity_phash"],
                                 G["sensitivity_cosine"] if FE is not None else [0.97],
                                 float(G["max_group_share"]), int(G["min_groups_per_class"])):
                g_r = r.pop("groups")
                auc_r = None
                if not r["fallback"]:
                    p_r = cv_oof(lambda: build(best["forensic"][0], "forensic", seed, len(y)), X, y, folds, seed, g_r)
                    auc_r = round(float(metrics_at(y, p_r)["AUC"]), 4)      # same metric as the comparison above
                r["grouped_auc_forensic"] = auc_r
                r["groups_per_class"] = list(r["groups_per_class"] or [])
                sens.append(r)
            aucs = [r["grouped_auc_forensic"] for r in sens if r["grouped_auc_forensic"] is not None]
            if aucs:
                print(f"  [check] grouping thresholds: grouped forensic AUC ranges {min(aucs):.3f}-{max(aucs):.3f} "
                      f"over {len(sens)} settings (pHash {G['sensitivity_phash']} bits x cosine "
                      f"{G['sensitivity_cosine']})", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  [warning] threshold sensitivity check skipped ({type(e).__name__}: {e})", flush=True)

    print("=" * 72 + f"\nSTEP 5/6  Training the final model on all {noun(modality)}")
    fm = build(best["forensic"][0], "forensic", seed, len(y)).fit(X, y)
    em = build(best["embedding"][0], "embedding", seed, len(y)).fit(E, y) if "embedding" in best else None
    det = Detector(fm, best["forensic"][0], feats, catalog, em, best.get("embedding", (None,))[0],
                   emb_ext.embedding_key if emb_ext else "clip", w,
                   background=X.sample(min(50, len(X)), random_state=0), modality=modality)
    det.calibrator = calibrator
    det.save(out_dir / "detector.joblib")
    importance = det.global_importance(items)
    extra = {}
    rf = fm[-1]
    if hasattr(rf, "oob_score_"):
        extra["random_forest_oob_accuracy"] = round(float(rf.oob_score_), 4)
    if type(rf).__name__ == "DecisionTreeClassifier":
        from sklearn.tree import export_text
        extra["decision_tree_rules"] = export_text(rf, feature_names=feats, max_depth=4)

    print("=" * 72 + f"\nSTEP 6/6  Writing reports and charts to {out_dir}")
    save_plots(y, oof, importance, comparison, out_dir, modality)
    curves = {"Before calibration": reliability(y, raw, int(s.calibration["bins"]))}
    if cal_report["chosen"] != "none":
        curves[f"After {cal_report['chosen']} calibration"] = reliability(y, oof["combined"], int(s.calibration["bins"]))
    calibration_plot(y, curves, out_dir)
    cost_plot(policy, out_dir)
    purity = embedding_map(E, y, out_dir, s.evaluation["kmeans_clusters"]) if E is not None else None

    rows = []
    for it, lab, pc in zip(items, y, oof["combined"]):
        meta = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in it["meta"].items()}
        rows.append({"filename": it["filename"], "label": "AI" if lab else "Real", **meta,
                     "oof_p_fake": round(float(pc), 4)})
    pd.DataFrame(rows).to_csv(out_dir / "dataset_summary.csv", index=False)
    importance.to_csv(out_dir / "feature_importance.csv", index=False)

    validation = {
        "trained_at": time.strftime("%Y-%m-%d %H:%M"), "data": ", ".join(datasets), "datasets": datasets,
        "data_selection": data_info, "modality": modality,
        "n_videos": int(len(y)), "n_real": int((y == 0).sum()), "n_ai": int((y == 1).sum()),
        "skipped_unreadable": failed[:200], "n_skipped_unreadable": len(failed), "cv_folds": folds if folds >= 2 else 0, "selection_metric": metric,
        "note": ("Too few files for cross-validation: scores are measured on the training files and mean nothing."
                 if folds < 2 else ("Very small dataset: a test run only, the scores are not meaningful."
                                    if len(y) < 20 else "")),
        "selected": {"forensic": best["forensic"][0], "embedding": best.get("embedding", (None,))[0],
                     "weight_forensic": w, "weight_embedding": round(1 - w, 2) if "embedding" in best else 0},
        "validation_split": ("grouped by source (StratifiedGroupKFold)" if groups is not None else "random stratified"),
        "source_groups": group_info, "results_random_split": random_split,
        "results": results, "algorithm_comparison": comparison,
        "threshold_table": threshold_table(y, oof["combined"]),
        "kmeans_cluster_purity": purity, **extra,
        "data_audit": audit_info,
        "calibration": {"chosen": cal_report["chosen"], "methods": cal_report["methods"],
                        "note": cal_report.get("note", ""),
                        "explanation": "Each method is fitted on out-of-fold scores with the same validation folds; "
                                       "the lowest Brier score wins and 'none' wins ties."},
        "cost_policy": policy,
        "threshold_sensitivity": sens,
        "explanation_scope": EXPLANATION_SCOPE,
    }
    save_json(validation, out_dir / "validation.json")
    save_json({
        "name": "AI Fake Data Detection App - Team Phoenix", "data_type": modality, "version": __version__, "trained_at": validation["trained_at"],
        "intended_use": f"Triage: estimate how likely a {modality} file is AI-generated or synthetic, with evidence, for human review.",
        "not_for": "Sole proof in legal, HR or disciplinary decisions.",
        "frames_per_video": s.sampling["frames_per_video"] if modality == "video" else None,
        "feature_plugins": [e.name for e in extractors],
        "n_scalar_features": len(feats), "excluded_features": sorted(excluded),
        "embedding_model": chosen["ref"] if emb_ext or chosen["family"] == "gpt2" else None,
        "pretrained_model": {"id": chosen["id"], "source": chosen["source"], "ref": chosen["ref"],
                             "family": chosen["family"]},
        "forensic_algorithm": {"name": best["forensic"][0], "description": DESCRIPTIONS[best["forensic"][0]]},
        "embedding_algorithm": ({"name": best["embedding"][0], "description": DESCRIPTIONS[best["embedding"][0]]}
                                if "embedding" in best else None),
        "fusion": f"p_fake = {w:.1f} x forensic + {1 - w:.1f} x embedding" if "embedding" in best else "forensic only",
        "verdict_thresholds": s.verdict,
        "sampling": {k: v for k, v in s.sampling.items() if not k.startswith("_")},
        "grouping": {k: v for k, v in s.grouping.items() if not k.startswith("_")},
        "calibration": cal_report["chosen"],
        "error_costs": {"false_negative": policy["cost_false_negative"], "false_positive": policy["cost_false_positive"]},
        "explanation_scope": EXPLANATION_SCOPE,
        "features": {f: {"label": catalog[f][0], "group": catalog[f][1], "meaning": catalog[f][2]} for f in feats},
    }, out_dir / "model_card.json")
    save_json({"data": ", ".join(datasets), "datasets": datasets,
               "videos": [{"filename": it["filename"], "label": int(l), "meta": it["meta"], "warnings": it["errors"],
                           "dataset": origin[p][0], "hash": origin[p][1]} for it, l, p in zip(items, y, used)]},
              out_dir / "training_manifest.json")

    c = results["combined"]
    md = [f"# Results summary: {modality} ({validation['trained_at']})", "",
          f"- Data: {len(y)} {modality} files ({validation['n_real']} real, {validation['n_ai']} AI), "
          + (f"{folds}-fold " + ("source-grouped" if groups is not None else "stratified") + " CV" if folds >= 2 else "no cross-validation (too few files)"),
          *([f"- NOTE: {validation['note']}"] if validation["note"] else []),
          f"- Forensic algorithm: {best['forensic'][0]}; embedding algorithm: {best.get('embedding', ('none',))[0]}",
          f"- Fusion: {json.load(open(out_dir / 'model_card.json'))['fusion']}",
          f"- Combined AUC {c['AUC']:.3f}, accuracy {c['Accuracy']:.1%}, precision {c['Precision']:.1%}, "
          f"recall {c['Recall (TPR)']:.1%}, F1 {c['F1']:.3f}, log loss {c['LogLoss']:.3f}",
          f"- Without file properties the forensic branch scores AUC {results['forensic_no_meta']['AUC']:.3f} "
          f"(shortcut check)",
          f"- Source groups: {group_info.get('n_groups')} ({group_info.get('method')}); validation "
          + ("source-grouped" if groups is not None else "random split (fallback)"),
          f"- Calibration: {cal_report['chosen']} (Brier {results['combined']['Brier']:.3f}); error costs FN "
          f"{policy['cost_false_negative']:g} : FP {policy['cost_false_positive']:g}, lowest-cost threshold "
          f"{policy['best_threshold']:.2f}",
          *[f"- Data audit: {w}" for w in audit_info.get("warnings", [])[:5]],
          "", "Top signals: " + ", ".join(importance['label'].head(5))]
    (out_dir / "results_summary.md").write_text("\n".join(md), encoding="utf-8")

    print("\nCROSS-VALIDATED RESULTS")
    print(pd.DataFrame(results).T[["AUC", "Accuracy", "Precision", "Recall (TPR)", "F1", "LogLoss"]].to_string())
    print(f"\nSelected: forensic={best['forensic'][0]}, embedding={best.get('embedding', ('none',))[0]}, "
          f"weight forensic={w:.1f}")
    print(f"[done] {modality} model and reports saved in {out_dir}")


if __name__ == "__main__":
    main()
