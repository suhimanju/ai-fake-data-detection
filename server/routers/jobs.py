"""Follow, read the log of, and cancel background jobs (training, predictions, model downloads)."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from .. import jobs, security
from ..schemas import Job
from ..util import redact_deep, redact_paths

router = APIRouter(prefix="/jobs", tags=["Jobs"])


def _safe(j: dict) -> dict:
    """Server folders are never shown: not in the error, not in the settings the job was started with."""
    if not j:
        return j
    j = dict(j)
    if j.get("error"):
        j["error"] = redact_paths(j["error"])
    if j.get("params"):
        j["params"] = redact_deep(j["params"])
    return j


@router.get("", response_model=list[Job], summary="Recent jobs, newest first")
def list_jobs(kind: Optional[Literal["training", "prediction", "robustness", "model_download", "model_import"]] = None,
              status_: Optional[Literal["queued", "running", "succeeded", "failed", "cancelled"]] = Query(None, alias="status"),
              limit: int = Query(50, ge=1, le=500), user=Depends(security.current_user)):
    return [_safe(jobs.with_type(j)) for j in jobs.list_jobs(kind, limit, status=status_)]


@router.get("/queue", summary="The three job lanes: how many run, how many wait, how many may run at once")
def queue(user=Depends(security.current_user)):
    return jobs.queue_state()


@router.get("/{job_id}", response_model=Job, summary="State and progress of one job")
def get_job(job_id: str, user=Depends(security.current_user)):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return _safe(jobs.with_type(j))


@router.get("/{job_id}/log", summary="The job's log; pass offset to get only the new part")
def get_log(job_id: str, offset: int = 0, user=Depends(security.current_user)):
    """Progress only, for everyone (administrators too): server folders and the start command are never shown.
    The full log stays in the server's jobs folder for whoever maintains the server."""
    if not jobs.get(job_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    text, nxt = jobs.log_text(job_id, max(0, offset))
    text = "".join(l for l in text.splitlines(True) if not l.startswith("$ "))     # the command line that started the job
    text = redact_paths(text)
    return {"job_id": job_id, "offset": nxt, "text": text}


@router.post("/{job_id}/cancel", response_model=Job, summary="Cancel a queued or running job")
def cancel(job_id: str, user=Depends(security.current_user)):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    if "data.all_owners" not in user["permissions"] and j["user"] != user["username"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "you can only cancel your own jobs")
    return _safe(jobs.with_type(jobs.cancel(job_id)))
