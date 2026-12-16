"""
Look at data before using it: a ZIP, a folder (organised or not), a single file or a path typed
by the user (Windows or Linux style). Nothing is copied; the result says what the app found and how
it would label it, so problems show up before a long training run.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

from .config import get_settings
from .archives import ArchiveError, is_archive_name, is_unsupported_name, open_archive, sniff
from .media_io import modality_of
from .organize import _label_for, read_label_files

WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")


def normalise_path(text: str) -> Path:
    """Accept what people paste: quotes, ~, %VAR% / $VAR, backslashes or forward slashes."""
    t = (text or "").strip().strip('"').strip("'").strip()
    if not t:
        raise ValueError("give a path")
    t = os.path.expandvars(os.path.expanduser(t))
    if os.name != "nt" and WINDOWS_PATH.match(t):
        raise ValueError(f"'{t}' is a Windows path, but the server runs on Linux/macOS. Give a path on the server "
                         "computer, or upload the files from your browser instead.")
    return Path(t)


def _guess(name: str, s, csv_labels) -> str | None:
    return _label_for(Path(name), Path("/"), s, csv_labels)


def inspect(path_text: str, labelled: bool = True, max_examples: int = 8) -> dict:
    s = get_settings()
    p = normalise_path(path_text)
    if not p.exists():
        raise FileNotFoundError(f"{p} does not exist on the server computer")
    by_type, by_label, zips, unlabelled, examples = Counter(), Counter(), [], [], []
    total_bytes = 0

    def add(name: str, size: int, csv_labels):
        nonlocal total_bytes
        m = modality_of(Path(name))
        if not m:
            return
        by_type[m] += 1
        total_bytes += size
        if labelled:
            lab = _guess(name, s, csv_labels)
            by_label[f"{m}:{lab or 'unknown'}"] += 1
            if lab is None and len(unlabelled) < max_examples:
                unlabelled.append(name)
            if len(examples) < max_examples:
                examples.append({"file": name, "type": m, "label": lab})

    def scan_zip(z: Path):
        arch = open_archive(z)
        if True:
            names = [i for i in arch.entries() if "__MACOSX" not in i.filename]
            csv_labels = {}
            for i in names:
                if i.filename.lower().endswith(".csv") and i.file_size < 20_000_000:
                    import csv
                    import io
                    try:
                        rows = list(csv.DictReader(io.StringIO(arch.read_member(i).decode("utf-8-sig", errors="replace"))))
                        from .organize import LABEL_COLUMNS, NAME_COLUMNS, _norm_label
                        if rows:
                            cols = {c.lower().strip(): c for c in rows[0] if c}
                            nc = next((cols[c] for c in NAME_COLUMNS if c in cols), None)
                            lc = next((cols[c] for c in LABEL_COLUMNS if c in cols), None)
                            for r in rows if nc and lc else []:
                                lab = _norm_label(r.get(lc, ""), s)
                                nm = str(r.get(nc, "")).replace("\\", "/").split("/")[-1].lower()
                                if lab and nm:
                                    csv_labels[nm] = lab
                                    csv_labels.setdefault(Path(nm).stem, lab)
                    except (UnicodeDecodeError, ValueError):
                        pass
            inner = 0
            for i in names:
                if is_archive_name(i.filename):
                    inner += 1
                add(i.filename, i.file_size, csv_labels)
            zips.append({"zip": z.name, "format": arch.kind, "entries": len(names), "nested_zips": inner,
                         "size_mb": round(z.stat().st_size / 1e6, 1)})

    kind = "file"
    if p.is_dir():
        kind = "folder"
        csv_labels = read_label_files(p, s) if labelled else {}
        for f in p.rglob("*"):
            if not f.is_file() or any(part.lower() in ("__macosx", ".git") for part in f.parts):
                continue
            if is_archive_name(f.name) or is_unsupported_name(f.name):
                try:
                    scan_zip(f)
                except ArchiveError as e:
                    zips.append({"zip": f.name, "error": str(e)})
            else:
                add(str(f.relative_to(p)).replace("\\", "/"), f.stat().st_size, csv_labels)
    elif is_archive_name(p.name) or is_unsupported_name(p.name) or sniff(p) in ("zip", "tar", "gz", "bz2", "xz"):
        kind = "zip"
        try:
            scan_zip(p)
        except ArchiveError as e:
            zips.append({"zip": p.name, "error": str(e)})
    else:
        add(p.name, p.stat().st_size, {})

    layout = "unknown"
    if labelled:
        known = sum(v for k, v in by_label.items() if not k.endswith(":unknown"))
        unknown = sum(v for k, v in by_label.items() if k.endswith(":unknown"))
        layout = ("labelled" if known and not unknown else "partly labelled" if known else
                  "unlabelled" if unknown else "empty")
    tips = []
    if labelled and layout in ("partly labelled", "unlabelled"):
        tips.append("Put real files in a folder named e.g. 'real' or 'original_videos' and AI files in 'fake' or "
                    "'fake_reels', or add a labels.csv with columns filename,label (real/fake). File names that "
                    "contain 'real' or 'fake'/'ai' also work.")
    if not by_type:
        tips.append("No supported files were found. Supported: " + ", ".join(sorted(s.ext_to_modality)))
    return {"path": str(p), "kind": kind, "files_by_type": dict(by_type),
            "labels": dict(by_label) if labelled else None, "layout": layout,
            "total_mb": round(total_bytes / 1e6, 1), "zips": zips, "unlabelled_examples": unlabelled,
            "examples": examples, "tips": tips}


def folder_stats(folder, max_files: int, max_gb: float) -> dict:
    """Count the picture/video/audio/text files in a folder and add up their size, stopping as soon as either limit
    is passed (so a huge folder is judged in a moment). Returns {files, gb, large, stopped_early}."""
    import os
    from .media_io import modality_of
    n, total, large = 0, 0, False
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in ("__macosx", ".git")]
        for name in names:
            p = Path(root) / name
            if modality_of(p):
                n += 1
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
                if n > max_files or total / 1e9 > max_gb:
                    return {"files": n, "gb": round(total / 1e9, 2), "large": True, "stopped_early": True}
    return {"files": n, "gb": round(total / 1e9, 2), "large": False, "stopped_early": False}
