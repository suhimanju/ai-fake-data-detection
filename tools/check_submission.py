"""
Independent check of the file you are about to submit.

    python tools/check_submission.py                       # outputs/predictions.csv against data/test
    python tools/check_submission.py --csv path\\to\\predictions.csv --test-dir path\\to\\test_videos
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import csv
import sys
from pathlib import Path

from aivd.config import get_settings
from aivd.media_io import list_files_deep
from aivd.organize import manifest_files


def main():
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(s.output_dir / "predictions.csv"))
    ap.add_argument("--test-dir", default=str(s.test_dir))
    ap.add_argument("--expected", type=int, default=sum(s.rules["expected_counts"]["test"].values()))
    a = ap.parse_args()
    problems = []
    with open(a.csv, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] != ["filename", "p_fake"]:
        problems.append(f"header must be exactly filename,p_fake (found {rows[0] if rows else 'empty file'})")
    body = rows[1:]
    names = [r[0] for r in body if r]
    for r in body:
        try:
            v = float(r[1])
            if not 0 <= v <= 1:
                problems.append(f"{r[0]}: p_fake {v} outside 0..1")
        except (IndexError, ValueError):
            problems.append(f"bad row: {r}")
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        problems.append(f"duplicate filenames: {sorted(dup)}")
    same = Path(a.test_dir).resolve() == get_settings().test_dir.resolve()
    vids = {p.name for p in (manifest_files("test") if same else list_files_deep(a.test_dir))}
    if vids:
        missing, extra = vids - set(names), set(names) - vids
        if missing:
            problems.append(f"missing from CSV: {sorted(missing)}")
        if extra:
            problems.append(f"in CSV but not in test folder: {sorted(extra)}")
    print(f"Checked {a.csv}: {len(names)} rows")
    if len(names) != a.expected:
        print(f"  [warning] {len(names)} rows but the brief says {a.expected} test videos - "
              "check that every test video was extracted into the test folder")
    if problems:
        for p in problems:
            print(f"  [FAIL] {p}")
        sys.exit(1)
    print("  [ok] header, unique filenames, values 0..1, one row per test file - ready to submit")


if __name__ == "__main__":
    main()
