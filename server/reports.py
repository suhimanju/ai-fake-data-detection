"""
Reports: after a prediction run, the requested formats (pdf, docx, pptx, xlsx, csv) are exported
by a background job into a folder per day:  outputs/reports/YYYY/MM/DD/<report id>/
Each report is a document in the "reports" collection (searchable by date, project, format, text).
"""
from __future__ import annotations

import json
import time

from aivd.config import get_settings
from aivd.exporters import FORMATS

from . import jobs, projects
from .db import get_db
from .storage import get_storage

NEEDS_EVIDENCE = set(FORMATS)      # every format is rendered from the Word report, so a run with any format writes it


def clean_formats(formats) -> list[str]:
    out = []
    for f in formats or []:
        f = str(f).lower().strip().lstrip(".")
        f = {"word": "docx", "powerpoint": "pptx", "ppt": "pptx", "excel": "xlsx", "xls": "xlsx"}.get(f, f)
        if f not in FORMATS:
            raise ValueError(f"unknown report format '{f}'. Use: {', '.join(FORMATS)}")
        if f not in out:
            out.append(f)
    return out


def report_dir(report_id: str, day: str):
    y, m, d = day.split("-")
    return get_settings().output_dir / "reports" / y / m / d / report_id


def start_export(run_id: str, formats: list[str], user: str, project_id: str | None = None,
                 title: str | None = None) -> dict:
    run_dir = get_settings().output_dir / "runs" / run_id
    project = projects.get(project_id) if project_id else None
    day = time.strftime("%Y-%m-%d")
    rid = "rep-" + jobs.new_id()
    out = report_dir(rid, day)
    title = title or (f"{project['name']} - AI Fake Data Detection Report" if project
                      else "AI Fake Data Detection Report")
    run = get_db().get("runs", run_id) or {}
    doc = {"id": rid, "run_id": run_id, "project_id": project_id, "project_name": project["name"] if project else None,
           "title": title, "formats": formats, "date": day, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
           "user": user, "status": "generating", "files": [], "folder": str(out),
           "n_files": run.get("n_files"), "verdict_counts": run.get("verdict_counts"),
           "source": run.get("source"), "tags": (project or {}).get("tags", [])}
    get_db().insert("reports", doc)
    args = ["-m", "tools.export_report", "--run", str(run_dir), "--out", str(out), "--formats", ",".join(formats),
            "--title", title]
    if project:
        args += ["--project-json", json.dumps({"name": project["name"], "id": project["id"]})]
    job = jobs.start("report_export", args, {"report_id": rid, "run_id": run_id, "formats": formats}, user,
                     result={"report_id": rid}, project_id=project_id)
    get_db().update("reports", rid, {"job_id": job["id"]})
    return get_db().get("reports", rid)


def on_job_finished(job: dict):
    if job["kind"] == "prediction":
        _record_run(job)
        fmts = job["params"].get("formats") or []
        if job["status"] == "succeeded" and fmts:
            rep = start_export(job["id"], fmts, job["user"], job.get("project_id"))
            jobs.set_result(job["id"], report_id=rep["id"])
    elif job["kind"] == "report_export":
        rid = job["params"]["report_id"]
        rep = get_db().get("reports", rid)
        if not rep:
            return
        from pathlib import Path
        folder = Path(rep["folder"])
        files = [{"name": p.name, "format": p.suffix.lstrip("."), "size_kb": round(p.stat().st_size / 1e3, 1)}
                 for p in sorted(folder.glob("*")) if p.is_file()] if folder.exists() else []
        get_db().update("reports", rid, {"status": "ready" if job["status"] == "succeeded" else "failed",
                                         "files": files, "error": job.get("error")})
        if folder.exists():
            get_storage().sync_up(folder)


def _record_run(job: dict):
    run_dir = get_settings().output_dir / "runs" / job["id"]
    rep = {}
    f = run_dir / "predictions_report.json"
    if f.exists():
        rep = json.loads(f.read_text(encoding="utf-8"))
    doc = {"id": job["id"], "project_id": job.get("project_id"), "source": job["params"].get("source"),
           "status": job["status"], "created": job["created"], "finished": job.get("finished"), "user": job["user"],
           "n_files": rep.get("n_files"), "types": rep.get("types"), "verdict_counts": rep.get("verdict_counts"),
           "all_checks_passed": rep.get("all_checks_passed"), "formats": job["params"].get("formats", [])}
    db = get_db()
    if db.get("runs", job["id"]):
        db.update("runs", job["id"], doc)
    else:
        db.insert("runs", doc)
    if job.get("project_id") and projects.get(job["project_id"]):
        p = projects.get(job["project_id"])
        db.update("projects", p["id"], {"n_runs": db.count("runs", {"project_id": p["id"]}),
                                         "last_run": job.get("finished")})
    if run_dir.exists() and job["status"] == "succeeded":
        get_storage().sync_up(run_dir)


jobs.on_finish(on_job_finished)
