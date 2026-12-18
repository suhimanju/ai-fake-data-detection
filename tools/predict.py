"""
Score every supported file in a folder (video, image, audio, text) and write predictions.csv
with the header filename,p_fake. Then writes a Word report with the findings.

    python -m tools.predict --datasets hackathon-test            # score every file of one or more datasets
    python -m tools.predict --datasets a,b --types video         # only the videos of those datasets
    python -m tools.predict --input "D:\\test_videos"             # or any folder on this computer
    python -m tools.predict --no-report                          # CSV only (no Word report)
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work


import argparse
import json
import time
from pathlib import Path

try:
    import pandas as pd

    from aivd import model_registry
    from aivd.config import get_settings, save_json
    from aivd.detector import Detector
    from aivd.extract import extract_item  # noqa: F401  (kept for other modules that import it from here)
    from aivd.features import load_extractors
    from aivd.media_io import list_files_deep, modality_of
    from aivd.organize import _quick_hash, manifest_files, organize
except ImportError as _e:  # e.g. Windows Smart App Control blocked a library file
    if __name__ != "__main__":      # imported by the server: let it report the error
        raise
    from aivd.compat import explain_import_error
    explain_import_error(_e, "the prediction")


def apply_trained_model_choice(s, modality, verbose=True):
    """Use the same pretrained model the detector was trained with (recorded in its model card)."""
    card_path = s.models_dir_for(modality) / "model_card.json"
    try:
        card = json.loads(card_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if modality == "video":
        # read frames exactly as during training (v3.6: 12 frames, 5%-95%; older models: 16 frames, 3%-97%)
        from aivd.config import set_sampling_override
        samp = card.get("sampling")
        if not isinstance(samp, dict):
            samp = ({"frames_per_video": int(card["frames_per_video"]), "skip_start_fraction": 0.03,
                     "skip_end_fraction": 0.03} if card.get("frames_per_video") else {})
        set_sampling_override(samp)
        s.sampling.update({k: v for k, v in samp.items()
                           if k in ("frames_per_video", "skip_start_fraction", "skip_end_fraction")})
    pm = card.get("pretrained_model") or {}
    if not pm.get("id"):
        return
    try:
        if pm["id"] == "none":
            model_registry.apply(s, "none", data_type=modality)
            return
        model_registry.apply(s, pm["id"], "local" if model_registry.is_local(pm["id"]) else "online", modality)
    except (KeyError, FileNotFoundError) as e:
        if verbose:
            print(f"[warning] {modality}: {e}")


def load_engines(modalities, verbose=True):
    """One (detector, extractors) pair per data type that has a trained model."""
    s = get_settings()
    engines = {}
    for m in modalities:
        try:
            det = Detector.load(m)
        except FileNotFoundError:
            if verbose:
                print(f"[warning] no trained {m} model - {m} files will get p_fake 0.5 and a note")
            continue
        apply_trained_model_choice(s, m, verbose)
        ext = load_extractors(s, m, include_embeddings=det.uses_embedding, verbose=verbose)
        if det.uses_embedding and not any(e.kind == "embedding" for e in ext):
            print(f"[warning] {m}: trained with CLIP but CLIP is unavailable - using the forensic branch only")
            det.disable_embedding()
        engines[m] = (det, ext)
    return engines


def training_hashes(modalities) -> dict:
    """{type: {file hash: dataset}} of the files each detector was trained on (to spot test files it has already seen)."""
    s = get_settings()
    out = {}
    for m in modalities:
        try:
            man = json.loads((s.models_dir_for(m) / "training_manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out[m] = {v["hash"]: v.get("dataset") for v in man.get("videos", []) if v.get("hash")}
    return out


def labelled_evaluation(df, known: dict, seen: set):
    """Accuracy etc. against known labels. Files the model was trained on are left out when both classes remain."""
    from aivd.evaluation import metrics_at
    rows = df[df["filename"].isin(known)]
    if rows.empty:
        return None
    unseen = rows[~rows["filename"].isin(seen)]
    use, used = (unseen, "unseen") if unseen["filename"].map(known).nunique() == 2 else (rows, "all")
    y = use["filename"].map(lambda f: 1 if known[f] == "fake" else 0).to_numpy()
    if len(set(y)) < 2:
        return None
    m = metrics_at(y, use["p_fake"].astype(float).to_numpy())
    return {**{k: (round(float(v), 4) if isinstance(v, float) else v) for k, v in m.items()},
            "n": int(len(use)), "n_excluded": int(len(rows) - len(use)) if used == "unseen" else 0, "used": used}


def _workers(n_files: int) -> int:
    """Files measured at once: AIVD_PREDICT_WORKERS, or automatic (about half the CPU cores, at most 4; 1 for tiny runs)."""
    import os
    v = os.environ.get("AIVD_PREDICT_WORKERS", "auto")
    if v.isdigit():
        return max(1, int(v))
    return 1 if n_files < 8 else max(1, min(4, (os.cpu_count() or 2) // 2))


def run(input_dir: Path, output_csv: Path, progress=None, engines=None, make_report=None, datasets=None,
        types=None) -> pd.DataFrame:
    """Score the files of `datasets` (dataset ids, sorted first), or of `input_dir` (any folder)."""
    s = get_settings()
    known, origin, source_label = {}, {}, str(input_dir)
    if datasets:
        files = []
        for ds in datasets:
            organize(ds, only_types=types)
            for p in manifest_files(ds, None, None):
                if types and modality_of(p) not in types:
                    continue
                files.append(p)
                origin[p] = ds
        files = sorted(set(files), key=lambda p: (p.name.lower(), str(p)))
        source_label = "dataset" + ("s " if len(datasets) > 1 else " ") + ", ".join(datasets)
        input_dir = Path(", ".join(datasets))
    elif Path(input_dir).resolve() in (s.test_dir.resolve(), s.sample_dir.resolve()):
        # the test set (or the sample): sort data/raw/<task> first and score only the files that came from there
        task = "test" if Path(input_dir).resolve() == s.test_dir.resolve() else "sample"
        organize(task)
        files = sorted(manifest_files(task), key=lambda p: p.name.lower())
    else:
        files = list_files_deep(input_dir)  # a folder the user chose explicitly (subfolders too if needed)
    if not files:
        raise SystemExit(f"[error] no supported files found in {input_dir}")
    # the name written to predictions.csv: the file name; files that share a name get the dataset (and a number) in front
    names, taken = {}, {}
    for p in files:
        n = p.name
        if n in taken:
            n = f"{origin.get(p, 'file')}__{p.name}"
            while n in taken:
                n = f"{n.rsplit('.', 1)[0]}_{len(taken)}.{p.suffix.lstrip('.')}"
        taken[n] = p
        names[p] = n
    if datasets:        # known labels (from folder names, labels.csv or file names) let the run be scored afterwards
        import json as _json
        for ds in datasets:
            try:
                man = _json.loads((s.manifest_dir / f"{ds}_manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for f in man.get("files", []):
                if f.get("label") in ("real", "fake") and Path(f["path"]) in names:
                    known[names[Path(f["path"])]] = f["label"]
    types = sorted({modality_of(p) for p in files})
    engines = engines if engines is not None else load_engines(types)
    print(f"Scoring {len(files)} files from {input_dir} ({', '.join(types)})")
    rows, items, t0 = [], [], time.time()
    trained_on = training_hashes(types)
    seen_names = set()
    # Fast path for large datasets (same numbers as one-file-at-a-time, only organised better):
    #  1. several workers open the files and take the forensic measurements at the same time;
    #  2. the CLIP model then runs on MANY files in one batch (a CPU is far faster that way than one picture at a time);
    #  3. the scorer judges the whole batch at once;
    #  4. while a batch is being scored the next one is already being measured.
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    from aivd.extract import extract_parts

    workers = _workers(len(files))
    chunk_n = 64 if len(files) > 64 else max(1, len(files))
    every = 1 if len(files) <= 200 else 25 if len(files) <= 5000 else 100      # keep the job log readable
    clips = {m: next((e for e in x[1] if getattr(e, "embedding_key", "") == "clip" and hasattr(e, "pixel_values")), None)
             for m, x in engines.items()}
    keep_n = max(300, int(s.report.get("detail_items_max", 100)) * 2,
                 int(s.report["detail_items"]) if str(s.report.get("detail_items", "all")).isdigit() else 0)
    trim = len(files) > 2 * keep_n          # big runs keep the evidence data of the most suspicious files only
    kept = {}                               # filename -> item

    def measure(p):
        m = modality_of(p)
        try:
            seen = m in trained_on and _quick_hash(p) in trained_on[m]
            if m not in engines:
                raise RuntimeError(f"no trained {m} model")
            item, pix = extract_parts(p, engines[m][1], modality=m, defer=clips.get(m))
            item["filename"] = names[p]
            return p, m, seen, item, pix, None
        except Exception as e:  # noqa: BLE001  - a file is never dropped from the CSV
            return p, m, False, None, None, e

    def embed_batch(results):
        """One CLIP pass for every file of the batch that is waiting for it."""
        by_clip = {}
        for r in results:
            if r[4] is not None:
                by_clip.setdefault(r[1], []).append(r)
        for m, group in by_clip.items():
            clip = clips[m]
            try:
                import torch
                cat = torch.cat([r[4] for r in group], dim=0)
                emb = clip.embed_pixels(cat).astype(np.float32)
                pos = 0
                for r in group:
                    n = len(r[4])
                    fr = emb[pos:pos + n]; pos += n
                    mean = fr.mean(axis=0)
                    r[3]["embeddings"]["clip"] = {"frames": fr, "mean": (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float32)}
            except Exception:  # noqa: BLE001  - fall back to one file at a time, so one bad file cannot spoil the batch
                for r in group:
                    try:
                        fr = clip.embed_pixels(r[4]).astype(np.float32)
                        mean = fr.mean(axis=0)
                        r[3]["embeddings"]["clip"] = {"frames": fr, "mean": (mean / (np.linalg.norm(mean) + 1e-9)).astype(np.float32)}
                    except Exception as e:  # noqa: BLE001
                        r[3]["errors"].append(f"clip_embedding: {type(e).__name__}: {e}")

    def score_batch(results):
        out = {}
        good = [r for r in results if r[5] is None]
        by_m = {}
        for r in good:
            by_m.setdefault(r[1], []).append(r)
        for m, group in by_m.items():
            det = engines[m][0]
            try:
                df_ = det.predict([r[3] for r in group])
                for r, row in zip(group, df_.to_dict("records")):
                    out[r[0]] = row
            except Exception:  # noqa: BLE001
                for r in group:
                    try:
                        out[r[0]] = det.predict([r[3]]).iloc[0].to_dict()
                    except Exception as e:  # noqa: BLE001
                        out[r[0]] = e
        return out

    pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 else None
    chunks = [files[i:i + chunk_n] for i in range(0, len(files), chunk_n)]
    submit = (lambda ch: [pool.submit(measure, p) for p in ch]) if pool else (lambda ch: [measure(p) for p in ch])
    resolve = (lambda fs: [f.result() for f in fs]) if pool else (lambda fs: fs)
    done = 0
    try:
        nxt = submit(chunks[0]) if chunks else []
        for k in range(len(chunks)):
            cur = nxt
            nxt = submit(chunks[k + 1]) if k + 1 < len(chunks) else []     # measure the next batch while this one is scored
            results = resolve(cur)
            embed_batch(results)
            scored = score_batch(results)
            for p, m, seen, it, pix, err in results:
                done += 1
                if seen:
                    seen_names.add(names[p])
                row = scored.get(p)
                if err is not None or row is None or isinstance(row, Exception):
                    e = err if err is not None else row
                    r = {"filename": names[p], "type": m, "p_fake": 0.5, "p_forensic": None, "p_embedding": None,
                         "verdict": "Uncertain", "note": f"not scored: {e or 'no result'}"}
                else:
                    r = {**row, "filename": names[p], "type": m, "note": "; ".join(it["errors"])}
                    kept[names[p]] = it
                rows.append(r)
                if done % every == 0 or done == len(files) or r["note"].startswith("not scored"):
                    print(f"  [{done:3d}/{len(files)}] {m:5s} {names[p][:44]:44s} p_fake={r['p_fake']:.3f}  {r['verdict']}"
                          f"  ~{(time.time() - t0) / done * (len(files) - done) / 60:.1f} min left", flush=True)
            if trim and len(kept) > 2 * keep_n:                              # memory stays flat on huge runs
                pf = {r["filename"]: r["p_fake"] for r in rows}
                for n_ in sorted(kept, key=lambda n: -pf.get(n, 0))[keep_n:]:
                    kept.pop(n_, None)
            if progress:
                progress(done / len(files), chunks[k][-1].name)
            if len(files) > 2000 and (k + 1) % 30 == 0:                     # a safety copy, in case the run is stopped
                try:
                    part = pd.DataFrame(rows)[["filename", "p_fake"]]
                    output_csv.parent.mkdir(parents=True, exist_ok=True)
                    part.to_csv(output_csv.with_name(output_csv.stem + "_partial.csv"), index=False, lineterminator="\n")
                except Exception:  # noqa: BLE001
                    pass
    finally:
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
    items = list(kept.values())
    output_csv.with_name(output_csv.stem + "_partial.csv").unlink(missing_ok=True)

    df = pd.DataFrame(rows)
    df["seen_in_training"] = df["filename"].isin(seen_names)
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    out = df[["filename", "p_fake"]].copy()
    out["p_fake"] = out["p_fake"].astype(float).round(4)
    out.to_csv(output_csv, index=False, lineterminator="\n")          # the submission file comes FIRST
    df.to_csv(output_csv.with_name(output_csv.stem + "_detailed.csv"), index=False)
    checks = {
        "header is filename,p_fake": list(out.columns) == ["filename", "p_fake"],
        "every file has exactly one row": sorted(out["filename"]) == sorted(names[p] for p in files),
        "no duplicate filenames": bool(out["filename"].is_unique),
        "all p_fake between 0 and 1": bool(out["p_fake"].between(0, 1).all()),
    }
    report = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "input_dir": str(input_dir),
              "output_csv": str(output_csv), "n_files": len(out), "types": {t: int((df["type"] == t).sum()) for t in types},
              "seconds": round(time.time() - t0, 1),
              "models": {m: {"forensic": d.forensic_name, "embedding": d.embedding_name,
                             "weight_forensic": d.weight_forensic} for m, (d, _) in engines.items()},
              "verdict_counts": df["verdict"].value_counts().to_dict(),
              "not_scored": df.loc[df["note"].astype(str).str.startswith("not scored"), "filename"].tolist(),
              "checks": checks, "all_checks_passed": all(checks.values()),
              "source": source_label, "datasets": datasets or [],
              "overlap_with_training": {"n": len(seen_names), "files": sorted(seen_names)[:200]},
              "labelled_eval": labelled_evaluation(df, known, seen_names) if known else None}
    save_json(report, output_csv.with_name(output_csv.stem + "_report.json"))
    print()
    for k, ok in checks.items():
        print(f"  [{'ok' if ok else 'FAIL'}] {k}")
    print(f"\n{len(out)} rows written to {output_csv}")
    print(df["verdict"].value_counts().to_string())
    if seen_names:
        print(f"[warning] {len(seen_names)} of these files were also used to train the model: their scores look better "
              "than they really are. Test on files the model has not seen.")
    if report["labelled_eval"]:
        le = report["labelled_eval"]
        print(f"Against the known labels ({le['n']} files, {le['used']}): accuracy {le['Accuracy']:.1%}, "
              f"AUC {le['AUC']:.3f}, F1 {le['F1']:.3f}")
    if not report["all_checks_passed"]:
        raise SystemExit("[error] predictions.csv failed a check - see above")

    make_report = s.report.get("enabled", True) if make_report is None else make_report
    if make_report:
        try:
            from aivd.report import build_report
            path = build_report(df, items, engines, input_dir, output_csv.parent / "report", progress=progress,
                                extra={"source_label": source_label, "overlap": report["overlap_with_training"],
                                       "labelled_eval": report["labelled_eval"], "datasets": datasets})
            print(f"[ok] Word report: {path}")
            ev = {}
            try:
                ev = {e["filename"]: e for e in json.loads((path.parent / "evidence.json").read_text(encoding="utf-8"))["files"]}
            except (OSError, ValueError, KeyError):
                pass
            report["report_file"] = str(path)           # the JSON now also carries the per-file detail of the report
            report["files"] = [{**{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()
                                   if k in ("filename", "type", "p_fake", "p_forensic", "p_embedding", "verdict", "note",
                                            "seen_in_training")},
                                "evidence": (ev.get(r["filename"]) or {}).get("lines", [])}
                               for r in df.to_dict("records")]
            save_json(report, output_csv.with_name(output_csv.stem + "_report.json"))
        except Exception as e:  # noqa: BLE001  - the report must never block the submission
            import traceback
            print(f"[warning] Word report could not be created ({type(e).__name__}: {e}). predictions.csv is fine.")
            print(traceback.format_exc()[-1500:])
            print("  Fix: run the health check (python tools/check_setup.py) and send the lines above if it persists; "
                  "then 'Regenerate report' on the Reports page.")
    return df


def main():
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(s.test_dir))
    ap.add_argument("--datasets", default=None, help="comma-separated dataset ids to score (instead of --input)")
    ap.add_argument("--types", default=None, help="only these data types, comma-separated (video,image,audio,text)")
    ap.add_argument("--output", default=str(s.output_dir / "predictions.csv"))
    ap.add_argument("--no-report", action="store_true", help="skip the Word report")
    a = ap.parse_args()
    inp = Path(a.input)
    ds = [d.strip() for d in a.datasets.split(",") if d.strip()] if a.datasets else None
    ty = [x.strip() for x in a.types.split(",") if x.strip()] if a.types else None
    run(inp, Path(a.output), make_report=not a.no_report, datasets=ds, types=ty)


if __name__ == "__main__":
    try:
        main()
    except ImportError as _e:      # a library file blocked by Windows while loading the model
        from aivd.compat import explain_import_error
        explain_import_error(_e, "the prediction")
