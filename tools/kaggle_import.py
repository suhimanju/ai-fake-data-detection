"""
Download a dataset from Kaggle and add it to one of the app's datasets (the same steps as an import from a path).

    python -m tools.kaggle_import --ref zillow/zecon --dataset my-dataset
    python -m tools.kaggle_import --ref https://www.kaggle.com/datasets/owner/name --dataset my-dataset --max-per-class 200

The Kaggle sign-in comes from environment variables (see docs/KAGGLE.md); it is never printed or saved.
The downloaded ZIP is kept in data/downloads/ until the import has finished and is then removed.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import shutil
import zipfile
from pathlib import Path

from aivd import kaggle
from aivd.config import get_settings
from tools.import_data import copy_in


def safe_extract(zpath: Path, dest: Path) -> int:
    """Unpack a ZIP, refusing any file that would land outside `dest`."""
    n = 0
    root = dest.resolve()
    with zipfile.ZipFile(zpath) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (dest / info.filename).resolve()
            if root != target and root not in target.parents:
                print(f"  [skipped] {info.filename}: it would be written outside the folder", flush=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="owner/name, a kaggle.com dataset address, or competition:<name>")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dataset", help="the app dataset to add the files to")
    g.add_argument("--project", help="or a project to add the files to (no sorting step)")
    ap.add_argument("--max-per-class", type=int, default=None, help="add only this many files per class (partial import)")
    ap.add_argument("--no-sort", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    try:
        ref = kaggle.parse_ref(a.ref)
        print(f"STEP 1/4  Asking Kaggle about {ref['ref']}", flush=True)
        meta = kaggle.metadata(ref)
        size = f"{meta['size_bytes'] / 1e6:.0f} MB" if meta.get("size_bytes") else "size not given"
        print(f"  {meta['title']} ({size}); licence: {meta.get('license') or 'not stated'}", flush=True)
        print("  [tip] Kaggle datasets have their own licence. Check it allows your use.", flush=True)
        work = s.raw_dir.parent / "downloads" / ref["slug"]
        print(f"STEP 2/4  Downloading from Kaggle into {work}", flush=True)
        last = [-10]

        def progress(done, total):
            pct = int(done * 100 / total) if total else 0
            if total and pct >= last[0] + 10 or (not total and done // (50 << 20) > last[0]):
                last[0] = pct if total else done // (50 << 20)
                print(f"  downloaded {done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB ({pct}%)" if total else ""), flush=True)
        zpath = kaggle.download(ref, work, progress)
        where = f"dataset {a.dataset}" if a.dataset else "the project"
        print(f"STEP 3/4  Unpacking and copying into {where}", flush=True)
        out = work / "unpacked"
        if out.exists():
            shutil.rmtree(out)
        n = safe_extract(zpath, out)
        print(f"  {n} files in the download", flush=True)
        if a.dataset:
            dest = s.raw_dir / a.dataset
        else:
            from server.projects import files_dir
            dest = files_dir(a.project)
        copied = copy_in(out, dest, a.max_per_class)
        print(f"  copied {copied} files", flush=True)
    except kaggle.KaggleError as e:
        raise SystemExit(f"[error] {e}") from None
    finally:
        pass
    shutil.rmtree(work, ignore_errors=True)
    if a.dataset and not a.no_sort:
        print(f"STEP 4/4  Sorting the {a.dataset} data", flush=True)
        from aivd.organize import organize
        man = organize(a.dataset, max_per_class=a.max_per_class)
        print(f"  counts: {man.get('counts')}")
    else:
        print("STEP 4/4  Done")


if __name__ == "__main__":
    main()
