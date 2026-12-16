"""
Organise the hackathon data automatically.

Put the organisers' files here (ZIPs or extracted folders, any nesting):
    data/raw/sample/   Sample.zip
    data/raw/train/    the five training ZIPs
    data/raw/test/     the test ZIP (at 2:00 PM)

    python tools/organize_data.py                 # organises sample, train and test (whatever is present)
    python tools/organize_data.py --task test     # only the test videos
    python -m tools.organize_data --dataset my-videos          # a dataset made in the app (data/raw/<id>/)
    python -m tools.organize_data --dataset my-videos --rebuild   # sort again from scratch (after adding a labels.csv)
    python tools/organize_data.py --move          # move instead of copy (saves disk space)

Only data/raw/<task> is read. Training and prediction use only the files listed in the manifest,
so anything copied into data/train, data/sample or data/test by hand is left out.
A JSON manifest of every file is written to data/manifests/<task>_manifest.json.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse

from aivd.config import get_settings
from aivd.organize import organize


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["all", "sample", "train", "test"], default="all")
    ap.add_argument("--dataset", default=None, help="a dataset id (a folder in data/raw/) instead of --task")
    ap.add_argument("--types", default=None, help="only these data types, comma-separated")
    ap.add_argument("--rebuild", action="store_true", help="throw the sorted copy away and sort again (named datasets)")
    ap.add_argument("--max-per-class", type=int, default=None, help="partial set: keep at most N files per label and type")
    ap.add_argument("--move", action="store_true", help="move files instead of copying them")
    a = ap.parse_args()
    s = get_settings()
    if a.dataset:
        man = organize(a.dataset, "move" if a.move else "copy",
                       only_types=[x for x in (a.types or "").split(",") if x] or None, rebuild=a.rebuild,
                       max_per_class=a.max_per_class)
        print(f"[done] {a.dataset}: {man['counts']}")
        return
    tasks = ["sample", "train", "test"] if a.task == "all" else [a.task]
    for t in tasks:
        src = s.raw_dir / t
        if a.task == "all" and not src.exists():
            print(f"[skip] {t}: nothing in {src}")
            continue
        organize(t, "move" if a.move else "copy")
        print()


if __name__ == "__main__":
    main()
