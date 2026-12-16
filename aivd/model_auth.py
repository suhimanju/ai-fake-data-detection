"""
Access (sign-in) for downloading pretrained models from Hugging Face.

Where a token can come from, first one found wins:
  1. an environment variable   - the name is "token_env" in configs/model_access.json (default HF_TOKEN),
                                 and HUGGING_FACE_HUB_TOKEN / AIVD_HF_TOKEN are also understood
  2. the app (Settings -> Model access) - kept in secrets/model_tokens.json, never in configs/
  3. a "token" written in configs/model_access.json

Which entry is used: the one for the model (by_model), else the one for its data type (by_data_type: video,
image, audio, text), else "default". Tokens are never returned by the API, never printed and never
written to a log: only a masked form such as hf_…a1b2 is shown.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from .config import CONFIG_DIR, PROJECT_DIR

CONFIG_FILE = CONFIG_DIR / "model_access.json"
DATA_TYPES = ("video", "image", "audio", "text")
SCOPES = ("default",) + DATA_TYPES
WELL_KNOWN_ENV = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "AIVD_HF_TOKEN")


def secrets_dir() -> Path:
    return Path(os.environ.get("AIVD_SECRETS_DIR") or PROJECT_DIR / "secrets")


def _tokens_file() -> Path:
    return secrets_dir() / "model_tokens.json"


def _raw_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_config(raw: dict):
    CONFIG_FILE.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")


def _ui_tokens() -> dict:
    try:
        return json.loads(_tokens_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_tokens(tokens: dict):
    f = _tokens_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
    try:
        os.chmod(f, stat.S_IRUSR | stat.S_IWUSR)          # owner only (no effect on Windows)
    except OSError:
        pass


def mask(token: str | None) -> str:
    if not token:
        return ""
    return (token[:3] + "…" + token[-4:]) if len(token) > 10 else "…"


def _entry(raw: dict, scope: str) -> dict:
    if scope == "default":
        return raw.get("default") or {}
    if scope.startswith("model:"):
        return (raw.get("by_model") or {}).get(scope[6:]) or {}
    return (raw.get("by_data_type") or {}).get(scope) or {}


def _token_for(raw: dict, ui: dict, scope: str):
    """(token, where it came from) for one scope, or (None, None)."""
    e = _entry(raw, scope)
    names = [e.get("token_env", "")] + (list(WELL_KNOWN_ENV) if scope == "default" else [])
    for n in names:
        if n and os.environ.get(n, "").strip():
            return os.environ[n].strip(), f"environment variable {n}"
    if ui.get(scope):
        return ui[scope], "saved in the app (Settings → Model access)"
    if str(e.get("token", "")).strip():
        return str(e["token"]).strip(), "configs/model_access.json"
    return None, None


def resolve(model_id: str | None = None, data_type: str | None = None) -> dict:
    """The token to use for this model: {'token', 'source', 'scope'} (token None = anonymous)."""
    raw, ui = _raw_config(), _ui_tokens()
    order = ([f"model:{model_id}"] if model_id else []) + ([data_type] if data_type else []) + ["default"]
    for scope in order:
        tok, src = _token_for(raw, ui, scope)
        if tok:
            return {"token": tok, "source": src, "scope": scope}
    return {"token": None, "source": None, "scope": None}


def settings() -> dict:
    raw = _raw_config()
    return {"endpoint": (raw.get("endpoint") or "").strip().rstrip("/"), "proxy": (raw.get("proxy") or "").strip(),
            "timeout_seconds": int(raw.get("timeout_seconds") or 30)}


def apply_env(model_id: str | None = None, data_type: str | None = None) -> dict:
    """Put the sign-in, endpoint, proxy and time-outs into this process' environment so that
    huggingface_hub / transformers use them. Returns what was applied (no secrets)."""
    st = settings()
    r = resolve(model_id, data_type)
    if r["token"]:
        os.environ["HF_TOKEN"] = r["token"]
        os.environ["HUGGING_FACE_HUB_TOKEN"] = r["token"]
    if st["endpoint"]:
        os.environ["HF_ENDPOINT"] = st["endpoint"]
    if st["proxy"]:
        os.environ.setdefault("HTTPS_PROXY", st["proxy"])
        os.environ.setdefault("HTTP_PROXY", st["proxy"])
    os.environ["HF_HUB_ETAG_TIMEOUT"] = str(st["timeout_seconds"])
    os.environ["HF_HUB_DOWNLOAD_TIMEOUT"] = str(st["timeout_seconds"])
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:                                    # huggingface_hub reads these once, when it is first imported
        import sys
        c = sys.modules.get("huggingface_hub.constants")
        if c is not None and st["endpoint"]:
            c.ENDPOINT = st["endpoint"]
    except Exception:  # noqa: BLE001
        pass
    return {"signed_in": bool(r["token"]), "source": r["source"], "scope": r["scope"], "endpoint": st["endpoint"] or None}


def status() -> dict:
    """What the Settings page shows. Never contains a token."""
    raw, ui = _raw_config(), _ui_tokens()
    scopes = []
    for sc in SCOPES:
        tok, src = _token_for(raw, ui, sc)
        e = _entry(raw, sc)
        scopes.append({"scope": sc, "label": "All models (default)" if sc == "default" else f"{sc.capitalize()} models",
                       "token_set": bool(tok), "masked": mask(tok), "source": src,
                       "token_env": e.get("token_env", ""), "in_app": bool(ui.get(sc)),
                       "in_file": bool(str(e.get("token", "")).strip())})
    models = []
    for mid, e in (raw.get("by_model") or {}).items():
        if mid.startswith("_") or mid == "example-model-id":
            continue
        tok, src = _token_for(raw, ui, f"model:{mid}")
        models.append({"model_id": mid, "token_set": bool(tok), "masked": mask(tok), "source": src})
    return {**settings(), "scopes": scopes, "models": models, "config_file": str(CONFIG_FILE),
            "tokens_file": str(_tokens_file()), "anonymous_ok": False}


def update(endpoint=None, proxy=None, timeout_seconds=None, tokens: dict | None = None, token_env: dict | None = None):
    """Change the settings. tokens: {scope: 'hf_xxx' to save, '' to remove}. token_env: {scope: ENV_NAME}."""
    raw = _raw_config()
    if endpoint is not None:
        raw["endpoint"] = endpoint.strip().rstrip("/")
    if proxy is not None:
        raw["proxy"] = proxy.strip()
    if timeout_seconds is not None:
        raw["timeout_seconds"] = max(5, min(600, int(timeout_seconds)))
    for scope, name in (token_env or {}).items():
        if scope not in SCOPES:
            raise ValueError(f"unknown scope '{scope}'")
        name = (name or "").strip()
        if name and not name.replace("_", "").isalnum():
            raise ValueError(f"'{name}' is not a valid environment variable name")
        if scope == "default":
            raw.setdefault("default", {})["token_env"] = name
        else:
            raw.setdefault("by_data_type", {}).setdefault(scope, {})["token_env"] = name
    _write_config(raw)
    if tokens:
        ui = _ui_tokens()
        for scope, tok in tokens.items():
            if scope not in SCOPES and not scope.startswith("model:"):
                raise ValueError(f"unknown scope '{scope}'")
            tok = (tok or "").strip()
            if tok:
                if len(tok) < 8 or " " in tok:
                    raise ValueError("that does not look like a token (Hugging Face tokens start with hf_)")
                ui[scope] = tok
            else:
                ui.pop(scope, None)
        _write_tokens(ui)


HELP = ("Fix: create a free 'Read' token at https://huggingface.co/settings/tokens, then give it to the app in "
        "Settings → Model access (or set the HF_TOKEN environment variable, or put it in "
        "configs/model_access.json). See docs/AUTHENTICATION.md. If you cannot reach the internet, download the "
        "model on another computer and use 'Import a folder' on the Pretrained models page.")


def explain_error(exc: Exception, model_id: str | None = None) -> str:
    """A plain-language explanation of a failed model download."""
    name = type(exc).__name__
    text = str(exc)
    low = text.lower()
    who = f" for '{model_id}'" if model_id else ""
    if "no file named" in low or "safetensors" in low or "pytorch_model" in low or "torch.load" in low or "torch>=2.6" in low:
        return (f"The local copy of the model{who} cannot be loaded: its weights file is missing, incomplete, or needs a "
                "newer PyTorch. This is NOT a token problem. Fix, in this order: (1) on the Train page press 'Repair now' "
                "under the model; (2) run: pip install -U torch (version 2.6 or newer); (3) use 'Import a folder' on the "
                "Pretrained models page with a complete copy that contains model.safetensors.")
    if "401" in low or "unauthor" in low or "unauthenticated" in low or "invalid token" in low or name == "LocalTokenNotFoundError":
        return f"Hugging Face did not accept the request{who}: no token, or the token is wrong or expired. {HELP}"
    if "403" in low or "gated" in low or "forbidden" in low or "access to model" in low:
        return (f"Hugging Face refused access{who} (403). The model may be gated: sign in to huggingface.co, open the "
                f"model page and accept its licence, then use a token from that same account. {HELP}")
    if "429" in low or "rate limit" in low or "too many requests" in low:
        return (f"Hugging Face is limiting anonymous downloads{who} (429). Signing in with a free token raises the "
                f"limit. {HELP}")
    if "404" in low or "repository not found" in low or name == "RepositoryNotFoundError":
        return (f"The model repository{who} was not found (404). Check the 'repo' in configs/models.json; for a "
                f"private model, a token with access is also needed. {HELP}")
    if any(k in low for k in ("connection", "timed out", "timeout", "name resolution", "ssl", "proxy", "unreachable",
                              "max retries")) or "connect" in name.lower():
        return (f"Could not reach Hugging Face{who}: {text[:200]}. Check the internet connection, the proxy "
                "(configs/model_access.json → proxy) or a company firewall. Without internet, copy the model folder "
                "from another computer and use 'Import a folder' on the Pretrained models page.")
    return f"The model download failed{who}: {name}: {text[:300]}. {HELP}"


def test(model_id: str | None = None, data_type: str | None = None) -> dict:
    """Try the sign-in: who am I, and (if a model is given) can I see its repository."""
    from . import model_registry
    applied = apply_env(model_id, data_type)
    out = {"signed_in": applied["signed_in"], "source": applied["source"], "scope": applied["scope"], "ok": False,
           "user": None, "model_access": None, "message": ""}
    if os.environ.get("AIVD_OFFLINE_TEST") == "1":
        out.update(ok=True, user="offline-test" if applied["signed_in"] else None,
                   message="Offline test mode: no internet call was made.")
        return out
    try:
        from huggingface_hub import HfApi
        api = HfApi(endpoint=settings()["endpoint"] or None, token=resolve(model_id, data_type)["token"])
        if applied["signed_in"]:
            who = api.whoami()
            out["user"] = who.get("name") or who.get("fullname")
        if model_id:
            repo = model_registry.get(model_id)["repo"]
            api.model_info(repo)
            out["model_access"] = True
        out["ok"] = True
        out["message"] = ("Signed in as " + str(out["user"]) + "." if out["user"] else
                          "No token set: public models can still work, but Hugging Face may limit or refuse anonymous "
                          "downloads.") + (" The model can be reached." if model_id else "")
    except Exception as e:  # noqa: BLE001
        out["message"] = explain_error(e, model_id)
    return out
