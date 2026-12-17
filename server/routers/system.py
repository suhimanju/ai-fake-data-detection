"""Health check, app information and the data types the app understands."""
import time

from fastapi import APIRouter, Depends

from aivd import model_registry
from aivd.config import CONFIG_DIR, get_settings, load_json
from aivd.detector import Detector

from .. import __version__, jobs, security
from ..config import API_PREFIX, APP_NAME, get_server_settings
from ..schemas import TrainingGuidanceUpdate

router = APIRouter(tags=["System"])
STARTED = time.time()
LABELS = {"video": "Video", "image": "Image", "audio": "Audio (speech, voice)", "text": "Text"}


@router.get("/health", summary="Is the server running? (no login needed)")
def health():
    return {"status": "ok", "app": APP_NAME, "version": __version__, "uptime_s": int(time.time() - STARTED),
            "first_run": not security.has_users()}


@router.get("/branding", summary="App name, team and logo (no login needed)")
def branding():
    cfg = get_server_settings()
    return {"app_name": cfg.app_name, "team": cfg.team, "logo_url": f"{API_PREFIX}/branding/logo"}


@router.get("/branding/logo", summary="The app logo (webui/branding/logo.svg)")
def logo():
    from fastapi.responses import FileResponse
    cfg = get_server_settings()
    p = cfg.logo if cfg.logo.exists() else cfg.webui_dir / "branding" / "logo.svg"
    media = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(p.suffix.lower(), "image/png")
    return FileResponse(p, media_type=media, headers={"Cache-Control": "no-cache"})


@router.get("/data-types", summary="Data types you can analyse, with their file types and models")
def data_types(user=Depends(security.current_user)):
    s = get_settings()
    out = []
    for m, spec in s.modality_specs.items():
        out.append({"id": m, "label": LABELS.get(m, m.capitalize()), "extensions": spec["extensions"],
                    "trained": Detector.path_for(m).exists(), "default_pretrained_model": model_registry.default_for(m),
                    "pretrained_models": [x["id"] for x in model_registry.models_for(m)],
                    "folders": {"real": spec["real_folder"], "fake": spec["fake_folder"]}})
    return {"auto": "Choose 'auto' to detect the type from the file extension", "data_types": out}


@router.get("/system/storage", summary="Where data is kept: database and file storage back-ends, disk space (admin)")
def storage_info(user=Depends(security.require("settings.manage"))):
    import shutil
    from aivd.config import PROJECT_DIR
    from .. import db
    from ..config import get_server_settings
    from ..storage import get_storage
    cfg = get_server_settings()
    du = shutil.disk_usage(PROJECT_DIR)
    return {"database": db.info(), "storage": get_storage().describe(),
            "disk": {"free_gb": round(du.free / 1e9, 1), "total_gb": round(du.total / 1e9, 1)},
            "uploads": {"max_upload_gb": cfg.max_upload_gb, "chunk_mb": cfg.chunk_mb}}


@router.get("/info", summary="App information: verdict thresholds, approach, lecture map, the hackathon brief")
def info(user=Depends(security.current_user)):
    s = get_settings()
    rc = load_json(CONFIG_DIR / "report_content.json")
    lm = load_json(CONFIG_DIR / "lecture_map.json")
    return {"app": APP_NAME, "version": __version__,
            "verdict": {"likely_real_below": s.verdict["real_below"], "likely_ai_above": s.verdict["ai_above"]},
            "sampling": s.sampling, "brief": rc.get("brief", {}), "libraries": rc.get("libraries", []),
            "lecture_map": lm, "busy_jobs": len(jobs.busy()),
            "report_formats": get_server_settings().report_formats,
            "security": {"session_idle_minutes": get_server_settings().session_idle_minutes,
                         "session_max_hours": get_server_settings().token_hours,
                         "max_sessions_per_user": get_server_settings().max_sessions,
                         "min_password_length": get_server_settings().min_password,
                         "login_attempts_per_minute": get_server_settings().login_rate,
                         "api_requests_per_minute": get_server_settings().api_rate,
                         "upload_requests_per_minute": get_server_settings().upload_rate,
                         "audit_retention_days": get_server_settings().audit_days},
            "role": user["role"],
            "uploads": {"max_upload_gb": get_server_settings().max_upload_gb,
                        "chunk_mb": get_server_settings().chunk_mb}}


@router.get("/system/limits", summary="Thresholds the app uses to warn about very large datasets, and the file types it knows")
def limits(user=Depends(security.current_user)):
    from .. import datasets as lib
    return lib.limits()


@router.get("/system/training-guidance", summary="The numbers behind the training advice (admin can change them)")
def guidance(user=Depends(security.current_user)):
    from aivd.config import training_guidance
    return training_guidance()


@router.put("/system/training-guidance", summary="Change the numbers behind the training advice (admin)")
def set_guidance(body: TrainingGuidanceUpdate, user=Depends(security.require("settings.manage"))):
    import json
    cfg_file = CONFIG_DIR / "server.json"
    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
    raw.setdefault("training", {}).update({k: v for k, v in body.model_dump().items() if v is not None})
    cfg_file.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    from aivd.config import training_guidance
    return training_guidance()
