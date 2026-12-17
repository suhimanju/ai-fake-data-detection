"""
Datasets: named collections of files used for training, testing, or both.

Create a dataset, add data to it (upload files, ZIPs or a folder; or import a path on the server computer),
and let the app sort it: it understands real/fake folder names, a labels.csv, or real/fake in file names,
unpacks ZIPs (also ZIPs inside ZIPs) and removes duplicates. Files without a label can still be tested.
Then pick datasets on the Train and Test pages (POST /training, POST /predictions).
"""
import contextlib
import io
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from aivd.config import get_settings
from aivd.organize import organize

from .. import datasets as lib
from .. import jobs, security
from ..schemas import DatasetIn, DatasetUpdate, Job, Message
from ..storage import get_storage
from ..util import inside, read_json, safe_name, save_upload

router = APIRouter(prefix="/datasets", tags=["Datasets"])


@router.get("", summary="All datasets with their counts (optionally only those usable for one data type)")
def list_datasets(data_type: Optional[str] = Query(None, description="video, image, audio or text"),
                  purpose: Optional[str] = Query(None, pattern="^(train|test)$", description="only train data or only test data "
                                                 "(datasets that were never tagged are included in both)"),
                  user=Depends(security.current_user)):
    return lib.list_all(data_type, purpose)


@router.post("", status_code=201, summary="Create a dataset")
def create_dataset(body: DatasetIn, user=Depends(security.current_user)):
    return lib.summary(lib.create(body.name, body.data_type, body.description, user["username"], body.tags, body.id, body.purpose))


class PathIn(BaseModel):
    path: str = Field(description="a ZIP, a folder or a file on the server computer. Windows (C:\\data\\videos) "
                                  "and Linux/macOS (/home/me/videos, ~/videos) paths are accepted",
                      examples=["C:/Users/me/Downloads/train_part_1.zip"])
    labelled: bool = Field(True, description="look for real/fake labels (folders, labels.csv, file names)")
    all_files: bool = Field(False, description="a very large FOLDER is normally added as a partial set; true = add every file")
    max_per_class: Optional[int] = Field(None, ge=1, le=100000, description="for a folder or ZIP: files per class to add "
                                         "(default: Settings -> folder_partial_per_class when the folder is very large)")


@router.post("/inspect", summary="Look at a ZIP, folder or file before using it (nothing is copied)")
def inspect_path(body: PathIn, user=Depends(security.require("datasets.import"))):
    from aivd.inspect_data import inspect
    try:
        return inspect(body.path, body.labelled)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


class KaggleIn(BaseModel):
    ref: str = Field(description="a Kaggle dataset as owner/name or its kaggle.com address (competition:<name> for a competition)",
                     examples=["zillow/zecon", "https://www.kaggle.com/datasets/zillow/zecon"])
    all_files: bool = Field(False, description="add every file (the default for a small download)")
    max_per_class: Optional[int] = Field(None, ge=1, le=100000, description="partial import: files per class to add")


@router.get("/kaggle/status", summary="Is a Kaggle sign-in set up on the server? (never shows the key)")
def kaggle_status(user=Depends(security.require("datasets.import"))):
    from aivd import kaggle
    return kaggle.status()


@router.post("/kaggle/test", summary="Ask Kaggle one small question to prove the server's sign-in works (nothing is downloaded)")
def kaggle_test(user=Depends(security.require("datasets.import"))):
    from aivd import kaggle
    try:
        return kaggle.test()
    except kaggle.KaggleError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not reach Kaggle: {type(e).__name__}. Check the internet connection "
                            "and any company proxy or download policy (docs/KAGGLE.md).") from None


@router.post("/kaggle/check", summary="Ask Kaggle about a dataset: title, size and licence (nothing is downloaded)")
def kaggle_check(body: KaggleIn, user=Depends(security.require("datasets.import"))):
    from aivd import kaggle
    try:
        return {**kaggle.metadata(kaggle.parse_ref(body.ref)), "signed_in": True}
    except kaggle.KaggleError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except Exception as e:  # noqa: BLE001  (no network, proxy, ...)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not reach Kaggle: {type(e).__name__}. Check the internet connection "
                            "and any company proxy or download policy (docs/KAGGLE.md).") from None


@router.get("/{dataset_id}", summary="One dataset: its raw files, sorted counts and warnings")
def get_dataset(dataset_id: str, user=Depends(security.current_user)):
    return lib.summary(lib.require(dataset_id))


@router.patch("/{dataset_id}", summary="Rename a dataset or change its description, type or tags")
def update_dataset(dataset_id: str, body: DatasetUpdate, user=Depends(security.current_user)):
    lib.require_edit(user, dataset_id)
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if "purpose" in changes and any(j["status"] in ("queued", "running") and dataset_id in (j["params"].get("datasets") or [j["params"].get("dataset")])
                                    for j in jobs.list_jobs(None, 100)):
        raise HTTPException(status.HTTP_409_CONFLICT, "a job is using this dataset - change its tag when the job has finished")
    if "name" in changes:
        changes["name"] = " ".join(changes["name"].split())
    from ..db import get_db
    get_db().update("datasets", dataset_id, {**changes, "updated": lib._now()})
    return lib.summary(lib.require(dataset_id))


@router.delete("/{dataset_id}", response_model=Message, summary="Delete a dataset with its files")
def delete_dataset(dataset_id: str, user=Depends(security.current_user)):
    lib.require_edit(user, dataset_id)
    if any(j["status"] in ("queued", "running") and dataset_id in (j["params"].get("datasets") or [j["params"].get("dataset")])
           for j in jobs.list_jobs("training", 20)):
        raise HTTPException(status.HTTP_409_CONFLICT, "a training job is using this dataset - wait or cancel it")
    lib.delete(dataset_id)
    return {"message": f"dataset {dataset_id} deleted (trained detectors are kept)"}


@router.post("/{dataset_id}/import", response_model=Job, status_code=202,
             summary="Copy a ZIP, folder or file from a path on the server computer into the dataset, then sort it (job)")
def import_path(dataset_id: str, body: PathIn, user=Depends(security.require("datasets.import"))):
    from aivd.inspect_data import normalise_path
    lib.require_edit(user, dataset_id)
    try:
        p = normalise_path(body.path)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    if not p.exists():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{p} does not exist on the server computer")
    lib.touch(dataset_id)
    args = ["-m", "tools.import_data", "--path", str(p), "--dataset", dataset_id]
    params = {"task": dataset_id, "dataset": dataset_id, "path": str(p)}
    cap = body.max_per_class                  # only what the user chose: the app never cuts a dataset on its own
    if p.is_dir() and cap is None:
        from aivd.config import training_guidance
        from aivd.inspect_data import folder_stats
        g = training_guidance()
        st = folder_stats(p, g["large_dataset_files"], g["large_dataset_gb"])
        if st["large"]:
            params["large_folder"] = {**st, "message": f"This is a large folder (over {g['large_dataset_files']} files or "
                                      f"{g['large_dataset_gb']} GB) and the whole folder is being imported. To import only part "
                                      "of it, send max_per_class (files per class)."}
    if cap:                                   # a folder: copy only the chosen files; a ZIP: extract only the chosen files
        args += ["--max-per-class", str(cap)]
        params["max_per_class"] = cap
    return jobs.start("data_import", args, params, user["username"])


@router.post("/{dataset_id}/files", status_code=201, summary="Upload ZIPs or media files into the dataset (small uploads)")
def upload(dataset_id: str, files: list[UploadFile] = File(..., description="one or more ZIP or media files"),
           sort_now: bool = True, user=Depends(security.current_user)):
    """Uploads are saved as they are (ZIPs stay zipped). For big files use /uploads (chunked, resumable, up to 20 GB)."""
    lib.require_edit(user, dataset_id)
    s = get_settings()
    saved = []
    for up in files:
        dest = save_upload(up, s.raw_dir / dataset_id)
        get_storage().put_file(dest)
        saved.append({"name": dest.name, "size_mb": round(dest.stat().st_size / 1e6, 2)})
    lib.touch(dataset_id)
    out = {"uploaded": saved}
    if sort_now:
        out["sort"] = sort(dataset_id, True, False, None, user)
    return out


@router.delete("/{dataset_id}/files/{name:path}", summary="Delete one raw file")
def delete_file(dataset_id: str, name: str, user=Depends(security.current_user)):
    lib.require_edit(user, dataset_id)
    s = get_settings()
    base = s.raw_dir / dataset_id
    target = inside(base, base / name)
    if not target.is_file() and not get_storage().list(f"data/raw/{dataset_id}/{name}"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    get_storage().delete(f"data/raw/{dataset_id}/{target.relative_to(base.resolve()).as_posix()}")
    return {"message": f"deleted {safe_name(name)} - sort the dataset again to update the counts"}


@router.post("/{dataset_id}/sort", summary="Unpack and sort the dataset (files already sorted are skipped)")
def sort(dataset_id: str, wait: bool = Query(True, description="true = sort now and return the counts; false = start a "
                                              "background job (for big datasets) and return the job"),
         rebuild: bool = Query(False, description="throw the sorted copy away and sort again from the raw files "
                               "(use after adding a labels.csv)"),
         max_per_class: Optional[int] = Query(None, ge=1, description="partial set: after unpacking and labelling, keep "
                                              "at most this many files of each label and data type"),
         user=Depends(security.current_user)):
    lib.require_edit(user, dataset_id)
    lib.touch(dataset_id)
    if not wait:
        args = (["-m", "tools.organize_data", "--dataset", dataset_id] + (["--rebuild"] if rebuild else [])
                + (["--max-per-class", str(max_per_class)] if max_per_class else []))
        return jobs.start("data_sort", args, {"task": dataset_id, "dataset": dataset_id,
                                              "max_per_class": max_per_class}, user["username"])
    buf = io.StringIO()
    get_storage().sync_down(f"data/raw/{dataset_id}")          # object storage: bring the files to the working copy
    with contextlib.redirect_stdout(buf):
        man = organize(dataset_id, rebuild=rebuild, max_per_class=max_per_class)
    return {"dataset": dataset_id, "counts": lib.normalised_counts(man), "status": man.get("status"),
            "warnings": list(man.get("warnings", [])) + [ln.strip() for ln in buf.getvalue().splitlines()
                                                         if "[ignored]" in ln],
            "log": buf.getvalue().splitlines()[-40:]}


@router.get("/{dataset_id}/audit", summary="Leakage and quality audit: duplicates, overlap with other datasets, balance, size shortcut")
def audit(dataset_id: str, against: Optional[str] = Query(None, description="comma-separated dataset ids to compare with (default: all)"),
          user=Depends(security.current_user)):
    lib.require(dataset_id)
    return lib.audit(dataset_id, [a.strip() for a in against.split(",") if a.strip()] if against else None)


@router.get("/{dataset_id}/manifest", summary="The full manifest written by the last sort")
def manifest(dataset_id: str, user=Depends(security.current_user)):
    lib.require(dataset_id)
    man = read_json(get_settings().manifest_dir / f"{dataset_id}_manifest.json")
    if man is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this dataset has not been sorted yet")
    return man


@router.get("/{dataset_id}/files", summary="The sorted files (type, label, size), a page at a time")
def sorted_files(dataset_id: str, data_type: Optional[str] = None, label: Optional[str] = Query(
        None, description="real, fake or unlabelled"), limit: int = Query(200, le=2000), offset: int = 0,
        user=Depends(security.current_user)):
    lib.require(dataset_id)
    man = read_json(get_settings().manifest_dir / f"{dataset_id}_manifest.json", {}) or {}
    rows = [{"filename": f["filename"], "type": f["type"], "label": f.get("label") or "unlabelled",
             "size_mb": round(f.get("bytes", 0) / 1e6, 2)} for f in man.get("files", [])
            if (not data_type or f["type"] == data_type) and (not label or (f.get("label") or "unlabelled") == label)]
    return {"total": len(rows), "files": rows[offset:offset + limit]}


@router.post("/{dataset_id}/kaggle", response_model=Job, status_code=202,
             summary="Download a Kaggle dataset and add it to this dataset, then sort it (job)")
def import_kaggle(dataset_id: str, body: KaggleIn, user=Depends(security.require("datasets.import"))):
    from aivd import kaggle
    lib.require_edit(user, dataset_id)
    try:
        ref = kaggle.parse_ref(body.ref)
    except kaggle.KaggleError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    if not kaggle.credentials():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No Kaggle sign-in is set up on the server. Set " + kaggle.env_names()["token_env"] + " (or "
                            + kaggle.env_names()["username_env"] + " and " + kaggle.env_names()["key_env"] + "), restart the app and try again. See docs/KAGGLE.md")
    lib.touch(dataset_id)
    args = ["-m", "tools.kaggle_import", "--ref", ref["ref"], "--dataset", dataset_id]
    params = {"task": dataset_id, "dataset": dataset_id, "kaggle": ref["ref"]}
    if body.max_per_class and not body.all_files:
        args += ["--max-per-class", str(body.max_per_class)]
        params["max_per_class"] = body.max_per_class
    return jobs.start("kaggle_import", args, params, user["username"])
