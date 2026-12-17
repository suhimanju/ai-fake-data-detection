"""
Large, resumable uploads (up to max_upload_gb per file, 20 GB by default).

A file is sent in chunks so a broken connection only costs one chunk:
  1. POST   /uploads                          -> upload id and chunk size
  2. PUT    /uploads/{id}/chunks/{index}      -> raw bytes of chunk 0, 1, 2 ... (any order, can be repeated)
  3. GET    /uploads/{id}                     -> which chunks are still missing (to resume)
  4. POST   /uploads/{id}/complete            -> file is put in place (dataset or project)
  DELETE    /uploads/{id}                     -> cancel and delete the partial file
"""
import hashlib
import math
import os
import shutil
import threading
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from aivd.config import get_settings

from .. import jobs, projects, security
from ..config import get_server_settings
from ..db import get_db
from ..storage import get_storage
from ..util import inside, safe_name

router = APIRouter(prefix="/uploads", tags=["Large uploads"])
_lock = threading.Lock()


class UploadInit(BaseModel):
    filename: str = Field(examples=["train_part_1.zip"])
    size: int = Field(gt=0, description="file size in bytes")
    target: Literal["dataset", "project"] = "dataset"
    task: Optional[str] = Field(None, description="for target=dataset: the dataset id (it must exist: POST /datasets)")
    project_id: Optional[str] = Field(None, description="for target=project")
    sha256: Optional[str] = Field(None, description="optional: checked when the upload completes")
    relative_path: Optional[str] = Field(None, description="folder uploads: the file's folder inside the uploaded "
                                         "folder, e.g. 'train/original_videos' (keeps the real/fake folder names)",
                                         examples=["Training Data/fake_reels"])


def _safe_subdir(rel: Optional[str]) -> str:
    """'Training Data\\fake_reels/' -> 'Training Data/fake_reels' (no '..', no drive letters)."""
    if not rel:
        return ""
    parts = [safe_name(x) for x in rel.replace("\\", "/").split("/") if x and x not in (".", "..") and ":" not in x]
    return "/".join(parts[:8])


def _part(uid: str):
    return get_server_settings().chunks_dir / f"{uid}.part"


def _doc(uid: str) -> dict:
    d = get_db().get("uploads", uid)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "upload not found")
    return d


def _missing(d: dict) -> list[int]:
    got = set(d["received"])
    return [i for i in range(d["total_chunks"]) if i not in got]


def _view(d: dict) -> dict:
    miss = _missing(d)
    return {**{k: d[k] for k in ("id", "filename", "size", "chunk_size", "total_chunks", "target", "task",
                                 "project_id", "status", "created", "user")},
            "received_chunks": len(d["received"]), "missing_chunks": miss[:200], "n_missing": len(miss),
            "progress": round(len(d["received"]) / d["total_chunks"], 4), "result": d.get("result")}


@router.post("", status_code=201, summary="Start an upload (returns the upload id and chunk size)")
def init(body: UploadInit, user=Depends(security.current_user)):
    cfg = get_server_settings()
    if body.size > cfg.max_upload_gb * 1e9:
        raise HTTPException(413,
                            f"files up to {cfg.max_upload_gb:g} GB are accepted (uploads.max_upload_gb)")
    if body.target == "dataset":
        if not body.task:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "give task: the id of the dataset to add to")
        from .. import datasets as lib
        lib.require_edit(user, body.task)
    else:
        if not body.project_id or not projects.get(body.project_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    free = shutil.disk_usage(cfg.chunks_dir).free
    need = body.size * 2 + cfg.free_margin_gb * 1e9       # partial file + final copy
    if free < need:
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE,
                            f"not enough free disk space: {free / 1e9:.1f} GB free, {need / 1e9:.1f} GB needed")
    chunk = cfg.chunk_mb * 1024 * 1024
    uid = jobs.new_id()
    with open(_part(uid), "wb") as fh:
        fh.truncate(body.size)                            # reserve the full size up front
    doc = {"id": uid, "filename": safe_name(body.filename), "size": body.size, "chunk_size": chunk,
           "total_chunks": max(1, math.ceil(body.size / chunk)), "received": [], "target": body.target,
           "task": body.task, "project_id": body.project_id, "sha256": body.sha256, "status": "uploading",
           "user": user["username"], "created": time.strftime("%Y-%m-%d %H:%M:%S"), "result": None,
           "subdir": _safe_subdir(body.relative_path)}
    get_db().insert("uploads", doc)
    return _view(doc)


@router.get("", summary="Uploads that are not finished (to resume them)")
def list_uploads(user=Depends(security.current_user)):
    flt = {"status": "uploading"} | ({} if "data.all_owners" in user["permissions"] else {"user": user["username"]})
    return [_view(d) for d in get_db().find("uploads", flt, sort="created")]


@router.get("/{upload_id}", summary="Progress of an upload and the chunks still missing")
def get_upload(upload_id: str, user=Depends(security.current_user)):
    return _view(_doc(upload_id))


@router.put("/{upload_id}/chunks/{index}", summary="Send one chunk (raw bytes in the request body)",
            openapi_extra={"requestBody": {"content": {"application/octet-stream": {"schema": {"type": "string",
                                                                                                "format": "binary"}}},
                                           "required": True}})
async def put_chunk(upload_id: str, index: int, request: Request, user=Depends(security.current_user)):
    d = _doc(upload_id)
    if d["status"] != "uploading":
        raise HTTPException(status.HTTP_409_CONFLICT, f"upload is {d['status']}")
    if not 0 <= index < d["total_chunks"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"index must be 0..{d['total_chunks'] - 1}")
    expected = d["chunk_size"] if index < d["total_chunks"] - 1 else d["size"] - d["chunk_size"] * index
    offset = index * d["chunk_size"]
    written = 0
    with open(_part(upload_id), "r+b") as fh:
        fh.seek(offset)
        async for part in request.stream():
            written += len(part)
            if written > expected:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"chunk {index} is larger than {expected} bytes")
            fh.write(part)
    if written != expected:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"chunk {index}: got {written} bytes, expected {expected}")
    with _lock:
        d = _doc(upload_id)
        if index not in d["received"]:
            d["received"].append(index)
            get_db().update("uploads", upload_id, {"received": d["received"]})
    return {"index": index, "received_chunks": len(d["received"]), "total_chunks": d["total_chunks"]}


@router.post("/{upload_id}/complete", summary="Finish the upload and put the file in place")
def complete(upload_id: str, sort_now: bool = True,
             background: bool = Query(False, description="sort in a background job (ZIPs are unpacked and labelled there); "
                                      "the result then holds sort_job instead of sort"),
             max_per_class: Optional[int] = Query(None, ge=1, description="partial set: keep at most this many files "
                                                  "of each label and type after unpacking and labelling"),
             user=Depends(security.current_user)):
    d = _doc(upload_id)
    if d["status"] == "complete":
        return _view(d)
    miss = _missing(d)
    if miss:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{len(miss)} chunks are still missing, e.g. {miss[:10]}")
    part = _part(upload_id)
    if part.stat().st_size != d["size"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "the assembled file has the wrong size")
    if d.get("sha256"):
        h = hashlib.sha256()
        with open(part, "rb") as fh:
            while b := fh.read(8 * 1024 * 1024):
                h.update(b)
        if h.hexdigest().lower() != d["sha256"].lower():
            raise HTTPException(status.HTTP_409_CONFLICT, "sha256 does not match - upload the file again")
    result = {}
    if d["target"] == "dataset":
        s = get_settings()
        sub = d.get("subdir") or ""
        dest = inside(s.raw_dir / d["task"], s.raw_dir / d["task"] / sub / d["filename"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, dest)
        get_storage().put_file(dest)
        result["saved_to"] = f"data/raw/{d['task']}/" + (f"{sub}/" if sub else "") + d["filename"]
        from .. import datasets as lib
        lib.touch(d["task"])
        if sort_now:
            from .datasets import sort
            if background:
                result["sort_job"] = sort(d["task"], False, False, max_per_class, user)["id"]
            else:
                result["sort"] = sort(d["task"], True, False, max_per_class, user)
    else:
        tmp = get_server_settings().uploads_tmp / upload_id / d["filename"]
        tmp.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, tmp)
        result["file"] = projects.add_file(d["project_id"], tmp, d.get("subdir") or "")
        shutil.rmtree(tmp.parent, ignore_errors=True)
    get_db().update("uploads", upload_id, {"status": "complete", "result": result})
    return _view(_doc(upload_id))


@router.delete("/{upload_id}", summary="Cancel an upload and delete the partial file")
def abort(upload_id: str, user=Depends(security.current_user)):
    d = _doc(upload_id)
    _part(upload_id).unlink(missing_ok=True)
    get_db().update("uploads", upload_id, {"status": "cancelled"})
    return {"message": f"upload of {d['filename']} cancelled"}
