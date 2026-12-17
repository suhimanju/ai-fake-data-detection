"""
Look at the folders of the computer that runs the app, for the folder picker in the browser.

Works the same on Windows (drives, C:\\ paths, OneDrive folders), macOS (/Volumes) and Linux (/, /mnt, /media, WSL drives).
Only names are listed (folders, and optionally files): file contents are never read. Nothing is changed.
The operating system is a parameter, so each platform's behaviour can be tested on any computer.
"""
from __future__ import annotations

import os
import string
from pathlib import Path, PurePosixPath, PureWindowsPath

MAX_ENTRIES = 1000
ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".gz", ".bz2", ".xz")


def is_windows(os_name: str | None = None) -> bool:
    return (os_name or os.name) == "nt"


def clean(path: str, os_name: str | None = None) -> str:
    """What people paste: quotes ("Copy as path"), spaces around, a bare drive ("D:"), ~ for the home folder."""
    p = (path or "").strip().strip('"').strip("'").strip()
    if not p:
        return ""
    if is_windows(os_name) and len(p) == 2 and p[1] == ":" and p[0].isalpha():
        p += "\\"
    return os.path.expanduser(p) if p.startswith("~") else p


def drives_windows() -> list[str]:
    """Drive letters that exist ("C:\\", "D:\\" ...). Uses the Windows call when there is one, else tries each letter."""
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()        # type: ignore[attr-defined]
        return [f"{L}:\\" for i, L in enumerate(string.ascii_uppercase) if mask & (1 << i)]
    except Exception:  # noqa: BLE001
        return [f"{L}:\\" for L in string.ascii_uppercase if os.path.exists(f"{L}:\\")]


def roots(os_name: str | None = None, home: str | None = None, drives: list[str] | None = None,
          exists=os.path.isdir, listdir=os.listdir) -> list[dict]:
    """Where to start: shortcuts to the usual places, then the drives / mount points."""
    nt = is_windows(os_name)
    home = home or str(Path.home())
    sep = "\\" if nt else "/"
    join = (lambda *a: str(PureWindowsPath(*a))) if nt else (lambda *a: str(PurePosixPath(*a)))
    out = [{"name": "Home", "path": home, "kind": "shortcut"}]
    seen = {home}
    for name in ("Desktop", "Documents", "Downloads", "OneDrive", "models", "Models"):
        for base in (home, join(home, "OneDrive")):
            p = join(base, name)
            if p not in seen and exists(p):
                seen.add(p)
                out.append({"name": name if base == home else f"OneDrive {sep} {name}", "path": p, "kind": "shortcut"})
    if nt:
        for d in (drives if drives is not None else drives_windows()):
            out.append({"name": d, "path": d, "kind": "drive"})
    else:
        out.append({"name": "/", "path": "/", "kind": "drive"})
        for base in ("/Volumes", "/mnt", "/media", "/run/media"):          # macOS volumes, WSL drives, USB sticks, Docker mounts
            if exists(base):
                try:
                    for n in sorted(listdir(base))[:30]:
                        p = f"{base}/{n}"
                        if exists(p) and not n.startswith("."):
                            out.append({"name": p, "path": p, "kind": "drive"})
                except OSError:
                    pass
    return out


def crumbs(path: str, os_name: str | None = None) -> list[dict]:
    """Clickable parts of a path: [{name, path}] from the drive / root down to the folder."""
    nt = is_windows(os_name)
    P = PureWindowsPath(path) if nt else PurePosixPath(path)
    out, acc = [], None
    for part in P.parts:
        acc = part if acc is None else str(P.__class__(acc, part))
        out.append({"name": part, "path": acc})
    return out


def _hidden(entry: os.DirEntry, nt: bool) -> bool:
    n = entry.name
    if n.startswith(".") or n.startswith("$") or n in ("System Volume Information", "Recovery", "Windows.old"):
        return True
    if nt:
        try:
            return bool(entry.stat(follow_symlinks=False).st_file_attributes & 0x6)    # hidden or system   # type: ignore[attr-defined]
        except (OSError, AttributeError):
            return False
    return False


def browse(path: str = "", files: bool = False, marker: str | None = None, os_name: str | None = None,
           show_hidden: bool = False) -> dict:
    """List one folder. path '' = the starting points. files=True also lists files (for picking a ZIP or a file).
    marker='config.json' flags folders / the current folder that contain that file (a model folder, for example)."""
    nt = is_windows(os_name)
    path = clean(path, os_name)
    if not path:
        return {"path": "", "parent": None, "crumbs": [], "entries": roots(os_name), "marker_here": False,
                "truncated": False, "sep": "\\" if nt else "/", "os": "windows" if nt else "posix"}
    p = Path(path)
    if not p.is_dir():
        if p.exists():
            raise NotADirectoryError(f"{path} is a file, not a folder")
        raise FileNotFoundError(f"{path} does not exist on the computer that runs the app")
    entries, truncated = [], False
    try:
        with os.scandir(p) as it:
            items = sorted(it, key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
            for e in items:
                try:
                    if not show_hidden and _hidden(e, nt):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        d = {"name": e.name, "path": e.path, "kind": "folder"}
                        if marker:
                            d["marker"] = os.path.exists(os.path.join(e.path, marker))
                        entries.append(d)
                    elif files and e.is_file(follow_symlinks=False):
                        low = e.name.lower()
                        entries.append({"name": e.name, "path": e.path, "kind": "file", "size": e.stat().st_size,
                                        "archive": low.endswith(ARCHIVE_SUFFIXES)})
                except OSError:
                    continue
                if len(entries) >= MAX_ENTRIES:
                    truncated = True
                    break
    except PermissionError:
        raise PermissionError(f"no permission to open {path}")
    parent = str(p.parent) if p.parent != p else ""            # "" = back to the drives list
    return {"path": str(p), "parent": parent, "crumbs": crumbs(str(p), os_name), "entries": entries,
            "marker_here": bool(marker and (p / marker).exists()), "truncated": truncated,
            "sep": "\\" if nt else "/", "os": "windows" if nt else "posix"}
