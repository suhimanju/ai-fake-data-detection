"""
Analyse one file: upload it, get the probability that it is AI-generated, the verdict and the
evidence (strongest measurements, frame scores, heatmap, spectrogram). The uploaded file itself is
deleted after the analysis; the result and the evidence pictures are kept in outputs/analyses/.
"""
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from aivd.analysis import analyse_file
from aivd.config import get_settings

from .. import engine, jobs, security
from ..config import API_PREFIX, get_server_settings
from ..schemas import DataTypeOrAuto, Message
from ..util import inside, read_json, save_upload

router = APIRouter(prefix="/analyses", tags=["Analyse a file"])


def _root() -> Path:
    return get_settings().output_dir / "analyses"


def _with_urls(r: dict) -> dict:
    r = dict(r)
    r["image_urls"] = {k: f"{API_PREFIX}/analyses/{r['analysis_id']}/images/{v}" for k, v in r.get("images", {}).items()}
    for f in r.get("top_frames", []):
        f["url"] = f"{API_PREFIX}/analyses/{r['analysis_id']}/images/{f['image']}"
    return r


@router.post("", summary="Upload one file and analyse it (video, image, audio or text)")
def analyse(file: UploadFile = File(..., description="the file to check"),
            data_type: DataTypeOrAuto = Form("auto", description="auto = decide from the file extension"),
            heatmap: bool = Form(True, description="also compute the occlusion heatmap (video/image, slower)"),
            user=Depends(security.current_user)):
    tmp_dir = get_server_settings().uploads_tmp / jobs.new_id()
    path = save_upload(file, tmp_dir)
    try:
        with engine.analysis_lock():
            from aivd.media_io import modality_of
            m = modality_of(path) if data_type == "auto" else data_type
            engines = engine.get_engines([m] if m else None)
            try:
                result = analyse_file(path, engines, data_type, _root(), heatmap=heatmap, original_name=file.filename)
            except ValueError as e:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
            except LookupError as e:
                raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
        result["user"] = user["username"]
        return _with_urls(result)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("", summary="Recent analyses, newest first")
def list_analyses(limit: int = 30, user=Depends(security.current_user)):
    root = _root()
    if not root.exists():
        return []
    out = []
    for d in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)[:limit]:
        r = read_json(d / "result.json")
        if r:
            out.append({k: r.get(k) for k in ("analysis_id", "filename", "data_type", "p_fake", "verdict", "created")})
    return out


@router.get("/{analysis_id}", summary="One analysis result")
def get_analysis(analysis_id: str, user=Depends(security.current_user)):
    d = inside(_root(), _root() / analysis_id)
    r = read_json(d / "result.json")
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis not found")
    return _with_urls(r)


@router.get("/{analysis_id}/images/{name}", summary="An evidence picture (PNG)",
            responses={200: {"content": {"image/png": {}}}})
def image(analysis_id: str, name: str, user=Depends(security.current_user)):
    d = inside(_root(), _root() / analysis_id)
    p = inside(d, d / name)
    if p.suffix != ".png" or not p.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
    return FileResponse(p, media_type="image/png")


@router.delete("/{analysis_id}", response_model=Message, summary="Delete an analysis and its pictures")
def delete_analysis(analysis_id: str, user=Depends(security.current_user)):
    d = inside(_root(), _root() / analysis_id)
    if not d.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis not found")
    shutil.rmtree(d)
    return {"message": "deleted"}
