"""
The dataset library. A dataset is a named collection of files (videos, pictures, audio, text, or a mix) that
can be used for training, for testing, or both. Nothing depends on the old fixed folders train/sample/test:
the user creates a dataset, adds data to it (upload, ZIP, folder, path) and then picks datasets on the
Train and Test pages.

  record      in the "datasets" collection: id, name, data_type, description, owner, tags
  raw files   data/raw/<id>/           exactly what was uploaded or imported (ZIPs stay ZIPs)
  sorted      data/datasets/<id>/sorted/<type>/<real|fake|unlabelled>/   made by aivd.organize
  manifest    data/manifests/<id>_manifest.json   what the organiser found

The three names of the first versions (train, sample, test) still work: they appear in the list when they
hold data and behave like any other dataset.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
import time

from fastapi import HTTPException, status

from aivd.config import get_settings, training_guidance
from aivd.fastfs import signature
from aivd.organize import LEGACY_TASKS

from .db import get_db
from .storage import get_storage
from .util import read_json

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
RESERVED = {"_extracted", "datasets", "manifests"}
TYPES = ("auto", "video", "image", "audio", "text")


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:48].strip("-")
    return s or "dataset"


def valid_id(ds_id: str) -> str:
    """Dataset ids are lower case letters, digits, '-' and '_' (so the same name never differs by case on Windows)."""
    ds_id = (ds_id or "").strip().lower()
    if not ID_RE.match(ds_id) or ds_id in RESERVED:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a dataset id uses lower-case letters, digits, '-' and '_' "
                            "(for example hackathon-videos)")
    return ds_id


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _has_legacy_data(task: str) -> bool:
    s = get_settings()
    raw = s.raw_dir / task
    return (s.manifest_dir / f"{task}_manifest.json").exists() or (raw.exists() and any(not p.name.startswith(".") for p in raw.iterdir()))


def get(ds_id: str, create_legacy: bool = True) -> dict | None:
    d = get_db().get("datasets", ds_id)
    if d or not (create_legacy and ds_id in LEGACY_TASKS and _has_legacy_data(ds_id)):
        return d
    names = {"train": "Train", "sample": "Sample", "test": "Test"}
    doc = {"id": ds_id, "name": names[ds_id], "data_type": "auto", "owner": "admin", "created": _now(),
           "updated": _now(), "description": "A fixed dataset from an earlier version of the app.", "tags": ["legacy"],
           "purpose": "test" if ds_id == "test" else "train"}
    get_db().insert("datasets", doc)
    return doc


def require(ds_id: str) -> dict:
    d = get(valid_id(ds_id))
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"dataset '{ds_id}' not found - create it first "
                            "(POST /api/v1/datasets)")
    return d


def can_edit(user: dict, ds: dict) -> bool:
    return "data.all_owners" in (user.get("permissions") or []) or ds.get("owner") == user["username"]


def require_edit(user: dict, ds_id: str) -> dict:
    d = require(ds_id)
    if not can_edit(user, d):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the owner of this dataset or an admin can change it")
    return d


def create(name: str, data_type: str, description: str, owner: str, tags=None, ds_id: str | None = None,
           purpose: str = "train") -> dict:
    name = " ".join(str(name).split())
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "give the dataset a name")
    if data_type not in TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"data_type must be one of {', '.join(TYPES)}")
    base = valid_id(ds_id) if ds_id else slug(name)
    cand, n = base, 2
    while get(cand, create_legacy=False) or cand in RESERVED:
        if ds_id:
            raise HTTPException(status.HTTP_409_CONFLICT, f"a dataset with the id '{ds_id}' already exists")
        cand, n = f"{base[:44]}-{n}", n + 1
    doc = {"id": cand, "name": name, "data_type": data_type, "description": description or "", "owner": owner,
           "created": _now(), "updated": _now(), "tags": [t.strip() for t in (tags or []) if t.strip()],
           "purpose": purpose if purpose in ("train", "test") else "train"}
    get_db().insert("datasets", doc)
    (get_settings().raw_dir / cand).mkdir(parents=True, exist_ok=True)
    return doc


def touch(ds_id: str):
    invalidate(ds_id)
    if get_db().get("datasets", ds_id):
        get_db().update("datasets", ds_id, {"updated": _now()})


def normalised_counts(man: dict | None) -> dict:
    """{type: {real, fake, unlabelled}} whatever the manifest format."""
    out = {}
    for m, c in ((man or {}).get("counts") or {}).items():
        if isinstance(c, dict):
            out[m] = {"real": c.get("real", 0), "fake": c.get("fake", 0), "unlabelled": c.get("unlabelled", 0)}
        else:
            out[m] = {"real": 0, "fake": 0, "unlabelled": int(c)}
    return out


_MAN_CACHE: dict = {}


def _manifest_facts(ds_id: str) -> dict:
    """What the lists need from a dataset's manifest. A manifest of a big dataset is a large JSON file, so it is read
    once and again only when the file changes."""
    f = get_settings().manifest_dir / f"{ds_id}_manifest.json"
    try:
        st = f.stat()
        sig = (st.st_size, st.st_mtime_ns)
    except OSError:
        sig = None
    hit = _MAN_CACHE.get(ds_id)
    if hit and hit[0] == sig:
        return hit[1]
    man = read_json(f, None) if sig else None
    ds = (man or {}).get("duplicates_skipped")
    facts = {"counts": normalised_counts(man), "sorted": bool(man), "sorted_at": (man or {}).get("created"),
             "status": (man or {}).get("status"), "warnings": (man or {}).get("warnings", []),
             "sorted_gb": round(sum(x.get("bytes", 0) for x in (man or {}).get("files", [])) / 1e9, 2),
             "duplicates_skipped": len(ds) if isinstance(ds, list) else (ds or 0)}
    _MAN_CACHE[ds_id] = (sig, facts)
    return facts


def invalidate(ds_id: str | None = None):
    """Forget cached facts after a dataset changed (sorted, deleted, files added or removed)."""
    if ds_id:
        _STATS.pop(ds_id, None)
        _DIRTY.add(ds_id)
        _MAN_CACHE.pop(ds_id, None)
    else:
        _STATS.clear()
        _DIRTY.update(d["id"] for d in get_db().find("datasets"))
        _MAN_CACHE.clear()


def _scan_local(base: Path, keep: int, stop_when_kept: bool = False):
    """Count the files under `base` without building a path object per file (100,000 files in well under a second).
    Returns (number of files, total bytes, the first `keep` files as (relative name, bytes, modified))."""
    n = total = 0
    first: list = []
    stack = [str(base)]
    cut = len(str(base)) + 1
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.name != ".keep" and not e.name.endswith(".part"):
                        st = e.stat()
                        n += 1
                        total += st.st_size
                        if len(first) < keep:
                            first.append((e.path[cut:].replace("\\", "/"), st.st_size, st.st_mtime))
                        elif stop_when_kept:
                            return n, total, first
        except OSError:
            continue
    return n, total, first


_STATS: dict = {}
_DIRTY: set = set()          # datasets whose files changed: count them again once


def _stamp(ds: dict) -> str:
    """Changes whenever the dataset record is touched or the top level of its raw folder changes."""
    import hashlib
    base = get_settings().raw_dir / ds["id"]
    return hashlib.md5(repr((ds.get("updated"), signature(base))).encode()).hexdigest()[:16]


def raw_stats(ds: dict) -> tuple[int, float]:
    """(number of raw files, size in MB) of a dataset. Remembered in the dataset record, so a list of datasets never
    walks 100,000 files again until the dataset changes (this made Home, Datasets and Train take 6 s and more)."""
    ds_id = ds["id"]
    stamp = _stamp(ds)
    hit = _STATS.get(ds_id) or ((ds.get("raw_stats") or {}).get("stamp") and
                                (ds["raw_stats"]["stamp"], ds["raw_stats"]["n"], ds["raw_stats"]["mb"]))
    dirty = ds_id in _DIRTY
    _DIRTY.discard(ds_id)
    if hit and hit[0] == stamp and not dirty:
        _STATS[ds_id] = hit
        return hit[1], hit[2]
    st = get_storage()
    if st.name == "local":
        n, total, _ = _scan_local(get_settings().raw_dir / ds_id, 0)
    else:
        objs = st.list(f"data/raw/{ds_id}")
        n, total = len(objs), sum(o["size"] for o in objs)
    mb = round(total / 1e6, 1)
    _STATS[ds_id] = (stamp, n, mb)
    try:
        get_db().update("datasets", ds_id, {"raw_stats": {"stamp": stamp, "n": n, "mb": mb}})
    except Exception:  # noqa: BLE001  (a missing record must not break a list)
        pass
    return n, mb


def _raw_files(ds_id: str, limit: int = 500) -> list:
    """The first `limit` raw files (for the dataset page); never the whole 100,000."""
    st = get_storage()
    if st.name == "local":
        _, _, first = _scan_local(get_settings().raw_dir / ds_id, limit, stop_when_kept=True)
        rows = [(n, sz, m) for n, sz, m in first]
    else:
        rows = [(o["key"].split(f"data/raw/{ds_id}/", 1)[-1], o["size"], o["modified"]) for o in st.list(f"data/raw/{ds_id}")[:limit]]
    rows.sort()
    return [{"name": n, "size_mb": round(sz / 1e6, 2), "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(m))} for n, sz, m in rows]


def purpose_of(ds: dict) -> str:
    """'train', 'test', or 'untagged' (a dataset made before tagging existed: it shows up in both lists until it is tagged)."""
    return ds.get("purpose") if ds.get("purpose") in ("train", "test") else "untagged"


def require_purpose(ids, want: str):
    """Train data is never offered for testing and test data never for training (it would give flattering, false scores)."""
    other = "test" if want == "train" else "train"
    bad = [d for d in ids if purpose_of(require(d)) == other]
    if bad:
        names = ", ".join(f"'{(get(b) or {}).get('name', b)}'" for b in bad)
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"{names} {'is' if len(bad) == 1 else 'are'} tagged as {other} data, so {'it' if len(bad) == 1 else 'they'} "
                            f"cannot be used for {'training' if want == 'train' else 'testing'}. "
                            f"Choose {want} data, or change the tag on the Datasets page.")


def summary(ds: dict, light: bool = False) -> dict:
    """light=True (used by lists): no per-file listing, only counts and the total size."""
    s = get_settings()
    ds_id = ds["id"]
    f = _manifest_facts(ds_id)
    counts = f["counts"]
    n_raw, raw_mb = raw_stats(ds)
    files = [] if light else _raw_files(ds_id, 500)      # a folder of 100k files is never listed or sent whole
    trainable = {m: min(c["real"], c["fake"]) for m, c in counts.items()}
    ds = {k: v for k, v in ds.items() if k != "raw_stats"}
    return {**ds, "purpose": purpose_of(ds), "raw_folder": str(s.raw_dir / ds_id), "raw_files": files,
            "raw_files_count": n_raw, "raw_total_mb": raw_mb,
            "sorted": f["sorted"], "sorted_at": f["sorted_at"], "counts": counts, "status": f["status"],
            "warnings": f["warnings"], "sorted_gb": f["sorted_gb"],
            "n_files": sum(c["real"] + c["fake"] + c["unlabelled"] for c in counts.values()),
            "can_train": {m: n > 0 for m, n in trainable.items()},
            "duplicates_skipped": f["duplicates_skipped"]}


def list_all(data_type: str | None = None, purpose: str | None = None) -> list[dict]:
    for t in LEGACY_TASKS:
        get(t)                                   # make the old fixed names appear when they hold data
    out = []
    for d in sorted(get_db().find("datasets"), key=lambda x: x.get("updated", ""), reverse=True):
        if purpose in ("train", "test") and purpose_of(d) not in (purpose, "untagged"):
            continue
        sm = summary(d, light=True)
        if data_type and data_type != "auto":
            if d.get("data_type") not in ("auto", data_type) and data_type not in sm["counts"]:
                continue
        out.append(sm)
    return out


_RM_POOL = None


def remove_tree_later(*paths, wait: bool = False):
    """Delete big folders in the background: a 4 GB / 100,000-file dataset must not keep the browser waiting.
    wait=True (tests, small cleanups) removes them before returning."""
    global _RM_POOL
    import os, uuid
    doomed = []
    for p in paths:                      # step 1, instant: move the folder aside, so the app can already reuse its name
        p = Path(p)
        if p.exists():
            tomb = p.with_name(f".deleting-{uuid.uuid4().hex[:8]}-{p.name}")
            try:
                os.rename(p, tomb)
                doomed.append(tomb)
            except OSError:
                doomed.append(p)

    def work():                          # step 2: remove the files
        for p in doomed:
            shutil.rmtree(p, ignore_errors=True)
    if wait:
        return work()
    if _RM_POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _RM_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rm")
    _RM_POOL.submit(work)


def delete(ds_id: str, wait: bool = False):
    """The dataset disappears from the app at once; its files are removed right behind it."""
    invalidate(ds_id)
    s = get_settings()
    (s.manifest_dir / f"{ds_id}_manifest.json").unlink(missing_ok=True)
    get_db().delete("datasets", ds_id)
    paths = [s.raw_dir / ds_id, s.raw_dir / "_extracted" / ds_id, s.raw_dir.parent / "datasets" / ds_id]
    if ds_id in LEGACY_TASKS:
        paths.append({"train": s.train_dir, "sample": s.sample_dir, "test": s.test_dir}[ds_id])
    remove_tree_later(*paths, wait=wait)
    try:
        get_storage().delete_prefix(f"data/raw/{ds_id}")
    except Exception:  # noqa: BLE001
        pass


def limits() -> dict:
    """What the browser needs to warn about very large datasets and to keep real/fake folders balanced."""
    from .config import get_server_settings
    g = training_guidance()
    s = get_settings()
    cfg = get_server_settings()
    return {"large_dataset_files": g["large_dataset_files"], "large_dataset_gb": g["large_dataset_gb"],
            "partial_default_per_class": g["partial_default_per_class"],
            "zip_prompt_mb": g["zip_prompt_mb"], "folder_auto_partial": False, "folder_partial_per_class": g["folder_partial_per_class"],
            "recommended_files_per_class": g["recommended_files_per_class"],
            "max_upload_gb": cfg.max_upload_gb, "real_aliases": sorted(s.real_aliases),
            "fake_aliases": sorted(s.fake_aliases),
            "extensions": {m: spec["extensions"] for m, spec in s.modality_specs.items()}}


# ---------------------------------------------------------------- leakage and quality audit
def _rank_auc(neg: list[float], pos: list[float]) -> float | None:
    """AUC of one number separating two groups (0.5 = no separation), by ranks."""
    if not neg or not pos:
        return None
    allv = sorted([(v, 0) for v in neg] + [(v, 1) for v in pos])
    ranks, i = {}, 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        i = j + 1
    rsum = sum(ranks[k] for k, (_, lab) in enumerate(allv) if lab == 1)
    return (rsum - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def audit(ds_id: str, against: list[str] | None = None) -> dict:
    """Leakage and quality checks on a sorted dataset, from its manifest only (no model, fast):
    duplicates, overlap with other datasets (by file content), class balance, unlabelled share, and whether the
    file size alone gives the answer (a shortcut a model could learn instead of looking at the content)."""
    s = get_settings()
    man = read_json(s.manifest_dir / f"{ds_id}_manifest.json")
    if not man:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "sort this dataset first (it has no manifest yet)")
    files = man.get("files", [])
    findings, total = [], len(files)
    own = {f["hash"]: f for f in files if f.get("hash")}
    dups = man.get("duplicates_skipped", [])
    if dups:
        findings.append({"level": "info", "title": f"{len(dups)} duplicate files were skipped",
                         "detail": "Identical files are kept once, so one clip cannot sit on both sides of a split."})
    overlaps = []
    for other in (against if against is not None else [d["id"] for d in list_all() if d["id"] != ds_id]):
        if other == ds_id:
            continue
        om = read_json(s.manifest_dir / f"{other}_manifest.json")
        if not om:
            continue
        common = [own[f["hash"]] for f in om.get("files", []) if f.get("hash") in own]
        if common:
            trained = _used_for_training(other)
            overlaps.append({"dataset": other, "n": len(common), "share": round(len(common) / max(1, total), 3),
                             "used_for_training": trained, "examples": [c["filename"] for c in common[:5]]})
    for o in overlaps:
        lvl = "error" if o["used_for_training"] else "warn"
        findings.append({"level": lvl, "title": f"{o['n']} files ({o['share']:.0%}) are also in dataset '{o['dataset']}'",
                         "detail": ("That dataset was used for training, so testing on these files looks better than it is. "
                                    "Remove them from the test dataset." if o["used_for_training"] else
                                    "Do not train on one of these datasets and test on the other.")})
    counts = {}
    for f in files:
        counts.setdefault(f["type"], {"real": 0, "fake": 0, "unlabelled": 0})
        counts[f["type"]][f.get("label") if f.get("label") in ("real", "fake") else "unlabelled"] += 1
    shortcuts = []
    for m, c in counts.items():
        if c["real"] >= 5 and c["fake"] >= 5:
            a = _rank_auc([f["bytes"] for f in files if f["type"] == m and f.get("label") == "real"],
                          [f["bytes"] for f in files if f["type"] == m and f.get("label") == "fake"])
            if a is not None:
                shortcuts.append({"type": m, "size_auc": round(a, 3)})
                if a > 0.85 or a < 0.15:
                    findings.append({"level": "warn", "title": f"{m}: file size alone separates real from AI (AUC {a:.2f})",
                                     "detail": "A model could learn the size instead of the content. The app also trains without "
                                               "file properties and reports the difference (the shortcut check)."})
        lo, hi = sorted([c["real"], c["fake"]])
        if lo and hi / lo >= 3:
            findings.append({"level": "warn", "title": f"{m}: the classes are unbalanced ({c['real']} real, {c['fake']} AI)",
                             "detail": "Use a partial set with the same number per class, or add more of the smaller class."})
        if c["unlabelled"] and (c["real"] or c["fake"]):
            findings.append({"level": "info", "title": f"{m}: {c['unlabelled']} files have no label",
                             "detail": "They are ignored for training but can be tested."})
    risk = max([o["share"] for o in overlaps if o["used_for_training"]] + [0.0])
    if not findings:
        findings.append({"level": "ok", "title": "No leakage or quality problems found", "detail": ""})
    return {"dataset": ds_id, "n_files": total, "counts": counts, "overlaps": overlaps, "size_shortcut": shortcuts,
            "leakage_risk": round(risk, 3), "findings": findings}


def _used_for_training(ds_id: str) -> bool:
    for m in get_settings().enabled_modalities:
        v = read_json(get_settings().models_dir_for(m) / "validation.json")
        if v and ds_id in (v.get("datasets") or [v.get("data")]):
            return True
    return False
