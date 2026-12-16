"""
Bring data from a path on this computer into the app: a ZIP, a folder (organised or not) or a file.
Windows (C:\\data\\videos) and Linux/macOS (/home/me/videos, ~/videos) paths are accepted.

    python -m tools.import_data --path "D:\\hackathon\\train_part_1.zip" --task train
    python -m tools.import_data --path ~/Downloads/test_videos --task test
    python -m tools.import_data --path "D:\\new_clips" --project my-project-1a2b3c

Datasets are copied into data/raw/<task>/ and sorted (unpacked, labelled, de-duplicated).
Project files are copied into workspace/projects/<id>/files/.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import shutil
from pathlib import Path

from aivd.archives import is_archive_name
from aivd.config import get_settings
from aivd.inspect_data import inspect, normalise_path
from aivd.media_io import modality_of

IGNORE = {"__macosx", ".git", ".ds_store"}


def pick_partial(src: Path, keep: list, n: int) -> list:
    """Keep label files and ZIPs, plus n random media files per class (real / fake / unlabelled), same pick every time."""
    import random
    from aivd.organize import _label_for, read_label_files
    s = get_settings()
    try:
        csv_labels = read_label_files(src, s)
    except Exception:  # noqa: BLE001
        csv_labels = {}
    groups, rest = {"real": [], "fake": [], None: []}, []
    for f in keep:
        if is_archive_name(f.name) or f.suffix.lower() in (".csv", ".json", ".txt"):
            rest.append(f)
        else:
            groups.setdefault(_label_for(f, src, s, csv_labels), []).append(f)
    rng = random.Random(42)
    out = list(rest)
    for lab, items in groups.items():
        items.sort()
        rng.shuffle(items)
        out += items[:n]
        print(f"  [partial] {lab or 'unlabelled'}: {min(n, len(items))} of {len(items)} files", flush=True)
    return out


def copy_in(src: Path, dest_dir: Path, max_per_class: int | None = None) -> int:
    files = [src] if src.is_file() else [f for f in src.rglob("*") if f.is_file()
                                         and not any(p.lower() in IGNORE for p in f.relative_to(src).parts)]
    keep = [f for f in files if is_archive_name(f.name) or f.suffix.lower() == ".csv" or modality_of(f)]
    if max_per_class and src.is_dir():
        keep = pick_partial(src, keep, max_per_class)
    base = dest_dir if src.is_file() else dest_dir / src.name
    for i, f in enumerate(keep, 1):
        dest = base / f.name if src.is_file() else base / f.relative_to(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.stat().st_size != f.stat().st_size:
            shutil.copy2(f, dest)
        print(f"  [{i:4d}/{len(keep)}] {f.name}", flush=True)
    return len(keep)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--task", help="the dataset to add to (any dataset id; train, sample and test also work)")
    g.add_argument("--dataset", dest="task", help="same as --task")
    g.add_argument("--project")
    ap.add_argument("--no-sort", action="store_true")
    ap.add_argument("--max-per-class", type=int, default=None, help="a folder: copy only this many files per class; a ZIP: extract only this many per class")
    a = ap.parse_args()
    try:
        src = normalise_path(a.path)
        info = inspect(str(src), labelled=a.task != "test")
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"[error] {e}") from None
    print(f"STEP 1/3  Looking at {src}: {info['kind']}, {info['files_by_type']} ({info['layout']})", flush=True)
    for t in info["tips"]:
        print(f"  [tip] {t}")
    s = get_settings()
    if a.task:
        dest = s.raw_dir / a.task
    else:
        from server.projects import files_dir
        dest = files_dir(a.project)
    print(f"STEP 2/3  Copying into {dest}", flush=True)
    n = copy_in(src, dest, a.max_per_class)
    print(f"  copied {n} files")
    if a.task and not a.no_sort:
        print(f"STEP 3/3  Sorting the {a.task} data", flush=True)
        from aivd.organize import organize
        man = organize(a.task, max_per_class=a.max_per_class)
        print(f"  counts: {man.get('counts')}")
    else:
        print("STEP 3/3  Done")


if __name__ == "__main__":
    main()
