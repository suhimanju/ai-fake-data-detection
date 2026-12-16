"""
Projects: a named place to collect the files you want checked, run predictions on them and keep
the reports together. Each project is a document in the "projects" collection; its files are
kept in workspace/projects/<project id>/files/ (and in object storage when that is configured).
"""
from __future__ import annotations

import re
import shutil
import time
import uuid
from pathlib import Path

from aivd.archives import ArchiveError, archive_stem, find_archives, is_archive_name
from aivd.media_io import modality_of
from aivd.organize import _safe_extract

from .config import get_server_settings
from .db import get_db
from .storage import get_storage, key_of


def new_project_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "project"
    return f"{slug}-{uuid.uuid4().hex[:6]}"


def files_dir(pid: str) -> Path:
    return get_server_settings().workspace / "projects" / pid / "files"


def unpacked_dir(pid: str) -> Path:
    return get_server_settings().workspace / "projects" / pid / "unpacked"


def get(pid: str) -> dict | None:
    return get_db().get("projects", pid)


def create(name: str, description: str, data_type: str, tags: list[str], user: str) -> dict:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    doc = {"id": new_project_id(name), "name": name.strip(), "description": description, "data_type": data_type,
           "tags": [t.strip() for t in tags if t.strip()], "owner": user, "created": now, "updated": now,
           "n_files": 0, "size_mb": 0.0, "n_runs": 0, "last_run": None}
    files_dir(doc["id"]).mkdir(parents=True, exist_ok=True)
    return get_db().insert("projects", doc)


def list_files(pid: str) -> list[dict]:
    out = []
    for o in get_storage().list(f"workspace/projects/{pid}/files"):
        name = o["key"].split("/files/", 1)[-1]
        out.append({"name": name, "size_mb": round(o["size"] / 1e6, 2),
                    "type": "zip" if is_archive_name(name) else modality_of(Path(name)),
                    "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(o["modified"]))})
    return out


def refresh_counts(pid: str):
    files = list_files(pid)
    get_db().update("projects", pid, {"n_files": len(files), "size_mb": round(sum(f["size_mb"] for f in files), 1),
                                      "updated": time.strftime("%Y-%m-%d %H:%M:%S")})


def add_file(pid: str, local_path: Path, subdir: str = "") -> dict:
    """Move an uploaded file into the project (optionally into a sub-folder) and register it in storage."""
    dest = files_dir(pid) / subdir / local_path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if local_path.resolve() != dest.resolve():
        shutil.move(str(local_path), dest)
    get_storage().put_file(dest)
    refresh_counts(pid)
    return {"name": dest.relative_to(files_dir(pid)).as_posix(), "size_mb": round(dest.stat().st_size / 1e6, 2)}


def delete_file(pid: str, name: str):
    get_storage().delete(key_of(files_dir(pid) / name))
    refresh_counts(pid)


def prepare_input(pid: str, log=print) -> Path:
    """Local folder with every supported file of the project; ZIPs are unpacked (safely) first."""
    st = get_storage()
    n = st.sync_down(f"workspace/projects/{pid}/files")
    if n:
        log(f"downloaded {n} project files from object storage")
    src, out = files_dir(pid), unpacked_dir(pid)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for p in sorted(src.rglob("*")) if src.exists() else []:
        if not p.is_file():
            continue
        if is_archive_name(p.name):
            try:
                k = _safe_extract(p, out / archive_stem(p.name))
                log(f"unpacked {p.name}: {k} files")
                for inner in find_archives(out / archive_stem(p.name)):          # archives inside archives
                    k = _safe_extract(inner, inner.parent / archive_stem(inner.name))
                    log(f"unpacked {inner.name}: {k} files")
            except ArchiveError as e:
                log(f"[warning] {e} - skipped")
        elif modality_of(p):
            dest = out / p.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                dest.hardlink_to(p)
            except OSError:
                shutil.copy2(p, dest)
    for junk in list(out.rglob("__MACOSX")):
        shutil.rmtree(junk, ignore_errors=True)
    return out


def delete(pid: str):
    get_storage().delete_prefix(f"workspace/projects/{pid}")
    shutil.rmtree(get_server_settings().workspace / "projects" / pid, ignore_errors=True)
    get_db().delete("projects", pid)
