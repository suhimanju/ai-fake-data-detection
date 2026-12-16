"""
Reports, stored by date (outputs/reports/YYYY/MM/DD/<report id>/) in the formats you choose:
PDF, Word (docx), PowerPoint (pptx), Excel (xlsx) and CSV. Search them by date, project, format or text.
"""
import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from aivd.config import get_settings
from aivd.exporters import FORMATS

from .. import jobs, reports, security
from ..config import API_PREFIX
from ..db import get_db
from ..schemas import Message, ReportRequest
from ..storage import get_storage, key_of
from ..util import inside

router = APIRouter(prefix="/reports", tags=["Reports"])
MEDIA = {"pdf": "application/pdf", "csv": "text/csv",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _view(r: dict) -> dict:
    r = dict(r)
    r["files"] = [{**f, "url": f"{API_PREFIX}/reports/{r['id']}/files/{f['name']}"} for f in r.get("files", [])]
    return r


@router.get("/formats", summary="The report formats the app can write")
def formats(user=Depends(security.current_user)):
    from ..config import get_server_settings
    return {"formats": [{"id": "pdf", "label": "PDF"}, {"id": "docx", "label": "Word"},
                        {"id": "pptx", "label": "PowerPoint"}, {"id": "xlsx", "label": "Excel"},
                        {"id": "csv", "label": "CSV"}],
            "default": get_server_settings().report_formats}


@router.get("", summary="Search reports by date range, project, format and text")
def search(date_from: Optional[str] = Query(None, description="YYYY-MM-DD"),
           date_to: Optional[str] = Query(None, description="YYYY-MM-DD"),
           project_id: Optional[str] = None, format: Optional[str] = Query(None, description=", ".join(FORMATS)),
           q: Optional[str] = Query(None, description="text in the title, project name or tags"),
           limit: int = 100, user=Depends(security.current_user)):
    flt = {}
    if project_id:
        flt["project_id"] = project_id
    if date_from or date_to:
        flt["date"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    if format:
        flt["formats"] = {"$contains": format}
    docs = get_db().find("reports", flt, sort="created", desc=True, limit=limit, text=q,
                         text_fields=("title", "project_name", "tags", "id", "run_id"))
    return [_view(d) for d in docs]


@router.get("/calendar", summary="How many reports there are per day (for the date-wise view)")
def calendar(user=Depends(security.current_user)):
    days = {}
    for d in get_db().find("reports"):
        days[d["date"]] = days.get(d["date"], 0) + 1
    tree = {}
    for day, n in sorted(days.items(), reverse=True):
        y, m, dd = day.split("-")
        tree.setdefault(y, {}).setdefault(m, {})[dd] = n
    return {"days": dict(sorted(days.items(), reverse=True)), "tree": tree}


@router.post("", status_code=202, summary="Export (again) the report of a finished run in other formats (job)")
def create(body: ReportRequest, user=Depends(security.current_user)):
    run_dir = get_settings().output_dir / "runs" / body.run_id
    if not (run_dir / "predictions_detailed.csv").exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "that run is not finished or does not exist")
    try:
        fmts = reports.clean_formats(body.formats)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    if not fmts:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "choose at least one format")
    if not list((run_dir / "report").glob("*.docx")) and set(fmts) & {"docx"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "this run was made without the full report; run the "
                            "predictions again with at least one report format selected")
    job = jobs.get(body.run_id) or {}
    return _view(reports.start_export(body.run_id, fmts, user["username"], job.get("project_id"), body.title))


@router.get("/{report_id}", summary="One report with its files")
def get_report(report_id: str, user=Depends(security.current_user)):
    r = get_db().get("reports", report_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    return _view(r)


@router.get("/{report_id}/files/{name}", summary="Download one file of a report")
def download(report_id: str, name: str, user=Depends(security.current_user)):
    r = get_db().get("reports", report_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    folder = Path(r["folder"])
    p = inside(folder, folder / name)
    if not p.exists():
        try:
            p = get_storage().ensure_local(key_of(p))      # object storage: fetch it back
        except Exception:  # noqa: BLE001
            raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found") from None
    ext = p.suffix.lstrip(".")
    return FileResponse(p, media_type=MEDIA.get(ext, "application/octet-stream"), filename=p.name)


@router.delete("/{report_id}", response_model=Message, summary="Delete a report and its files")
def delete(report_id: str, user=Depends(security.current_user)):
    r = get_db().get("reports", report_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    folder = Path(r["folder"])
    if folder.exists():
        get_storage().delete_prefix(key_of(folder))
        shutil.rmtree(folder, ignore_errors=True)
    get_db().delete("reports", report_id)
    return {"message": "report deleted"}
