"""Small helpers shared by the routers."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from .config import get_server_settings

SAFE = re.compile(r"[^A-Za-z0-9._ \-()]+")


def safe_name(name: str) -> str:
    """Keep only the file name (no folders) and harmless characters."""
    base = Path(name.replace("\\", "/")).name.strip()
    base = SAFE.sub("_", base).strip(". ")
    if not base:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid file name")
    return base[:180]


def inside(base: Path, target: Path) -> Path:
    """Refuse paths that escape `base` (path traversal).
    The name is checked first without touching the disk ('..', other drives). Resolving links is a second check, but on
    Windows a very long path or a redirected folder (OneDrive, a junction) can resolve differently from its parent, which
    refused good files ("path outside the allowed folder"); a new, plain file below `base` is therefore accepted."""
    import os
    ab, at = os.path.abspath(base), os.path.abspath(target)
    try:
        rel = os.path.relpath(at, ab)
    except ValueError:                                   # another drive
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "path outside the allowed folder") from None
    if rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "path outside the allowed folder")
    rb, rt = Path(base).resolve(), Path(target).resolve()
    if rb == rt or rb in rt.parents:
        return rt
    cur, linked = at, False
    while len(cur) > len(ab) and not linked:              # no folder between `base` and the file may be a link
        linked = os.path.islink(cur)
        cur = os.path.dirname(cur)
    if not linked:                                        # plain folders and a new file: the name check above is enough
        return Path(at)
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "path outside the allowed folder")


def save_upload(up: UploadFile, dest_dir: Path) -> Path:
    """Stream an uploaded file to dest_dir, enforcing max_upload_mb."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = safe_name(up.filename or "upload")
    dest = inside(dest_dir, dest_dir / name)
    limit = get_server_settings().max_upload_mb * 1e6
    tmp = dest.with_name(dest.name + ".part")
    size = 0
    with open(tmp, "wb") as fh:
        while chunk := up.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                fh.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413,
                                    f"{name} is larger than max_upload_mb ({limit / 1e6:.0f} MB)")
            fh.write(chunk)
    shutil.move(str(tmp), dest)
    return dest


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def not_found(what: str):
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


_WIN = re.compile(r"(?<![\w])[A-Za-z]:[\\/](?:[^\s\"'|,;<>*?]*[\\/])*([^\s\"'|,;<>*?\\/]*)")
_NIX = re.compile(r"(?<![\w.:/~-])/(?:[\w.@+ -]+/)+([\w.@+-]+)|(?<![\w.:/~-])~/(?:[\w.@+ -]+/)*([\w.@+-]+)")


_REL = re.compile(r"(?<![\w./:~-])(?:data|models|model_store|outputs|server_data\w*|workspace|imports|secrets|configs|uploads|jobs)[\\/](?:[\w.@+-]+[\\/])*([\w.@+-]+)")


def redact_paths(text):
    """Hide where things are on the server. Folders are replaced by a marker and only the file name is kept
    ("C:\\Users\\me\\data\\clip.mp4" -> "<folder>/clip.mp4"). Web addresses are left alone."""
    if not isinstance(text, str) or not text:
        return text
    from .config import get_server_settings
    try:
        root = str(Path(__file__).resolve().parent.parent)
        for r in sorted({root, root.replace("\\", "/"), str(get_server_settings().data_dir)}, key=len, reverse=True):
            if r and len(r) > 3:
                text = text.replace(r + "/", "").replace(r + "\\", "").replace(r, "<app>")
    except Exception:  # noqa: BLE001 - redaction must never break a response
        pass
    text = _WIN.sub(lambda m: f"<folder>/{m.group(1)}" if m.group(1) else "<folder>", text)
    text = _NIX.sub(lambda m: f"<folder>/{m.group(1) or m.group(2)}", text)
    return _REL.sub(lambda m: f"<folder>/{m.group(1)}", text)


def redact_deep(obj):
    if isinstance(obj, str):
        return redact_paths(obj)
    if isinstance(obj, list):
        return [redact_deep(x) for x in obj]
    if isinstance(obj, dict):
        return {k: redact_deep(v) for k, v in obj.items()}
    return obj
