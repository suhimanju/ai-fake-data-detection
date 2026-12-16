"""
Automatic dataset organiser.

Drop ZIP files (or already-extracted folders, in any nesting) into
    data/raw/train/   data/raw/sample/   data/raw/test/
and this module will extract them safely, find every supported file (video, image, audio,
text), work out its type from the extension, label it real/fake from its folder names
(rules in configs/dataset_rules.json), copy it into the layout training expects,
remove duplicates, and write a JSON manifest that records exactly what it did.

Only data/raw/<task>/ is read. Files found in data/<task>/ that did not come from data/raw/<task>/
(for example videos copied there by hand, or ZIPs dropped there by mistake) are left out of the
manifest, and training / prediction use only the files listed in the manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from .config import get_settings, save_json
from .archives import (ArchiveError, archive_stem, check_disk, find_archives, is_archive_name, is_unsupported_name,
                       open_archive)
from .media_io import is_supported, modality_of


HASH_VERSION = 2


def _quick_hash(path: Path) -> str:
    """A fast fingerprint: size + the first 256 KB + the last 64 KB (enough to tell media files apart)."""
    h = hashlib.sha1()
    size = path.stat().st_size
    with open(path, "rb") as f:
        h.update(f.read(1 << 18))
        if size > (1 << 18) + (1 << 16):
            f.seek(-(1 << 16), 2)
            h.update(f.read(1 << 16))
    h.update(str(size).encode())
    return h.hexdigest()[:16]


class Progress:
    """Prints '[ done/total] message' at most every `every` seconds: the Jobs page turns it into a progress bar."""

    def __init__(self, total: int, what: str, every: float = 2.0):
        self.total, self.what, self.every, self.t0, self.last = max(1, total), what, every, time.time(), 0.0

    def tick(self, done: int, extra: str = ""):
        now = time.time()
        if now - self.last >= self.every or done >= self.total:
            self.last = now
            rate = done / max(0.001, now - self.t0)
            eta = (self.total - done) / rate if rate else 0
            print(f"  [{done:>6}/{self.total}] {self.what} - {rate:.0f} files/s, about {eta / 60:.1f} min left {extra}".rstrip(),
                  flush=True)


def _is_media_name(name: str) -> bool:
    n = name.replace("\\", "/").split("/")[-1]
    return bool(n) and not n.startswith((".", "._")) and modality_of(Path(n)) is not None


def _extract_members(zip_path: Path, infos: list, dest: Path, what: str, workers: int = 8) -> int:
    """Extract the given entries of an archive (zip, tar, tar.gz, ...) into `dest`, several threads for a ZIP.
    Refuses any entry that would land outside `dest`. Prints progress."""
    arch = open_archive(zip_path)
    check_disk(infos, dest)
    prog = Progress(len(infos), what)
    n = arch.extract(infos, dest, lambda done, total: prog.tick(done), workers)
    if arch.skipped:
        print(f"  [skipped] {arch.skipped} entries with an unsafe path or type (links, '..', absolute paths)", flush=True)
    prog.tick(len(infos))
    return n


def _safe_extract(zip_path: Path, dest: Path) -> int:
    """Extract a whole archive (any supported format) into `dest`."""
    infos = open_archive(zip_path).entries()
    return _extract_members(zip_path, infos, dest, f"extracting {zip_path.name}")


def _extract_zip(zip_path: Path, dest: Path, s=None, labelled: bool = False, max_per_class: int | None = None) -> dict:
    """Read the ZIP's index first (instant), then extract only what is useful: media files, label files and
    nested ZIPs. With max_per_class the files are chosen BEFORE extraction (by the label in their path), so a
    4 GB ZIP of which 200 files are wanted writes only those 200."""
    import random
    stats = {"members": 0, "media": 0, "extracted": 0, "skipped_other": 0, "capped": 0}
    infos = open_archive(zip_path).entries()
    stats["members"] = len(infos)
    media = [i for i in infos if _is_media_name(i.filename)]
    labels = [i for i in infos if i.filename.lower().endswith((".csv", ".json")) and i.file_size < 50e6
              and not i.filename.split("/")[-1].startswith(("._", "."))]
    nested = [i for i in infos if is_archive_name(i.filename)]
    stats["media"], stats["skipped_other"] = len(media), len(infos) - len(media) - len(labels) - len(nested)
    print(f"  {zip_path.name}: {len(infos)} entries, {len(media)} media files "
          f"({sum(i.file_size for i in media) / 1e9:.2f} GB), {stats['skipped_other']} other files are not extracted", flush=True)
    dest.mkdir(parents=True, exist_ok=True)
    if labels:
        _extract_members(zip_path, labels, dest, "label files")
    csv_labels = read_label_files(dest, s) if (labelled and s is not None and labels) else {}
    if max_per_class and max_per_class > 0 and s is not None:
        rng = random.Random(1)
        groups = {}
        for i in media:
            key = _label_for(dest / i.filename, dest, s, csv_labels, archive_stem(zip_path.name)) if labelled else None
            groups.setdefault((modality_of(Path(i.filename)), key), []).append(i)
        keep = []
        for (m, key), g in sorted(groups.items(), key=lambda kv: str(kv[0])):
            if key in ("real", "fake") and len(g) > max_per_class:
                g.sort(key=lambda i: i.filename)
                stats["capped"] += len(g) - max_per_class
                g = rng.sample(g, max_per_class)
            keep += g
        media = keep
        print(f"  partial set: {len(media)} files chosen before extraction (at most {max_per_class} per label and type)", flush=True)
    todo = media + nested
    if todo:
        _extract_members(zip_path, todo, dest, f"extracting {zip_path.name}")
    stats["extracted"] = len(todo) + len(labels)
    return stats


def extract_all(source: Path, work: Path, s=None, labelled: bool = False, max_per_class: int | None = None) -> list[Path]:
    """Extract every ZIP under `source` (and ZIPs inside those) into `work`. Returns search roots.
    An extraction is reused when the ZIP did not change (and, for a partial set, was cut at least as large)."""
    roots = [source] if source.is_dir() else []
    if source.is_file():
        pending = [source]                               # a file given directly: any supported archive (the first bytes decide)
    else:
        pending = find_archives(source) if source.is_dir() else []
        for u in (f for dp, _, fn in os.walk(source) for f in fn if is_unsupported_name(f)) if source.is_dir() else []:
            print(f"  [warning] {u}: .7z and .rar are not supported - convert it to .zip or .tar.gz")
    done = set()
    for _ in range(8):                                   # archives inside archives, up to 8 levels deep; folders at any depth
        new = []
        for z in pending:
            if z in done:
                continue
            done.add(z)
            out = work / archive_stem(z.name)
            marker = out / ".extracted"
            stamp = f"{z.stat().st_size}:{int(z.stat().st_mtime)}"
            parts = marker.read_text().split("|") if marker.exists() else []
            old_stamp = parts[-1] if parts else None
            old_cap = parts[1] if len(parts) == 3 else "None"
            reuse = old_stamp == stamp and (old_cap == "None" or (max_per_class and int(old_cap) >= max_per_class))
            if not reuse:
                if out.exists():                       # ZIP replaced, or a bigger part is now wanted: extract afresh
                    shutil.rmtree(out, ignore_errors=True)
                print(f"  extracting {z.name} ({z.stat().st_size / 1e9:.2f} GB) ...", flush=True)
                try:
                    st = _extract_zip(z, out, s, labelled, max_per_class)
                except ArchiveError as e:
                    print(f"  [warning] {e} - skipped")
                    shutil.rmtree(out, ignore_errors=True)
                    continue
                marker.write_text(f"{st['extracted']}|{max_per_class or 'None'}|{stamp}")
            else:
                print(f"  {z.name} already extracted")
            roots.append(out)
            new += find_archives(out)
        pending = new
        if not pending:
            break
    return roots


LABEL_COLUMNS = ("label", "class", "target", "is_fake", "fake", "category", "y")
NAME_COLUMNS = ("filename", "file", "file_name", "name", "path", "video", "image", "id")


def _norm_label(v, s) -> str | None:
    t = str(v).strip().lower()
    if t in ("1", "true", "yes") or t in s.fake_aliases:
        return "fake"
    if t in ("0", "false", "no") or t in s.real_aliases:
        return "real"
    return None


def read_label_files(root: Path, s) -> dict:
    """Labels from CSV / JSON files inside the data (e.g. labels.csv with columns filename,label).
    Returns {file name (lower case): 'real' | 'fake'}."""
    import csv
    out = {}
    for f in root.rglob("*.csv"):
        if any(part.lower() in ("__macosx",) for part in f.parts) or f.name.startswith("._"):
            continue
        try:
            with open(f, newline="", encoding="utf-8-sig", errors="replace") as fh:
                rows = list(csv.DictReader(fh))
        except (OSError, csv.Error):
            continue
        if not rows:
            continue
        cols = {c.lower().strip(): c for c in rows[0].keys() if c}
        nc = next((cols[c] for c in NAME_COLUMNS if c in cols), None)
        lc = next((cols[c] for c in LABEL_COLUMNS if c in cols), None)
        if not nc or not lc:
            continue
        for r in rows:
            lab = _norm_label(r.get(lc, ""), s)
            name = str(r.get(nc, "")).replace("\\", "/").split("/")[-1].strip().lower()
            if lab and name:
                out[name] = lab
                out.setdefault(Path(name).stem, lab)
    for f in root.rglob("*.json"):                       # labels.json: {"a.mp4": "fake"} or [{"filename":..,"label":..}]
        if f.name.startswith("._") or "__macosx" in (x.lower() for x in f.parts) or f.stat().st_size > 50e6:
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError):
            continue
        pairs = []
        if isinstance(data, dict) and data and all(isinstance(v, (str, int, bool)) for v in data.values()):
            pairs = list(data.items())
        elif isinstance(data, list):
            for r in data:
                if isinstance(r, dict):
                    low = {str(k).lower(): v for k, v in r.items()}
                    nk = next((low[c] for c in NAME_COLUMNS if c in low), None)
                    lk = next((low[c] for c in LABEL_COLUMNS if c in low), None)
                    if nk is not None and lk is not None:
                        pairs.append((nk, lk))
        for name, v in pairs:
            lab = _norm_label(v, s)
            nm = str(name).replace("\\", "/").split("/")[-1].strip().lower()
            if lab and nm:
                out[nm] = lab
                out.setdefault(Path(nm).stem, lab)
    return out


def _label_from_text(text: str, s) -> str | None:
    """'real', 'Fake_Reels', 'train real videos', 'AI-generated' ... -> 'real' | 'fake' | None.
    The whole text may be an alias, or one of its words; a text with both kinds of word is ambiguous."""
    import re
    whole = text.lower().strip()
    if whole in s.real_aliases:
        return "real"
    if whole in s.fake_aliases:
        return "fake"
    words = [w for w in re.split(r"[^a-z0-9]+", whole) if w]
    real = any(w in s.real_aliases for w in words)
    fake = any(w in s.fake_aliases for w in words)
    if real != fake:
        return "real" if real else "fake"
    return None


def _label_for(path: Path, root: Path, s, csv_labels: dict | None = None, archive: str | None = None) -> str | None:
    """Where a file's label can come from, in this order:
    1) the nearest parent folder whose name says real or fake (real/, Fake_Reels, train_real_videos ...);
    2) a labels file in the data (labels.csv or labels.json: filename,label);
    3) a word in the file name (real_01.mp4, clip_fake_3.mp4, AI-video-2.mp4);
    4) the name of the ZIP it came from (real_videos.zip, fake_part2.zip)."""
    try:
        parts = path.relative_to(root).parts[:-1]
    except ValueError:
        parts = path.parts[:-1]
    for part in reversed(parts):
        lab = _label_from_text(part, s)
        if lab:
            return lab
    if csv_labels:
        lab = csv_labels.get(path.name.lower()) or csv_labels.get(path.stem.lower())
        if lab:
            return lab
    lab = _label_from_text(path.stem, s)
    if lab:
        return lab
    return _label_from_text(archive, s) if archive else None


def _place(src: Path, dest: Path, mode: str):
    """Put a file in the sorted folder. 'move' renames it; otherwise a hard link (instant, no extra disk space,
    deleting one name never touches the other) and, when the disk cannot link, a normal copy."""
    if mode == "move":
        shutil.move(str(src), str(dest))
        return
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(str(src), str(dest))


def _walk_videos(root: Path, ignore):
    for p in root.rglob("*"):
        if any(part.lower() in ignore for part in p.relative_to(root).parts[:-1]):
            continue
        if is_supported(p):
            yield p


LEGACY_TASKS = ("train", "sample", "test")      # the three fixed folders of the first versions of the app
UNLABELLED = "unlabelled"


def dataset_root(task: str) -> Path:
    """Where the sorted files of a named dataset live: data/datasets/<id>/sorted/."""
    return get_settings().raw_dir.parent / "datasets" / task / "sorted"


def _target_dir(s, target_root, task, modality, key):
    if task == "test":
        return target_root
    real_f, fake_f = s.label_folders(modality)
    if key == UNLABELLED:
        return target_root / modality / "unlabelled"
    return target_root / modality / (real_f if key == "real" else fake_f)


def _existing(s, target_root, task):
    out = []
    if task == "test":
        if target_root.exists():
            out = [(p, None) for p in sorted(target_root.iterdir()) if is_supported(p)]
        return out
    keys = ("real", "fake") if task in LEGACY_TASKS else ("real", "fake", UNLABELLED)
    for m in s.modality_specs:
        for key in keys:
            d = _target_dir(s, target_root, task, m, key)
            if d.exists():
                out += [(p, key) for p in sorted(d.iterdir()) if is_supported(p, m)]
    return out


def manifest_files(task: str, modality: str | None = None, label: str | None = None) -> list[Path]:
    """Files the organiser accepted from data/raw/<task> (what training and prediction use)."""
    s = get_settings()
    path = s.manifest_dir / f"{task}_manifest.json"
    if not path.exists():
        return []
    files = json.loads(path.read_text(encoding="utf-8")).get("files", [])
    return [Path(f["path"]) for f in files
            if f.get("from_raw") and Path(f["path"]).exists()
            and (modality is None or f["type"] == modality) and (label is None or f["label"] == label)]


def organize(task: str, mode: str = "copy", only_types=None, rebuild: bool = False, max_per_class: int | None = None) -> dict:
    """Sort one dataset. `task` is a dataset id (any name such as "hackathon-videos") or one of the three
    fixed names of the first versions: 'train', 'sample', 'test'. mode: 'copy' (safe) or 'move' (saves disk).
    only_types: keep only these data types (for example ["video"]); None keeps every supported type.
    max_per_class: keep only this many files of each label per data type after sorting (a random, repeatable
    choice); the rest is removed from the sorted copy. For huge ZIPs when a partial set is enough.
    rebuild: (named datasets) throw the sorted copy away and sort again from data/raw/<id> (use after adding a labels.csv).

    Named datasets: files with a recognisable real/fake label are sorted into
    data/datasets/<id>/sorted/<type>/<real|fake folder>/ ; files without a label go to .../<type>/unlabelled/
    (they can be tested, but not trained on).
    Fixed names: labelled data goes to data/<task>/<type>/<real folder | fake folder>/ (for video:
    original_videos and fake_reels); test data of any type goes flat into data/test/.
    """
    s = get_settings()
    rules = s.rules
    legacy = task in LEGACY_TASKS
    labelled = task in ("train", "sample") if legacy else "auto"
    source = s.raw_dir / task                       # the only place data is read from
    target_root = ({"train": s.train_dir, "sample": s.sample_dir, "test": s.test_dir}[task] if legacy
                   else dataset_root(task))
    work = s.raw_dir / "_extracted" / task
    if rebuild and not legacy and target_root.exists():
        shutil.rmtree(target_root, ignore_errors=True)
    ignore = {i.lower() for i in rules["ignore_folders"]}
    print(f"Organising {task} data from {source}")
    roots = extract_all(source, work, s, bool(labelled), max_per_class) if source.exists() else []
    stray = [z for z in (find_archives(target_root) if target_root.exists() else []) if len(z.relative_to(target_root).parts) <= 2]
    for z in stray:
        print(f"  [ignored] {z.name} is in {z.parent}. Only {source} is read - move the ZIP there.")
    if not roots:
        print(f"  [info] nothing in {source}")
    raw_hashes = set()

    files, unknown, dups, conflicts, already = [], [], [], [], 0
    skipped_types = {}
    seen = {}
    existing = _existing(s, target_root, task)
    existing_paths = {p for p, _ in existing}
    old_hashes = {}                                  # reuse the fingerprints of an earlier run (same path and size)
    old_manifest = s.manifest_dir / f"{task}_manifest.json"
    if old_manifest.exists():
        try:
            om = json.loads(old_manifest.read_text(encoding="utf-8"))
            if om.get("hash_version") == HASH_VERSION:
                old_hashes = {f["path"]: (f["bytes"], f["hash"]) for f in om.get("files", [])}
        except (OSError, ValueError):
            pass
    for p, key in existing:
        oh = old_hashes.get(str(p))
        h = oh[1] if oh and oh[0] == p.stat().st_size else _quick_hash(p)
        seen[h] = p
        files.append({"filename": p.name, "type": modality_of(p), "label": key, "path": str(p),
                      "bytes": p.stat().st_size, "hash": h, "origin": "already organised"})

    for root in roots:
        # each extracted ZIP remembers the files it held, so 'move' mode (which empties the
        # extracted copy) still knows which sorted files came from data/raw
        reg = root / ".hashes.json" if work in root.parents else None
        if reg is not None and reg.exists():
            try:
                raw_hashes.update(json.loads(reg.read_text()))
            except ValueError:
                pass
        root_hashes = set()
        csv_labels = read_label_files(root, s) if labelled else {}
        if csv_labels:
            print(f"  labels file found in {root.name}: {len(csv_labels) // 2 or len(csv_labels)} labelled names")
        walked = sorted(_walk_videos(root, ignore))
        prog = Progress(len(walked), f"sorting {root.name}")
        for n_done, p in enumerate(walked, 1):
            prog.tick(n_done)
            if target_root in p.parents:
                continue
            m = modality_of(p)
            h = _quick_hash(p)
            raw_hashes.add(h)               # remembered even when the file is skipped below, so files sorted
            root_hashes.add(h)              # earlier from this raw data are still known to come from it
            if only_types and m not in only_types:
                skipped_types[m] = skipped_types.get(m, 0) + 1
                continue
            key = _label_for(p, root, s, csv_labels, root.name if work in root.parents else None) if labelled else None
            if labelled == "auto" and key is None:
                key = UNLABELLED
            elif labelled and key is None:
                unknown.append(str(p))
                continue
            if h in seen:
                if seen[h] in existing_paths:
                    already += 1
                else:
                    dups.append({"file": str(p), "same_as": str(seen[h])})
                continue
            dest_dir = _target_dir(s, target_root, task, m, key)
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / p.name
            if dest.exists():
                if not labelled:
                    conflicts.append(f"{p.name}: two different test files share this name - kept the first")
                    continue
                i = 2
                while (dest_dir / f"{p.stem}__{i}{p.suffix}").exists():
                    i += 1
                dest = dest_dir / f"{p.stem}__{i}{p.suffix}"
            _place(p, dest, mode)
            seen[h] = dest
            files.append({"filename": dest.name, "type": m, "label": key, "path": str(dest),
                          "bytes": dest.stat().st_size, "hash": h, "origin": str(p), "from_raw": True})
        if reg is not None and root_hashes:
            old_reg = set(json.loads(reg.read_text())) if reg.exists() else set()
            reg.write_text(json.dumps(sorted(old_reg | root_hashes)))

    # keep only what came from data/raw/<task>; anything else in data/<task> is left out
    not_from_raw = []
    for f in files:
        f.setdefault("from_raw", f["hash"] in raw_hashes)
        if not f["from_raw"]:
            not_from_raw.append(f["path"])
    files = [f for f in files if f["from_raw"]]
    already = sum(1 for f in files if f["origin"] == "already organised")

    partial = None
    if max_per_class and max_per_class > 0:
        import random
        rng = random.Random(1)
        groups = {}
        for f in files:
            groups.setdefault((f["type"], f["label"]), []).append(f)
        drop = []
        for (m, lab), g in sorted(groups.items()):
            if len(g) > max_per_class:
                g.sort(key=lambda f: f["filename"])
                keep = set(id(f) for f in rng.sample(g, max_per_class))
                drop += [f for f in g if id(f) not in keep]
        for f in drop:
            Path(f["path"]).unlink(missing_ok=True)
        files = [f for f in files if f not in drop]
        partial = {"max_per_class": max_per_class, "removed": len(drop)}
        print(f"  partial set: kept at most {max_per_class} files per label and type, removed {len(drop)} files")
    counts = {}
    for f in files:
        if labelled == "auto":
            c = counts.setdefault(f["type"], {"real": 0, "fake": 0, "unlabelled": 0})
            c[f["label"] if f["label"] in c else "unlabelled"] += 1
        elif labelled:
            counts.setdefault(f["type"], {"real": 0, "fake": 0})[f["label"]] += 1
        else:
            counts[f["type"]] = counts.get(f["type"], 0) + 1
    expected = rules["expected_counts"].get(task, {})
    warnings = []
    for m, exp in expected.items():
        if labelled is True:
            for k, n in exp.items():
                got = counts.get(m, {}).get(k, 0)
                if got != n:
                    warnings.append(f"expected {n} {k} {m} files, found {got}")
        elif counts.get(m, 0) != exp:
            warnings.append(f"expected {exp} {m} files, found {counts.get(m, 0)}")
    if labelled == "auto" and counts:
        n_unl = sum(c["unlabelled"] for c in counts.values())
        n_lab = sum(c["real"] + c["fake"] for c in counts.values())
        if n_unl and not n_lab:
            warnings.append("no real/fake labels were recognised, so these files can be tested but not trained on. "
                            "To train on them, put them in folders named real / fake (or original / ai), add a "
                            "labels.csv (filename,label), or put real / fake in the file names")
        elif n_unl:
            warnings.append(f"{n_unl} of {n_unl + n_lab} files have no recognisable label and are ignored for training")
    if skipped_types:
        warnings.append("skipped other data types: " + ", ".join(f"{n} {m}" for m, n in sorted(skipped_types.items())))
    if unknown:
        warnings.append(f"{len(unknown)} files could not be labelled from their folder names "
                        "(add the folder name to configs/dataset_rules.json)")
    warnings += conflicts
    if not_from_raw:
        warnings.append(f"{len(not_from_raw)} files in {target_root} did not come from {source} "
                        "and are left out (put the original ZIPs in data/raw to use them)")
    manifest = {
        "task": task, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "source": str(source),
        "target": str(target_root), "mode": mode, "counts": counts, "dataset": task, "expected": expected,
        "status": "ok" if not warnings else "check warnings", "warnings": warnings,
        "hash_version": HASH_VERSION, "already_organised": already, "partial": partial, "duplicates_skipped": dups, "not_from_raw": not_from_raw, "unlabelled_files": unknown, "files": files,
    }
    save_json(manifest, s.manifest_dir / f"{task}_manifest.json")
    print(f"  counts: {counts}")
    for w in warnings:
        print(f"  [warning] {w}")
    if already:
        print(f"  {already} files were already organised on an earlier run")
    if dups:
        print(f"  {len(dups)} duplicate files skipped")
    print(f"  manifest: {s.manifest_dir / f'{task}_manifest.json'}")
    return manifest


def is_organised(task: str, modality: str = "video") -> bool:
    s = get_settings()
    if task == "test":
        d = s.test_dir
        return d.exists() and any(is_supported(p) for p in d.iterdir())
    root = s.train_dir if task == "train" else s.sample_dir
    return all(d.exists() and any(is_supported(p, modality) for p in d.iterdir())
               for d in (_target_dir(s, root, task, modality, k) for k in ("real", "fake")))
