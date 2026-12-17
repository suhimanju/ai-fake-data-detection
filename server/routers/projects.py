"""
Projects: collect files to check, run predictions on them, and keep their reports together.
Big files (up to 20 GB) are added with the resumable /uploads API (target=project).
"""
import shutil
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from aivd.config import get_settings
from aivd.archives import is_archive_name
from aivd.media_io import modality_of

from .. import jobs, projects, security
from ..db import get_db
from pydantic import BaseModel, Field

from ..schemas import (Job, Message, PredictionRequest, ProjectImport, ProjectIn, ProjectUpdate,
                       ReportFormat)
from ..util import inside, save_upload
from .. import datasets as datasets_lib
from .predictions import start_prediction
from .reports import _view as report_view

router = APIRouter(prefix="/projects", tags=["Projects"])


def _need(pid: str) -> dict:
    p = projects.get(pid)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return p


@router.post("", status_code=201, summary="Create a project")
def create(body: ProjectIn, user=Depends(security.current_user)):
    return projects.create(body.name, body.description, body.data_type, body.tags, user["username"])


@router.get("", summary="List or search projects")
def list_projects(q: Optional[str] = Query(None, description="text in the name, description or tags"),
                  tag: Optional[str] = None, data_type: Optional[str] = None, limit: int = 100,
                  user=Depends(security.current_user)):
    flt = {}
    if tag:
        flt["tags"] = {"$contains": tag}
    if data_type:
        flt["data_type"] = data_type
    return get_db().find("projects", flt, sort="updated", desc=True, limit=limit, text=q,
                         text_fields=("name", "description", "tags", "id"))


@router.get("/{project_id}", summary="One project with its files, runs and reports")
def get_project(project_id: str, user=Depends(security.current_user)):
    p = _need(project_id)
    runs = [{"run_id": j["id"], "status": j["status"], "progress": j.get("progress"), "created": j["created"],
             "formats": j["params"].get("formats", []), "report_id": (j.get("result") or {}).get("report_id"),
             **{k: (get_db().get("runs", j["id"]) or {}).get(k) for k in ("n_files", "verdict_counts",
                                                                           "all_checks_passed")}}
            for j in jobs.list_jobs("prediction", 50, project_id=project_id)]
    reps = [report_view(r) for r in get_db().find("reports", {"project_id": project_id}, sort="created", limit=50)]
    return {**p, "files": projects.list_files(project_id), "runs": runs, "reports": reps}


@router.patch("/{project_id}", summary="Rename or change a project")
def update(project_id: str, body: ProjectUpdate, user=Depends(security.current_user)):
    p = _need(project_id)
    if "data.all_owners" not in user["permissions"] and p["owner"] != user["username"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the owner or an admin can change this project")
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    fields["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return get_db().update("projects", project_id, fields)


@router.delete("/{project_id}", response_model=Message, summary="Delete a project and its files (reports are kept)")
def delete(project_id: str, user=Depends(security.current_user)):
    p = _need(project_id)
    if "data.all_owners" not in user["permissions"] and p["owner"] != user["username"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the owner or an admin can delete this project")
    projects.delete(project_id)
    return {"message": f"project '{p['name']}' deleted"}


@router.get("/{project_id}/files", summary="The project's files")
def files(project_id: str, user=Depends(security.current_user)):
    _need(project_id)
    return projects.list_files(project_id)


@router.post("/{project_id}/files", status_code=201, summary="Upload a few small files (use /uploads for big ones)")
def add_files(project_id: str, files: list[UploadFile] = File(...), user=Depends(security.current_user)):
    _need(project_id)
    from ..config import get_server_settings
    tmp = get_server_settings().uploads_tmp / jobs.new_id()
    out = []
    try:
        for up in files:
            out.append(projects.add_file(project_id, save_upload(up, tmp)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"added": out}


@router.delete("/{project_id}/files/{name:path}", response_model=Message, summary="Remove one file from the project")
def delete_file(project_id: str, name: str, user=Depends(security.current_user)):
    _need(project_id)
    target = inside(projects.files_dir(project_id), projects.files_dir(project_id) / name)
    projects.delete_file(project_id, target.relative_to(projects.files_dir(project_id).resolve()).as_posix())
    return {"message": f"{name} removed"}


@router.post("/{project_id}/import", summary="Add the raw files of a dataset, or a ZIP/folder/file from a path")
def import_files(project_id: str, body: ProjectImport, user=Depends(security.current_user)):
    """source=test or sample copies the dataset's raw files now; source=path starts a copy job (returns the job)."""
    _need(project_id)
    s = get_settings()
    if body.source == "path":
        if "datasets.import" not in user["permissions"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "your role may not read a path on the server computer")
        from aivd.inspect_data import normalise_path
        try:
            src = normalise_path(body.path or "")
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
        if not src.exists():
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{src} does not exist on the server computer")
        return jobs.start("data_import", ["-m", "tools.import_data", "--path", str(src), "--project", project_id],
                          {"project_id": project_id, "path": str(src)}, user["username"], project_id=project_id)
    ds_id = (body.dataset if body.source == "dataset" else body.source) or ""
    if not ds_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "give dataset (the id of the dataset to copy)")
    datasets_lib.require_purpose([datasets_lib.require(ds_id)["id"]], "test")      # projects take test data only
    src = s.raw_dir / datasets_lib.valid_id(ds_id)
    added = []
    from ..storage import get_storage
    for p in sorted(src.iterdir()) if src.exists() else []:
        if p.is_file() and (is_archive_name(p.name) or modality_of(p)):
            dest = projects.files_dir(project_id) / p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            get_storage().put_file(dest)
            added.append(p.name)
    projects.refresh_counts(project_id)
    if not added:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no ZIP or supported files in data/raw/{body.source}")
    return {"added": added}


class ProjectKaggle(BaseModel):
    ref: str = Field(description="a Kaggle dataset as owner/name or its kaggle.com address (competition:<name> for a competition)",
                     examples=["zillow/zecon"])
    max_per_class: Optional[int] = Field(None, ge=1, description="partial import: only this many files per class")
    all_files: bool = False


@router.post("/{project_id}/kaggle", response_model=Job, status_code=202,
             summary="Download a Kaggle dataset into this project (job). The sign-in is read from the server's environment")
def import_kaggle(project_id: str, body: ProjectKaggle, user=Depends(security.require("datasets.import"))):
    from aivd import kaggle
    _need(project_id)
    try:
        ref = kaggle.parse_ref(body.ref)
    except kaggle.KaggleError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    if not kaggle.credentials():
        n = kaggle.env_names()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"No Kaggle sign-in is set up on the server. Set {n['token_env']} (or "
                            f"{n['username_env']} and {n['key_env']}), restart the app and try again. See docs/KAGGLE.md")
    args = ["-m", "tools.kaggle_import", "--ref", ref["ref"], "--project", project_id]
    params = {"project_id": project_id, "kaggle": ref["ref"]}
    if body.max_per_class and not body.all_files:
        args += ["--max-per-class", str(body.max_per_class)]
        params["max_per_class"] = body.max_per_class
    return jobs.start("kaggle_import", args, params, user["username"], project_id=project_id)


def after_import(job: dict):
    """When a path import into a project or dataset finishes: update counts and object storage."""
    if job["kind"] not in ("data_import", "kaggle_import") or job["status"] != "succeeded":
        return
    from ..storage import get_storage
    pid = job["params"].get("project_id")
    if pid and projects.get(pid):
        for f in projects.files_dir(pid).rglob("*"):
            if f.is_file():
                get_storage().put_file(f)
        projects.refresh_counts(pid)
    elif job["params"].get("task"):
        get_storage().sync_up(get_settings().raw_dir / job["params"]["task"])


jobs.on_finish(after_import)


class RunRequest(BaseModel):
    report_formats: Optional[list[ReportFormat]] = Field(None, description="empty list = no report; leave out for "
                                                         "the defaults", examples=[["pdf", "xlsx", "csv"]])


@router.post("/{project_id}/runs", response_model=Job, status_code=202,
             summary="Predict every file of the project and export the report (job)")
def run(project_id: str, body: RunRequest | None = None, user=Depends(security.current_user)):
    _need(project_id)
    return start_prediction(PredictionRequest(source="project", project_id=project_id,
                                              report_formats=body.report_formats if body else None), user)
