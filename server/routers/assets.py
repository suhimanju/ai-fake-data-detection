"""Assets and cleanup: what the app keeps on disk, how big it is, and deleting it.

Only the app's OWN copies are ever removed (data/raw, data/datasets, data/raw/_extracted, outputs, jobs, model_store,
models). Files you imported from another place on your computer are copies; the originals are never touched, because
the app never holds a path to them. Every path is checked to be inside the app's folders before anything is removed."""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status

from aivd import model_registry
from aivd.fastfs import SizeCache
from aivd.config import get_settings

from .. import datasets as lib, jobs, security
from ..config import get_server_settings
from ..db import get_db
from ..schemas import Message
from ..util import inside
from . import analyses as analyses_r, detectors as detectors_r, predictions as predictions_r, reports as reports_r

router = APIRouter(prefix="/assets", tags=["Assets and cleanup"])


_SIZES = SizeCache(ttl=90.0)


def _mb(p: Path):
    """Size in MB from the cache; None while it is still being calculated (the page asks again a moment later)."""
    return _SIZES.get(p)


def _sum(*vals):
    return None if any(v is None for v in vals) else round(sum(vals), 1)


def _can(user: dict, owner: str | None) -> bool:
    return "data.all_owners" in user["permissions"] or owner in (None, "", user["username"])


@router.get("", summary="Everything the app keeps on disk, with sizes, and who may delete it")
def summary(user=Depends(security.current_user)):
    """Answers at once. Sizes that are not known yet are null and are filled in by a background thread:
    `pending` says how many are still being measured (ask again until it is 0)."""
    s, srv = get_settings(), get_server_settings()
    out = {"datasets": [], "runs": [], "reports": [], "analyses": [], "detectors": [], "models": [], "jobs": [], "temp": {}}
    for d in lib.list_all():
        i = d["id"]
        out["datasets"].append({
            "id": i, "name": d.get("name", i), "owner": d.get("owner"), "n_files": d.get("n_files", 0),
            "raw_mb": _mb(s.raw_dir / i), "extracted_mb": _mb(s.raw_dir / "_extracted" / i),
            "sorted_mb": _mb(s.raw_dir.parent / "datasets" / i / "sorted"), "can": _can(user, d.get("owner"))})
    for j in jobs.list_jobs("prediction", 200):
        r = get_db().get("runs", j["id"]) or {}
        out["runs"].append({"id": j["id"], "created": j["created"], "user": j["user"], "status": j["status"],
                            "n_files": r.get("n_files"), "mb": _mb(s.output_dir / "runs" / j["id"]),
                            "can": _can(user, j["user"]) and j["status"] not in ("queued", "running")})
    for r in get_db().find("reports", sort="created", limit=200):
        out["reports"].append({"id": r["id"], "created": r.get("created"), "user": r.get("user"),
                               "title": r.get("title"), "mb": _mb(Path(r["folder"])) if r.get("folder") else 0,
                               "can": _can(user, r.get("user"))})
    root = s.output_dir / "analyses"
    if root.exists():
        for d in sorted(root.iterdir(), reverse=True)[:100]:
            if d.is_dir():
                res = {}
                try:
                    import json
                    res = json.loads((d / "result.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
                out["analyses"].append({"id": d.name, "filename": res.get("filename"), "verdict": res.get("verdict"),
                                        "created": res.get("created"), "mb": _mb(d), "can": True})
    for m in s.enabled_modalities:
        d = s.models_dir_for(m)
        if d.exists() and (d / "validation.json").exists():
            out["detectors"].append({"id": m, "mb": _mb(d), "can": "train.run" in user["permissions"]})
    for m in model_registry.models_for():
        if m["downloaded"] or m.get("problem"):
            out["models"].append({"id": m["id"], "label": m["label"], "mb": m["local_size_mb"] or 0.0,
                                  "problem": m.get("problem", ""), "can": "train.run" in user["permissions"]})
    for j in jobs.list_jobs(None, 100):
        out["jobs"].append({"id": j["id"], "kind": j["kind"], "status": j["status"], "created": j["created"], "user": j["user"],
                            "mb": _mb(srv.jobs_dir / j["id"]),
                            "can": _can(user, j["user"]) and j["status"] not in ("queued", "running")})
    out["temp"] = {"extracted_mb": _mb(s.raw_dir / "_extracted"),
                   "partial_uploads_mb": _sum(_mb(srv.uploads_tmp), _mb(srv.chunks_dir)),
                   "feature_cache_mb": _sum(*[_mb(s.models_dir_for(m) / "feature_cache.joblib") for m in s.enabled_modalities])}
    out["pending"] = _SIZES.pending()
    return out


def _dataset_for(user, ds_id: str) -> dict:
    return lib.require_edit(user, ds_id)


def _busy(ds_id: str):
    for j in jobs.list_jobs(None, 100):
        if j["status"] in ("queued", "running") and ds_id in (j["params"].get("datasets") or [j["params"].get("dataset")]):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"The {j['kind'].replace('_', ' ')} job {j['id']} is still using this dataset. "
                                "Cancel it on the Jobs page (or wait until it finishes), then delete.")


@router.delete("/{kind}/{item_id}", response_model=Message, summary="Delete one asset (the app's own copy only)")
def delete(kind: str, item_id: str, user=Depends(security.current_user)):
    try:
        return _delete(kind, item_id, user)
    finally:
        _SIZES.forget()
        lib.invalidate()


def _delete(kind: str, item_id: str, user):
    s = get_settings()
    if kind == "datasets":
        _dataset_for(user, item_id)
        _busy(item_id)
        lib.delete(item_id)
        return {"message": f"Dataset {item_id} deleted (its uploaded, extracted and sorted copies are being removed; trained detectors are kept)"}
    if kind == "dataset-extracted":
        _dataset_for(user, item_id)
        _busy(item_id)
        p = inside(s.raw_dir / "_extracted", s.raw_dir / "_extracted" / item_id)
        lib.remove_tree_later(p)
        return {"message": "extracted copy is being deleted; it is made again from the uploaded ZIP the next time the dataset is sorted"}
    if kind == "dataset-sorted":
        _dataset_for(user, item_id)
        _busy(item_id)
        base = s.raw_dir.parent / "datasets"
        lib.remove_tree_later(inside(base, base / item_id / "sorted"))
        (s.manifest_dir / f"{item_id}_manifest.json").unlink(missing_ok=True)
        get_db().update("datasets", item_id, {"sorted": False, "sorted_at": None})
        return {"message": "sorted copy deleted; the uploaded files stay. Sort the dataset again to use it"}
    if kind == "runs":
        j = jobs.get(item_id)
        if j and not _can(user, j["user"]):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "you can only delete your own runs")
        return predictions_r.delete_run(item_id, user)
    if kind == "reports":
        r = get_db().get("reports", item_id)
        if r and not _can(user, r.get("user")):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "you can only delete your own reports")
        return reports_r.delete(item_id, user)
    if kind == "analyses":
        return analyses_r.delete_analysis(item_id, user)
    if kind == "detectors":
        if "train.run" not in user["permissions"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can delete a trained detector")
        return detectors_r.delete_detector(item_id, user)
    if kind == "models":
        if "train.run" not in user["permissions"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can delete a downloaded model")
        model_registry.get(item_id)
        gone = model_registry.remove_local(item_id)
        return {"message": "local copy deleted (it is downloaded again when needed)" if gone else "there was no local copy"}
    if kind == "jobs":
        j = jobs.get(item_id)
        if not j:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
        if j["status"] in ("queued", "running"):
            raise HTTPException(status.HTTP_409_CONFLICT, "the job is still going - cancel it first")
        if not _can(user, j["user"]):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "you can only delete your own jobs")
        base = get_server_settings().jobs_dir
        shutil.rmtree(inside(base, base / item_id), ignore_errors=True)
        get_db().delete("jobs", item_id)
        return {"message": "job and its log deleted"}
    raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown kind of asset")


@router.post("/clean-temp", response_model=Message, summary="Delete temporary data: extracted archive copies, half-finished uploads, saved report pictures (admin)")
def clean_temp(user=Depends(security.require("settings.manage"))):
    s, srv = get_settings(), get_server_settings()
    busy = [j for j in jobs.list_jobs(None, 50) if j["status"] in ("queued", "running")]
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "jobs are running - wait for them to finish")
    from aivd.fastfs import dir_size_mb
    ev_cache = s.raw_dir.parent / "evidence_cache"          # saved report pictures; made again when needed
    freed = (dir_size_mb(s.raw_dir / "_extracted") + dir_size_mb(srv.uploads_tmp) + dir_size_mb(srv.chunks_dir)
             + dir_size_mb(ev_cache))
    _SIZES.forget()
    shutil.rmtree(ev_cache, ignore_errors=True)
    for p in (s.raw_dir / "_extracted", srv.uploads_tmp, srv.chunks_dir):
        shutil.rmtree(p, ignore_errors=True)
        p.mkdir(parents=True, exist_ok=True)
    return {"message": f"temporary data deleted ({freed:.0f} MB freed). Uploaded ZIPs and sorted data are kept"}
