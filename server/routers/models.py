"""
Pretrained (open-source) models: see which ones each data type can use, download them from the
internet into model_store/ (to use offline), import a folder you already have, update or delete
the local copy, or add another Hugging Face model to the catalogue.
"""
from fastapi import APIRouter, Depends, HTTPException, status

from aivd import fsbrowse, model_auth, model_registry

from .. import jobs, security
from ..schemas import (CustomModel, DataType, Job, LocalModel, LocalScan, Message, ModelAccessTest, ModelAccessUpdate,
                       ModelFamily, ModelImport)

router = APIRouter(prefix="/models", tags=["Pretrained models"])


def _one(model_id: str) -> dict:
    for m in model_registry.models_for():
        if m["id"] == model_id:
            return m
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown model '{model_id}'")


@router.get("", summary="Pretrained models in the catalogue, optionally for one data type")
def list_models(data_type: DataType | None = None, user=Depends(security.current_user)):
    return {"store_folder": str(model_registry.store_dir()),
            "default": {d: model_registry.default_for(d) for d in ("video", "image", "audio", "text")},
            "models": model_registry.models_for(data_type),
            "auto": {**{k: v for k, v in model_registry.auto_settings().items() if not k.startswith("_")},
                     "models": model_registry.auto_models(), "missing": model_registry.missing_auto_models()}}


@router.get("/access", summary="Model access: how the app signs in to Hugging Face (no token is ever returned)")
def access_status(user=Depends(security.require("models.manage"))):
    """Shows, for every kind of data, whether a token is set and where it comes from (an environment variable,
    this app, or configs/model_access.json), plus the endpoint, proxy and time-out. Tokens are shown masked."""
    return model_auth.status()


@router.put("/access", summary="Save model access settings and tokens")
def access_update(body: ModelAccessUpdate, user=Depends(security.require("models.manage"))):
    """tokens: {"default": "hf_...", "video": "", ...} - an empty string removes a saved token. Tokens are kept in
    secrets/model_tokens.json on the server computer (not in configs/). token_env: {"default": "MY_ENV_NAME"}."""
    try:
        model_auth.update(body.endpoint, body.proxy, body.timeout_seconds, body.tokens, body.token_env)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    return model_auth.status()


@router.post("/access/test", summary="Test the sign-in: who am I on Hugging Face, and can I reach this model?")
def access_test(body: ModelAccessTest | None = None, user=Depends(security.require("models.manage"))):
    body = body or ModelAccessTest()
    if body.model_id:
        _one(body.model_id)
    return model_auth.test(body.model_id, body.data_type)


@router.get("/local/browse", summary="Folder picker for models (same as GET /fs/browse with marker=config.json; kept for older clients)")
def browse_local(path: str = "", user=Depends(security.require("models.manage"))):
    try:
        return fsbrowse.browse(path, False, "config.json")
    except (FileNotFoundError, NotADirectoryError, PermissionError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.post("/local/scan", summary="Look for model folders (config.json + weights) inside a folder on this computer")
def scan_local(body: LocalScan, user=Depends(security.require("models.manage"))):
    found = model_registry.scan_folder(body.folder)
    return {"folder": body.folder, "found": found,
            "message": f"{len(found)} model folder(s) found" if found else "no model folder found here (a model folder holds config.json and model.safetensors)"}


@router.post("/local", status_code=201, summary="Add a model that is already on this computer to the list (use it in place, or copy it)")
def add_local(body: LocalModel, user=Depends(security.require("models.manage"))):
    try:
        model_registry.register_local(body.id or "", body.folder, body.family, body.label, body.data_types, body.mode, body.default)
    except KeyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e).strip("'\""))
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    from .. import audit
    audit.log("model.add_local", user["username"], body.id or body.folder, detail=f"mode={body.mode}")
    return _one(model_registry._slug(body.id or model_registry.inspect_folder(body.folder)["name"]))


@router.get("/families", summary="Model families: what kinds of pretrained model the app can use")
def list_families(user=Depends(security.current_user)):
    """Built-in families (CLIP, ResNet, ViT, ConvNeXt, DINOv2, EfficientNet, Swin, RegNet, MobileNet, wav2vec 2.0,
    GPT-2) and the ones you added. Each is served by one feature plug-in."""
    return {"families": model_registry.family_list(),
            "plugins": [{"id": k, **v} for k, v in model_registry.PLUGINS.items()]}


@router.post("/families", status_code=201, summary="Add a model family")
def add_family(body: ModelFamily, user=Depends(security.require("models.manage"))):
    try:
        f = model_registry.add_family(body.id, body.label, body.plugin, body.model_types, body.data_types)
    except KeyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    from .. import audit
    audit.log("model.family_add", user["username"], f["id"], detail=f"plugin={body.plugin}")
    return f


@router.delete("/families/{family_id}", response_model=Message, summary="Remove a model family you added")
def remove_family(family_id: str, user=Depends(security.require("models.manage"))):
    try:
        model_registry.remove_family(family_id)
    except KeyError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    from .. import audit
    audit.log("model.family_remove", user["username"], family_id)
    return {"message": f"family {family_id} removed"}


@router.get("/{model_id}", summary="One pretrained model")
def get_model(model_id: str, user=Depends(security.current_user)):
    return _one(model_id)


@router.post("/auto-download", response_model=Job, status_code=202,
             summary="Download every recommended free model that is missing (CLIP, wav2vec 2.0, GPT-2) in one job")
def auto_download(user=Depends(security.require("models.manage"))):
    missing = model_registry.missing_auto_models()
    if not missing:
        raise HTTPException(status.HTTP_409_CONFLICT, "all recommended models are already on this computer")
    return jobs.start("model_download", ["-m", "tools.model_tool", "auto"], {"model_id": "all recommended", "models": missing},
                      user["username"])


@router.get("/{model_id}/check", summary="Is there a complete local copy (= works offline)? What would happen next?")
def check_model(model_id: str, user=Depends(security.current_user)):
    _one(model_id)
    return model_registry.check(model_id)


@router.post("/{model_id}/download", response_model=Job, status_code=202,
             summary="Download or update the local copy from Hugging Face (background job)")
def download(model_id: str, force: bool = False, user=Depends(security.require("models.manage"))):
    """Without force, a complete local copy (or one in the Hugging Face cache) is used and nothing is downloaded."""
    _one(model_id)
    return jobs.start("model_download", ["-m", "tools.model_tool", "download", model_id, *(["--force"] if force else [])],
                      {"model_id": model_id}, user["username"])


@router.post("/{model_id}/import", response_model=Job, status_code=202,
             summary="Copy a model folder from this computer, or from the Hugging Face cache (background job)")
def import_model(model_id: str, body: ModelImport | None = None, user=Depends(security.require("models.manage"))):
    _one(model_id)
    args = ["-m", "tools.model_tool", "import", model_id] + ([body.folder] if body and body.folder else [])
    return jobs.start("model_import", args, {"model_id": model_id, "folder": body.folder if body else None},
                      user["username"])


@router.delete("/{model_id}/local", response_model=Message,
               summary="Delete the downloaded/imported copy (optionally the Hugging Face cache copy too). A folder used in place is only unlinked, never deleted")
def delete_local(model_id: str, include_cache: bool = False, force: bool = False, user=Depends(security.require("models.manage"))):
    m = _one(model_id)
    users = model_registry.used_by(model_id)
    if users and not force and not m.get("local_dir"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"the trained {', '.join(users)} detector was made with {model_id} and needs it to score new files. "
                            "Delete it anyway with force=true (the detector then has to be trained again or the model downloaded again).")
    r = model_registry.delete_copies(model_id, include_cache)
    from .. import audit
    audit.log("model.delete_local", user["username"], model_id, detail=f"freed={r['freed_mb']}MB cache={include_cache}")
    if r.get("unlinked") is not None and "unlinked" in r:
        return {"message": "the folder was removed from the list; its files were not touched"}
    return {"message": (f"deleted {', '.join(r['deleted'])}, freed {r['freed_mb']} MB" if r["deleted"] else "there was no local copy")}


@router.post("", status_code=201, summary="Add another Hugging Face model to the catalogue")
def add_model(body: CustomModel, user=Depends(security.require("models.manage"))):
    if body.id in model_registry.catalog():
        raise HTTPException(status.HTTP_409_CONFLICT, "a model with this id already exists")
    fams = model_registry.families()
    if body.family not in fams:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown family '{body.family}'; known: {', '.join(fams)}")
    entry = body.model_dump(exclude={"id"})
    entry["data_types"] = [t for t in (body.data_types or fams[body.family]["data_types"])
                           if t in fams[body.family]["data_types"]] or fams[body.family]["data_types"]
    entry["default_for"] = []
    entry["custom"] = True
    model_registry.add_custom(body.id, entry)
    return _one(body.id)


@router.delete("/{model_id}", response_model=Message, summary="Remove a model you added from the catalogue")
def remove_model(model_id: str, user=Depends(security.require("models.manage"))):
    m = _one(model_id)
    if m.get("local_dir"):
        model_registry.unlink_local(model_id)
        return {"message": f"{model_id} removed from the list; the folder {m['local_dir']} was not touched"}
    if not m.get("custom"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "only models added through the API can be removed; "
                            "built-in ones can be edited in configs/models.json")
    model_registry.remove_local(model_id)
    model_registry.remove_custom(model_id)
    return {"message": f"{model_id} removed"}
