"""
Export the report of a prediction run in one or more formats (the server runs this as a job).

    python -m tools.export_report --run outputs/runs/<run id> --formats pdf,docx,pptx,xlsx,csv
    python -m tools.export_report --run outputs/runs/<run id> --out outputs/reports/2026/12/16/<report id>
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import json
from pathlib import Path

from aivd.exporters import FORMATS, export


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="folder of a prediction run (has predictions_detailed.csv)")
    ap.add_argument("--formats", default="pdf,docx,xlsx,csv", help=f"comma list of: {', '.join(FORMATS)}")
    ap.add_argument("--out", default=None, help="output folder (default: <run>/export)")
    ap.add_argument("--title", default="AI Fake Data Detection Report")
    ap.add_argument("--project-json", default=None, help="project details as JSON (shown on the report)")
    a = ap.parse_args()
    run = Path(a.run)
    if not (run / "predictions_detailed.csv").exists():
        raise SystemExit(f"[error] {run} is not a finished prediction run")
    fmts = [f.strip().lower() for f in a.formats.split(",") if f.strip()]
    out = Path(a.out) if a.out else run / "export"
    project = json.loads(a.project_json) if a.project_json else None
    for i, f in enumerate(fmts, 1):
        print(f"[{i}/{len(fmts)}] {f}", flush=True)
    files = export(run, out, fmts, a.title, project)
    for f in files:
        print(f"[ok] {f} ({f.stat().st_size / 1e3:.0f} kB)")


if __name__ == "__main__":
    main()
