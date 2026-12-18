"""
Pretrained model catalogue (configs/models.json) and the local model store.

Every pretrained model can be used in one of two ways:
  * online  - loaded by its Hugging Face id ("openai/clip-vit-base-patch32"); the first use downloads it
              into the Hugging Face cache on this computer;
  * local   - a copy kept in model_store/<id>/, downloaded once through the app or imported from a
              folder (for example one copied from a USB stick). It works without internet.

Each model belongs to a "family", and each family is served by one feature plug-in:
  clip, resnet, vit, convnext, dinov2, efficientnet, swin, regnet, mobilenet -> clip_embedding (video, image;
           every image model is loaded with the class that matches its own config.json)
  wav2vec2 -> audio_embedding (audio)
  gpt2     -> text_perplexity (text)
Built-in families are defined below; more can be added (and removed again) in configs/models.json -> "families",
through the API (POST/DELETE /api/v1/models/families) or the Pretrained models page.
"""
from __future__ import annotations

import json
import os
import time
import shutil
from pathlib import Path

from .config import CONFIG_DIR, PROJECT_DIR, load_json

from collections.abc import Mapping

# what each feature plug-in can do with a pretrained model
PLUGINS = {
    "clip_embedding": {"label": "Image fingerprint (frozen image model)", "data_types": ["video", "image"]},
    "audio_embedding": {"label": "Audio fingerprint (frozen speech model)", "data_types": ["audio"]},
    "text_perplexity": {"label": "Text predictability (language model perplexity)", "data_types": ["text"]},
}
_IMG = ["video", "image"]
BUILTIN_FAMILIES = {
    "clip": {"label": "CLIP", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["clip", "clip_vision_model"]},
    "resnet": {"label": "ResNet", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["resnet"]},
    "vit": {"label": "ViT / DeiT / BEiT", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["vit", "deit", "beit"]},
    "convnext": {"label": "ConvNeXt", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["convnext", "convnextv2"]},
    "dinov2": {"label": "DINOv2", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["dinov2"]},
    "efficientnet": {"label": "EfficientNet", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["efficientnet"]},
    "swin": {"label": "Swin Transformer", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["swin", "swinv2"]},
    "regnet": {"label": "RegNet", "plugin": "clip_embedding", "data_types": _IMG, "model_types": ["regnet"]},
    "mobilenet": {"label": "MobileNet / MobileViT", "plugin": "clip_embedding", "data_types": _IMG,
                  "model_types": ["mobilenet_v1", "mobilenet_v2", "mobilevit"]},
    "wav2vec2": {"label": "wav2vec 2.0", "plugin": "audio_embedding", "data_types": ["audio"], "model_types": ["wav2vec2"]},
    "gpt2": {"label": "GPT-2", "plugin": "text_perplexity", "data_types": ["text"], "model_types": ["gpt2"]},
}


def families() -> dict:
    """Every model family: the built-in ones plus those added in configs/models.json -> families."""
    out = {k: {**v, "builtin": True} for k, v in BUILTIN_FAMILIES.items()}
    try:
        custom = _raw().get("families") or {}
    except Exception:  # noqa: BLE001
        custom = {}
    for k, v in custom.items():
        if k in BUILTIN_FAMILIES or not isinstance(v, dict) or v.get("plugin") not in PLUGINS:
            continue
        out[k] = {"label": v.get("label") or k, "plugin": v["plugin"],
                  "data_types": v.get("data_types") or PLUGINS[v["plugin"]]["data_types"],
                  "model_types": [str(t).lower() for t in v.get("model_types") or []], "builtin": False}
    return out


def family_list() -> list[dict]:
    """Families for the API and the UI, with the models that use each."""
    cat = catalog()
    return [{"id": k, **v, "plugin_label": PLUGINS[v["plugin"]]["label"],
             "models": sorted(mid for mid, m in cat.items() if m.get("family") == k)}
            for k, v in families().items()]


def add_family(family_id: str, label: str, plugin: str, model_types: list[str] | None = None,
               data_types: list[str] | None = None) -> dict:
    fid = _slug(family_id)
    if not fid:
        raise ValueError("give the family an id")
    if plugin not in PLUGINS:
        raise ValueError(f"unknown plug-in '{plugin}'; choose one of {', '.join(PLUGINS)}")
    if fid in families():
        raise KeyError(f"a family with the id '{fid}' already exists")
    allowed = PLUGINS[plugin]["data_types"]
    types = [t for t in (data_types or allowed) if t in allowed] or allowed
    raw = _raw()
    raw.setdefault("families", {})[fid] = {"label": label or fid, "plugin": plugin, "data_types": types,
                                           "model_types": [str(t).strip().lower() for t in (model_types or []) if str(t).strip()]}
    with open(CATALOG_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2)
    return {"id": fid, **families()[fid]}


def remove_family(family_id: str):
    if family_id in BUILTIN_FAMILIES:
        raise ValueError(f"'{family_id}' is a built-in family and cannot be removed")
    raw = _raw()
    if family_id not in (raw.get("families") or {}):
        raise KeyError(f"unknown family '{family_id}'")
    users = sorted(mid for mid, m in raw["models"].items() if m.get("family") == family_id)
    if users:
        raise ValueError(f"the family '{family_id}' is used by {', '.join(users)}: remove or change those models first")
    raw["families"].pop(family_id)
    with open(CATALOG_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2)


def family_for_type(model_type: str) -> str | None:
    """The family of a model folder, from the model_type in its config.json (exact match first, then partial)."""
    mt = str(model_type or "").lower()
    if not mt:
        return None
    fams = families()
    for k, v in fams.items():
        if mt in v.get("model_types", []):
            return k
    for k, v in fams.items():
        if any(t and t in mt for t in v.get("model_types", [])):
            return k
    return None


class _FamilyPlugin(Mapping):
    """family -> feature plug-in, read live from families() (kept under its old name for existing callers)."""

    def __getitem__(self, fam):
        return families()[fam]["plugin"]

    def __iter__(self):
        return iter(families())

    def __len__(self):
        return len(families())


FAMILY_PLUGIN = _FamilyPlugin()
CATALOG_FILE = CONFIG_DIR / "models.json"
WEIGHT_PATTERNS = ["*.json", "*.safetensors", "*.txt", "*.model", "merges.txt", "vocab*"]


def _raw():
    with open(CATALOG_FILE, encoding="utf-8") as f:
        return json.load(f)


def store_dir() -> Path:
    return PROJECT_DIR / load_json(CATALOG_FILE).get("store_dir", "model_store")


def catalog() -> dict:
    return load_json(CATALOG_FILE)["models"]


def get(model_id: str) -> dict:
    cat = catalog()
    if model_id not in cat:
        raise KeyError(f"unknown model '{model_id}'. Known: {', '.join(cat)}")
    return {"id": model_id, **cat[model_id]}


def store_path(model_id: str) -> Path:
    """Where the app keeps its OWN copy (download or import)."""
    return store_dir() / model_id


def linked_dir(model_id: str) -> Path | None:
    """A model folder registered 'in place' (Models page -> Use a model from this computer): used where it is, never
    copied, never changed and never deleted by the app."""
    d = catalog().get(model_id, {}).get("local_dir")
    return Path(d) if d else None


def local_path(model_id: str) -> Path:
    return linked_dir(model_id) or store_path(model_id)


def _torch_allows_bin() -> bool:
    """transformers refuses pytorch_model.bin files with PyTorch older than 2.6 (a security rule), so they
    only count as usable weights when PyTorch is 2.6 or newer."""
    return _torch_allows_bin_cached()


import functools  # noqa: E402


@functools.lru_cache(maxsize=1)
def _torch_allows_bin_cached() -> bool:
    try:
        from importlib.metadata import version
        parts = version("torch").split("+")[0].split(".")
        return (int(parts[0]), int(parts[1])) >= (2, 6)
    except Exception:  # noqa: BLE001  (torch not installed: nothing can load anyway, do not block)
        return True


@functools.lru_cache(maxsize=256)
def _safetensors_ok(path: str, size: int, mtime: float) -> bool:
    """True when the file is a complete safetensors file (its header says how long it must be)."""
    import json as _json
    import struct
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n <= 0 or n > 100_000_000:
                return False
            header = _json.loads(f.read(n))
        end = max((v["data_offsets"][1] for k, v in header.items() if k != "__metadata__"), default=0)
        return size == 8 + n + end
    except Exception:  # noqa: BLE001
        return False


def usable_weights(folder: Path) -> tuple[Path | None, str]:
    """(weights file, problem). A complete model.safetensors is best; pytorch_model.bin only with PyTorch >= 2.6."""
    if os.environ.get("AIVD_OFFLINE_TEST") == "1":
        for f in list(folder.glob("*.safetensors")) + list(folder.glob("*.bin")):
            return f, ""
    bad = []
    for f in sorted(folder.glob("*.safetensors")):
        st = f.stat()
        if _safetensors_ok(str(f), st.st_size, st.st_mtime):
            return f, ""
        bad.append(f.name)
    bins = sorted(folder.glob("pytorch_model*.bin"))
    if bins:
        if _torch_allows_bin():
            return bins[0], ""
        return None, ("this copy only has pytorch_model.bin, which needs PyTorch 2.6 or newer "
                      "(run: pip install -U torch) or a download that includes model.safetensors")
    if bad:
        return None, f"{', '.join(bad)} is incomplete (the download was cut off): download it again"
    return None, "no weights file (model.safetensors) in the folder"


_INFO: dict = {}


def _info(model_id: str) -> dict:
    """{local, problem, size_mb} of a model folder, recalculated only when its files change (not on every request)."""
    from .fastfs import dir_size_mb, signature
    p = local_path(model_id)
    sig = signature(p) if p.exists() else ()
    hit = _INFO.get(str(p))
    if hit and hit[0] == sig:
        return hit[1]
    if not sig:
        out = {"local": False, "problem": "", "size_mb": 0.0}
    elif not (p / "config.json").exists():
        out = {"local": False, "problem": "config.json is missing: download it again", "size_mb": dir_size_mb(p)}
    else:
        w, why = usable_weights(p)
        out = {"local": w is not None, "problem": why, "size_mb": dir_size_mb(p)}
    _INFO[str(p)] = (sig, out)
    return out


def weights_problem(model_id: str) -> str:
    """Why the local copy cannot be used ('' when it can, or when there is no copy)."""
    return _info(model_id)["problem"]


def is_local(model_id: str) -> bool:
    return _info(model_id)["local"]


def local_size_mb(model_id: str) -> float:
    return _info(model_id)["size_mb"]


def folder_size_mb(p: Path) -> float:
    from .fastfs import dir_size_mb
    return dir_size_mb(p) if p.exists() else 0.0


def hf_cache_path(model_id: str) -> Path | None:
    if not catalog().get(model_id, {}).get("repo"):
        return None
    """The copy Hugging Face already keeps in its own cache (from an earlier online use), if any."""
    repo = get(model_id)["repo"]
    roots = [os.environ.get("HF_HUB_CACHE"),
             os.path.join(os.environ["HF_HOME"], "hub") if os.environ.get("HF_HOME") else None,
             os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")]
    for r in filter(None, roots):
        snaps = Path(r) / ("models--" + repo.replace("/", "--")) / "snapshots"
        if snaps.exists():
            for snap in sorted(snaps.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if (snap / "config.json").exists() and usable_weights(snap)[0] is not None:
                    return snap
    return None


def _hf_roots() -> list[Path]:
    roots = [os.environ.get("HF_HUB_CACHE"),
             os.path.join(os.environ["HF_HOME"], "hub") if os.environ.get("HF_HOME") else None,
             os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")]
    return [Path(r) for r in roots if r]


def hf_cache_folder(model_id: str) -> Path | None:
    """The whole 'models--org--name' folder Hugging Face keeps for this model (None when there is none)."""
    repo = catalog().get(model_id, {}).get("repo")
    if not repo:
        return None
    for r in _hf_roots():
        d = r / ("models--" + repo.replace("/", "--"))
        if d.is_dir():
            return d
    return None


def used_by(model_id: str) -> list[str]:
    """Data types whose trained detector was made with this model (it needs the model again to score new files)."""
    from .config import get_settings

    def read_json(path, default=None):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default
    s = get_settings()
    out = []
    for t in s.enabled_modalities:
        d = s.models_dir_for(t)
        if (d / "detector.joblib").exists() and ((read_json(d / "model_card.json", {}) or {}).get("pretrained_model") or {}).get("id") == model_id:
            out.append(t)
    return out


def delete_copies(model_id: str, include_cache: bool = False) -> dict:
    """Delete the downloaded/imported copy in model_store, and optionally the Hugging Face cache copy.
    A folder registered in place is only forgotten (never deleted). Returns what was freed."""
    freed, what = 0.0, []
    if linked_dir(model_id):
        unlink_local(model_id)
        return {"freed_mb": 0.0, "deleted": [], "unlinked": str(linked_dir(model_id) or "")}
    p = store_path(model_id)
    if p.exists():
        freed += folder_size_mb(p)
        shutil.rmtree(p)
        what.append("model_store")
    if include_cache:
        c = hf_cache_folder(model_id)
        if c is not None:
            freed += folder_size_mb(c)
            shutil.rmtree(c, ignore_errors=True)
            what.append("huggingface_cache")
    _INFO.clear()
    return {"freed_mb": round(freed, 1), "deleted": what}


def default_for(data_type: str) -> str | None:
    for mid, m in catalog().items():
        if data_type in m.get("default_for", []):
            return mid
    return None


def models_for(data_type: str | None = None) -> list[dict]:
    out = []
    for mid, m in catalog().items():
        if data_type and data_type not in m["data_types"]:
            continue
        out.append({"id": mid, **m, "plugin": FAMILY_PLUGIN.get(m["family"]), "family_label": _family_label(m["family"]),
                    "downloaded": is_local(mid), "local_path": str(local_path(mid)) if is_local(mid) else None,
                    "local_size_mb": local_size_mb(mid) if is_local(mid) else 0.0,
                    "in_huggingface_cache": hf_cache_path(mid) is not None,
                    "used_by": used_by(mid) if is_local(mid) else [],
                    "problem": weights_problem(mid)})
    return out


def resolve(model_id: str, source: str = "auto") -> str:
    """What to pass to from_pretrained: the local folder, or the Hugging Face id.
    source: 'local' (must be downloaded), 'online' (always the Hugging Face id), 'auto' (local if present)."""
    m = get(model_id)
    if source == "local" or (source == "auto" and is_local(model_id)):
        if not is_local(model_id):
            raise FileNotFoundError(f"model '{model_id}' is not in {store_dir()}. Download or import it first "
                                    "(Models page, or POST /api/v1/models/{id}/download).")
        return str(local_path(model_id))
    if not m.get("repo"):
        raise FileNotFoundError(f"model '{model_id}' was added from a folder on this computer ({m.get('local_dir', '?')}) "
                                f"and that folder is not usable now: {weights_problem(model_id) or 'it is missing'}")
    return m["repo"]


def apply(settings, model_id: str | None, source: str = "auto", data_type: str | None = None):
    """Point the matching plug-in at the chosen model. model_id None/'none' switches that plug-in off.
    Returns a short description for logs and the model card."""
    if model_id in (None, "", "none"):
        plugins = {FAMILY_PLUGIN[get(mid)["family"]] for mid in catalog()
                   if (data_type is None or data_type in get(mid)["data_types"]) and get(mid)["family"] in FAMILY_PLUGIN}
        for p in plugins:
            settings.features["enabled"][p] = False
        return {"id": "none", "ref": None, "source": None, "family": None}
    m = get(model_id)
    if source in ("auto", "local"):
        check_and_prepare(model_id, allow_download=(source == "auto" and auto_settings().get("enabled")
                                                    and auto_settings().get("on_first_use")
                                                    and os.environ.get("AIVD_OFFLINE_TEST") != "1"), log=print)
    ref = resolve(model_id, source)
    fam = m["family"]
    plugin = FAMILY_PLUGIN.get(fam)
    if plugin is None:
        raise KeyError(f"model '{model_id}' has the family '{fam}', which is not defined (Pretrained models -> Model families)")
    if plugin == "clip_embedding":
        settings.clip["model_name"] = ref
    elif plugin == "audio_embedding":
        settings.audio["embedding_model"] = ref
    elif plugin == "text_perplexity":
        settings.text["perplexity_model"] = ref
    settings.features["enabled"][plugin] = True
    if ref == str(local_path(model_id)):
        os.environ["HF_HUB_OFFLINE"] = "1"          # local copy: never touch the internet
    else:                                           # online: sign in with the token set in configs/model_access.json etc.
        from . import model_auth
        model_auth.apply_env(model_id, data_type)
    return {"id": model_id, "ref": ref, "source": "local" if ref == str(local_path(model_id)) else "online",
            "family": fam}


def check_and_prepare(model_id: str, allow_download: bool = True, log=print) -> str:
    """Look before downloading. Returns what was done: 'ready' (a complete local copy exists: nothing is
    downloaded), 'copied' (taken from the Hugging Face cache on this computer), 'downloaded', or 'missing'.
    An incomplete or unusable copy is repaired: files that are already complete are kept, only the rest is fetched."""
    if is_local(model_id):
        log(f"[models] {model_id}: found in {local_path(model_id)} ({folder_size_mb(local_path(model_id))} MB) - using it, nothing to download")
        return "ready"
    problem = weights_problem(model_id)
    if problem:
        log(f"[models] {model_id}: the local copy cannot be used ({problem})")
    cached = hf_cache_path(model_id)
    if cached is not None:
        log(f"[models] {model_id}: found in the Hugging Face cache on this computer - copying it, no download")
        try:
            import_folder(model_id, None, log)
            return "copied"
        except Exception as e:  # noqa: BLE001
            log(f"[models] could not copy it from the cache: {e}")
    if not allow_download:
        return "missing"
    log(f"[models] {model_id}: not on this computer yet - downloading it once (free, open source)...")
    try:
        download(model_id, log)
        return "downloaded"
    except Exception as e:  # noqa: BLE001
        log(f"[warning] {model_id} could not be downloaded: {e}")
        return "missing"


def _repo_files(repo: str) -> tuple[list[str], dict]:
    """Top-level file names of the repository and their sizes (raises when the repository cannot be listed)."""
    from huggingface_hub import HfApi
    info = HfApi().model_info(repo, files_metadata=True)
    sizes = {s.rfilename: (s.size or 0) for s in info.siblings}
    return [f for f in sizes if "/" not in f], sizes


def _wanted(top: list[str]) -> list[str]:
    """The files the app needs: configs, tokenizer files, and ONE weights file (safetensors preferred)."""
    small = [f for f in top if f.endswith((".json", ".txt", ".model")) or f.startswith("vocab") or f == "merges.txt"]
    small = [f for f in small if f not in ("README.md",) and not f.startswith(("flax_", "tf_", "rust_"))]
    if "model.safetensors" in top:
        return small + ["model.safetensors"]
    shards = sorted(f for f in top if f.endswith(".safetensors"))
    if shards:
        return small + shards
    bins = sorted(f for f in top if f.startswith("pytorch_model") and f.endswith(".bin"))
    return small + bins


def _http_fetch(repo: str, filename: str, dest: Path, expected: int, log) -> None:
    """Plain HTTPS download with resume: the last resort when huggingface_hub's own transfer fails."""
    import requests
    endpoint = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    url = f"{endpoint}/{repo}/resolve/main/{filename}"
    part = dest / (filename + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "aivd-team-phoenix"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=True) as r:
        if r.status_code == 416:                               # already complete
            have = expected
        else:
            r.raise_for_status()
            mode = "ab" if r.status_code == 206 else "wb"
            last = 0.0
            with open(part, mode) as f:
                got = have if mode == "ab" else 0
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    if expected and time.time() - last > 5:
                        last = time.time()
                        log(f"    {filename}: {got / 1e6:.0f} of {expected / 1e6:.0f} MB")
    part.replace(dest / filename)


def _fetch_file(repo: str, filename: str, dest: Path, expected: int, log) -> None:
    """One file, three ways: huggingface_hub; huggingface_hub without the Xet transfer; plain HTTPS with resume."""
    from huggingface_hub import hf_hub_download
    errors = []
    for attempt in ("hub", "hub-no-xet", "http"):
        try:
            if attempt == "hub":
                hf_hub_download(repo_id=repo, filename=filename, local_dir=str(dest))
            elif attempt == "hub-no-xet":
                os.environ["HF_HUB_DISABLE_XET"] = "1"
                os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
                try:
                    from huggingface_hub import constants as c
                    c.HF_HUB_DISABLE_XET = True
                except Exception:  # noqa: BLE001
                    pass
                log(f"    retrying {filename} without the Xet accelerator ...")
                hf_hub_download(repo_id=repo, filename=filename, local_dir=str(dest), force_download=True)
            else:
                log(f"    retrying {filename} with a plain HTTPS download (resumes if cut) ...")
                _http_fetch(repo, filename, dest, expected, log)
            if expected and (dest / filename).exists() and (dest / filename).stat().st_size != expected:
                raise IOError(f"{filename} has {(dest / filename).stat().st_size} bytes, expected {expected}")
            return
        except Exception as e:  # noqa: BLE001
            errors.append(f"{attempt}: {type(e).__name__}: {str(e)[:160]}")
    raise RuntimeError(f"could not download {filename} from {repo} (tried 3 ways). {' | '.join(errors)}")


def download(model_id: str, log=print) -> Path:
    """Download (or repair) the local copy from Hugging Face: only the files the app needs, one by one, each
    checked for completeness, with two automatic fallbacks per file."""
    from . import model_auth
    m = get(model_id)
    if m.get("local_dir") or not m.get("repo"):
        raise RuntimeError(f"{model_id} uses the folder {m.get('local_dir', '(none)')} on this computer; there is nothing to download. "
                           "Fix the folder, or remove the model from the list.")
    applied = model_auth.apply_env(model_id, (m.get("data_types") or [None])[0])
    log("Signing in: " + (f"using the token from {applied['source']}" if applied["signed_in"] else
                          "no token set (anonymous). If this fails with 401, 403 or 429, set a token: "
                          "Settings -> Model access, or see docs/AUTHENTICATION.md"))
    dest = store_path(model_id)
    dest.mkdir(parents=True, exist_ok=True)
    log(f"Downloading {m['repo']} (about {m.get('approx_size_mb', '?')} MB) into {dest} ...")
    if os.environ.get("AIVD_OFFLINE_TEST") == "1":       # automated tests only: no internet, placeholder files
        (dest / "config.json").write_text("{}")
        (dest / "model.safetensors").write_bytes(b"")
        log(f"[ok] {model_id} ready (offline test placeholder)")
        return dest
    try:
        top, sizes = _repo_files(m["repo"])
    except Exception as e:  # noqa: BLE001  - the repository itself could not be read
        raise RuntimeError(model_auth.explain_error(e, model_id)) from None
    files = _wanted(top)
    if not any(f.endswith((".safetensors", ".bin")) for f in files):
        raise RuntimeError(f"{m['repo']} has no weights file on its main branch. Choose another model or import a folder.")
    fmt = "safetensors" if any(f.endswith(".safetensors") for f in files) else "pytorch .bin"
    if fmt == "pytorch .bin" and not _torch_allows_bin():
        raise RuntimeError(f"{m['repo']} only has pytorch_model.bin and your PyTorch is older than 2.6, which cannot load it. "
                           "Fix: pip install -U torch   (or choose a model that has model.safetensors).")
    for k, name in enumerate(files, 1):
        target = dest / name
        want = sizes.get(name, 0)
        if target.exists() and (not want or target.stat().st_size == want) and \
                (not name.endswith(".safetensors") or _safetensors_ok(str(target), target.stat().st_size, target.stat().st_mtime)):
            continue                                                   # already complete: not fetched again
        log(f"  [{k}/{len(files)}] {name} ({want / 1e6:.1f} MB)" if want > 1e6 else f"  [{k}/{len(files)}] {name}")
        try:
            _fetch_file(m["repo"], name, dest, want, log)
        except RuntimeError as e:
            raise RuntimeError(
                f"{e}\nThe repository {m['repo']} exists, so this is not a wrong name: something between this computer and "
                "Hugging Face is cutting the big-file download (antivirus or firewall that inspects HTTPS, VPN, proxy, or a "
                "slow connection). Try: another network (for example a phone hotspot), pause the antivirus for a minute, "
                "or download the model folder on another computer and use 'Import a folder' on the Pretrained models page."
            ) from None
    if not is_local(model_id):
        raise RuntimeError(f"{m['repo']} was downloaded but is not usable: {weights_problem(model_id) or 'no weights'}.")
    shutil.rmtree(dest / ".cache", ignore_errors=True)
    log(f"[ok] {model_id} ready ({folder_size_mb(dest)} MB, {fmt})")
    return dest


def auto_settings() -> dict:
    """configs/models.json -> auto_download: which models are fetched automatically and when."""
    d = {"enabled": True, "on_server_start": True, "on_first_use": True, "models": "defaults"}
    d.update(_raw().get("auto_download", {}))
    return d


def auto_models() -> list[str]:
    """Ids of the models that should be on this computer: the defaults of every data type (the free models
    named in the lectures: CLIP, wav2vec 2.0, GPT-2) or the list in configs/models.json."""
    cfg = auto_settings()
    if isinstance(cfg["models"], list):
        return [m for m in cfg["models"] if m in catalog()]
    out = []
    for mid, m in catalog().items():
        if m.get("default_for") and mid not in out:
            out.append(mid)
    return out


def missing_auto_models() -> list[str]:
    return [m for m in auto_models() if not is_local(m)]


def check(model_id: str) -> dict:
    """Look at one model without changing anything: is there a complete local copy (the same thing as 'works
    offline'), is a copy in the Hugging Face cache, what is wrong with a broken copy, and what happens next."""
    m = get(model_id)
    p = local_path(model_id)
    ok = is_local(model_id)
    problem = weights_problem(model_id)
    cached = hf_cache_path(model_id)
    weights = usable_weights(p)[0] if p.exists() else None
    if ok:
        action, msg = "use_local", "A complete local copy is on this computer. It is used as it is: nothing is downloaded and no internet is needed."
    elif cached is not None:
        action, msg = "copy_cache", "A copy exists in the Hugging Face cache on this computer. It is copied into the app's model store (no internet needed)."
    elif problem:
        action, msg = "repair", f"The local copy cannot be used: {problem}. Only the missing or broken files are downloaded again."
    else:
        action, msg = "download", "There is no local copy yet. It is downloaded once (about %s MB) and kept for offline use." % m.get("approx_size_mb", "?")
    return {"id": model_id, "label": m.get("label"), "local": ok, "offline_ready": ok, "path": str(p) if ok else None,
            "size_mb": folder_size_mb(p) if ok else 0.0, "weights_file": weights.name if weights else None,
            "problem": problem, "in_huggingface_cache": cached is not None, "action": action, "message": msg,
            "approx_size_mb": m.get("approx_size_mb")}


def ensure_local(model_id: str, log=print) -> bool:
    """Make sure a local copy exists: copy it from the Hugging Face cache if it is there, else download it.
    Returns True when a local copy exists afterwards. Never raises (the caller can still go online)."""
    check_and_prepare(model_id, True, log)
    return is_local(model_id)


def import_folder(model_id: str, folder: str | None = None, log=print) -> Path:
    """Copy a model folder that is already on this computer (config.json + weights) into the store.
    Without a folder, the copy in the Hugging Face cache is used (from an earlier online use)."""
    if not folder:
        cached = hf_cache_path(model_id)
        if cached is None:
            raise FileNotFoundError(f"{model_id} is not in the Hugging Face cache - give a folder or download it")
        folder = str(cached)
    src = Path(folder).expanduser()
    if not (src / "config.json").exists():
        raise FileNotFoundError(f"{src} has no config.json - point to the folder that holds the model files")
    if linked_dir(model_id):
        raise RuntimeError(f"{model_id} is used in place from {linked_dir(model_id)}; unlink it first to import a copy")
    dest = store_path(model_id)
    if dest.exists():
        shutil.rmtree(dest)
    log(f"Copying {src} -> {dest} ...")
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git", ".cache", "*.msgpack", "*.h5", "*.ot"))
    if not is_local(model_id):
        raise RuntimeError(f"{src}: {weights_problem(model_id) or 'no weights (model.safetensors)'}")
    log(f"[ok] {model_id} imported ({folder_size_mb(dest)} MB)")
    return dest


def remove_local(model_id: str) -> bool:
    """Delete the app's own copy. A folder registered in place is only forgotten, never deleted."""
    if linked_dir(model_id):
        unlink_local(model_id)
        return True
    p = store_path(model_id)
    if p.exists():
        shutil.rmtree(p)
        return True
    return False


def add_custom(model_id: str, entry: dict):
    """Add a model to configs/models.json (for example another CLIP checkpoint on Hugging Face)."""
    raw = _raw()
    raw["models"][model_id] = entry
    with open(CATALOG_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2)


def remove_custom(model_id: str):
    raw = _raw()
    raw["models"].pop(model_id, None)
    with open(CATALOG_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2)


# ---------------------------------------------------------------- models that are already on this computer
def _family_label(fam):
    f = families().get(fam)
    return f"{f['label']} ({', '.join(f['data_types'])})" if f else fam


def _slug(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-.") or "local-model"


def inspect_folder(folder: str) -> dict:
    """What is in a model folder: ok, the family guessed from config.json, and why it cannot be used."""
    p = Path(folder).expanduser()
    out = {"folder": str(p), "ok": False, "family": None, "problem": "", "name": p.name, "size_mb": 0.0}
    if not p.is_dir():
        out["problem"] = "this folder does not exist (on the computer that runs the app)"
        return out
    cfg = p / "config.json"
    if not cfg.exists():
        out["problem"] = "no config.json in this folder"
        return out
    try:
        c = json.loads(cfg.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        out["problem"] = "config.json cannot be read"
        return out
    mt = str(c.get("model_type", "")).lower()
    out["family"] = family_for_type(mt)
    out["model_type"] = mt
    w, why = usable_weights(p)
    out["size_mb"] = folder_size_mb(p)
    out["problem"] = why if w is None else ("" if out["family"] else
                                            f"model type '{mt or '?'}' is not in any model family: add a family for it on the Pretrained models page, "
                                             "or choose an image model (CLIP, ResNet, ViT ...), wav2vec 2.0 or GPT-2")
    out["ok"] = w is not None
    return out


def scan_folder(folder: str, depth: int = 3) -> list[dict]:
    """Find model folders (config.json + weights) in a folder and below it, e.g. the whole Downloads\\models folder."""
    root = Path(folder).expanduser()
    found = []
    if not root.is_dir():
        return found
    base = len(root.parts)
    for dirpath, dirs, files in os.walk(root):
        d = Path(dirpath)
        dirs[:] = [x for x in dirs if not x.startswith(".") and len(d.parts) - base < depth]
        if "config.json" in files:
            info = inspect_folder(str(d))
            info["id"] = _slug(d.name)
            info["registered"] = any(str(linked_dir(m) or "") == str(d) for m in catalog())
            found.append(info)
            dirs[:] = []
        if len(found) >= 200:
            break
    return sorted(found, key=lambda x: x["name"].lower())


def register_local(model_id: str, folder: str, family: str | None = None, label: str | None = None,
                   data_types: list[str] | None = None, mode: str = "link", default: bool = False, log=print) -> dict:
    """Add a model that is already on this computer to the list.
    mode 'link': use the folder where it is (nothing is copied, nothing is ever deleted or changed there);
    mode 'copy': copy it into model_store (then the original can be moved or removed)."""
    info = inspect_folder(folder)
    if not info["ok"]:
        raise ValueError(f"{info['folder']}: {info['problem']}")
    family = family or info["family"]
    if family not in families():
        raise ValueError("choose what kind of model it is (a model family): " + ", ".join(families()))
    model_id = _slug(model_id or info["name"])
    cat = catalog()
    if model_id in cat:
        raise KeyError(f"a model with the id '{model_id}' already exists: choose another id")
    types = data_types or families()[family]["data_types"]
    entry = {"label": label or f"{info['name']} (this computer)", "family": family, "repo": "", "data_types": types,
             "default_for": [], "approx_size_mb": int(info["size_mb"]), "custom": True, "local_only": True,
             "lecture": "Added from a folder on this computer"}
    if mode == "copy":
        add_custom(model_id, entry)
        try:
            import_folder(model_id, str(info["folder"]), log)
        except Exception:
            remove_custom(model_id)
            raise
    else:
        entry["local_dir"] = str(Path(info["folder"]).resolve())
        add_custom(model_id, entry)
        log(f"[ok] {model_id} will be used from {entry['local_dir']} ({info['size_mb']} MB), nothing is copied")
    if default:
        raw = _raw()
        for t in types:
            for mid, m in raw["models"].items():
                if t in m.get("default_for", []):
                    m["default_for"] = [x for x in m["default_for"] if x != t]
        raw["models"][model_id]["default_for"] = list(types)
        with open(CATALOG_FILE, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)
    return get(model_id)


def unlink_local(model_id: str):
    """Forget a folder registered in place. A model that came only from that folder leaves the list; the files stay."""
    raw = _raw()
    m = raw["models"].get(model_id)
    if not m:
        return
    m.pop("local_dir", None)
    if m.get("local_only"):
        raw["models"].pop(model_id, None)
    with open(CATALOG_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2)
