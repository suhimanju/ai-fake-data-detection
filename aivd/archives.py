"""
One way to read every kind of compressed file the app meets, so the rest of the code never asks "is it a ZIP?".

Supported (found by the NAME and, for a file given directly, by its first bytes, so a wrong or missing extension is fine):
    .zip   .tar   .tar.gz / .tgz   .tar.bz2 / .tbz2   .tar.xz / .txz        (folders of files)
    .gz  .bz2  .xz                                                         (one compressed file, e.g. clip.mp4.gz)
Recognised but NOT supported (the app says so clearly, nothing is lost): .7z, .rar - convert them to .zip or .tar.gz.

An archive is opened with open_archive(path). It gives:
    .entries()                          -> [Entry(filename, file_size)]   (files only; a ZIP reads its index in an instant,
                                           a tar.gz has to be read through once to list it)
    .extract(entries, dest, progress)   -> writes only those entries into dest
Safety (all formats): an entry that would land outside `dest`, an absolute path, '..', a link, a device or a special file is
skipped and counted, never written. The free disk space is checked before a big extraction.
"""
from __future__ import annotations

import bz2
import gzip
import lzma
import os
import shutil
import tarfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

TAR_SUFFIXES = (".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz", ".tar.xz", ".txz", ".tar")
ARCHIVE_SUFFIXES = (".zip",) + TAR_SUFFIXES + (".gz", ".bz2", ".xz")
UNSUPPORTED_SUFFIXES = (".7z", ".rar")
_SINGLE = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}


class ArchiveError(Exception):
    """The file is not a readable archive (damaged, not finished downloading, or a format that is not supported)."""


@dataclass
class Entry:
    filename: str
    file_size: int = 0
    _ref: object = None            # format specific handle (a ZipInfo / the tar member name)


def name_suffix(name: str) -> str | None:
    n = name.lower()
    for s in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):      # longest first: .tar.gz before .gz
        if n.endswith(s):
            return s
    return None


def is_archive_name(name: str) -> bool:
    """By name only (cheap: used while walking folders). A .gz/.bz2/.xz counts only when it holds a supported file
    (clip.mp4.gz) or a tar - checked again when it is opened."""
    return name_suffix(name) is not None and not name.startswith(("._", "."))


def is_unsupported_name(name: str) -> bool:
    return name.lower().endswith(UNSUPPORTED_SUFFIXES)


def sniff(path: Path) -> str | None:
    """'zip', 'tar', 'gz', 'bz2', 'xz', '7z', 'rar' from the first bytes, or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError:
        return None
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if head[:2] == b"\x1f\x8b":
        return "gz"
    if head[:3] == b"BZh":
        return "bz2"
    if head[:6] == b"\xfd7zXZ\x00":
        return "xz"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if head[:6] in (b"Rar!\x1a\x07",):
        return "rar"
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar"
    return None


def archive_stem(name: str) -> str:
    """'train_part_1.tar.gz' -> 'train_part_1' (used as the folder name of the extracted copy)."""
    suf = name_suffix(name)
    stem = name[: -len(suf)] if suf else Path(name).stem
    if name_suffix(stem) == ".tar":                              # e.g. x.tar.gz handled above; defensive for x.tar.tar
        stem = stem[:-4]
    return stem or "archive"


def _safe_name(name: str) -> str | None:
    n = name.replace("\\", "/")
    if not n or n.startswith("/") or (len(n) > 1 and n[1] == ":") or "\x00" in n:
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or "__MACOSX" in parts:
        return None
    return "/".join(parts)


def _target(dest: Path, name: str) -> Path | None:
    n = _safe_name(name)
    if n is None:
        return None
    t = (dest / n).resolve()
    root = dest.resolve()
    return t if (t == root or root in t.parents) else None


def check_disk(entries, dest: Path):
    need = sum(e.file_size for e in entries)
    base = dest
    while not base.exists() and base.parent != base:
        base = base.parent
    free = shutil.disk_usage(base).free
    if need > free * 0.95:
        raise ArchiveError(f"not enough free disk space to extract: {need / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free "
                           f"(on the drive of {base}). Free some space or import only part of the data.")


class _Base:
    kind = "?"

    def __init__(self, path: Path):
        self.path = Path(path)
        self.skipped = 0

    def entries(self) -> list[Entry]:
        raise NotImplementedError

    def read_member(self, entry: Entry, limit: int = 20_000_000) -> bytes:
        raise NotImplementedError

    def extract(self, entries, dest: Path, progress=None, workers: int = 8) -> int:
        raise NotImplementedError


class _Zip(_Base):
    kind = "zip"

    def entries(self):
        try:
            with zipfile.ZipFile(self.path) as z:
                return [Entry(i.filename, i.file_size, i) for i in z.infolist() if not i.is_dir()]
        except zipfile.BadZipFile as e:
            raise ArchiveError(f"{self.path.name} is not a valid ZIP (incomplete download?)") from e

    def read_member(self, entry, limit=20_000_000):
        with zipfile.ZipFile(self.path) as z:
            with z.open(entry.filename) as f:
                return f.read(limit)

    def extract(self, entries, dest, progress=None, workers=8):
        names = []
        for e in entries:
            if _target(dest, e.filename) is None:
                self.skipped += 1
            else:
                names.append(e.filename)
        if not names:
            return 0
        for d in {_target(dest, n).parent for n in names}:
            d.mkdir(parents=True, exist_ok=True)
        n_workers = max(1, min(workers, len(names) // 20 or 1))
        chunks = [names[k::n_workers] for k in range(n_workers)]
        counter, lock = [0], threading.Lock()

        def work(chunk):
            with zipfile.ZipFile(self.path) as z:                # one handle per thread
                for name in chunk:
                    with z.open(name) as src, open(_target(dest, name), "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
                    with lock:
                        counter[0] += 1
        _run_threads(work, chunks, counter, len(names), progress)
        return len(names)


class _Tar(_Base):
    kind = "tar"

    def _open(self):
        try:
            return tarfile.open(self.path, "r:*")
        except (tarfile.TarError, EOFError, OSError) as e:
            raise ArchiveError(f"{self.path.name} is not a readable tar archive ({type(e).__name__}); "
                               "it may be damaged or still downloading") from e

    def entries(self):
        out = []
        try:
            with self._open() as t:
                for m in t:                                       # one pass over the stream
                    if m.isfile():
                        out.append(Entry(m.name, m.size, m.name))
                    elif not m.isdir():
                        self.skipped += 1                         # links, devices, fifos: never extracted
        except (tarfile.TarError, EOFError, OSError) as e:
            raise ArchiveError(f"{self.path.name} could not be read to the end ({type(e).__name__}); damaged or incomplete") from e
        return out

    def read_member(self, entry, limit=20_000_000):
        with self._open() as t:
            f = t.extractfile(entry.filename)
            return f.read(limit) if f else b""

    def extract(self, entries, dest, progress=None, workers=8):
        want = {}
        for e in entries:
            if _target(dest, e.filename) is None:
                self.skipped += 1
            else:
                want[e.filename] = True
        if not want:
            return 0
        counter = [0]
        with self._open() as t:                                   # a compressed tar can only be read in order: one pass
            for m in t:
                if not m.isfile() or m.name not in want:
                    continue
                tgt = _target(dest, m.name)
                tgt.parent.mkdir(parents=True, exist_ok=True)
                src = t.extractfile(m)
                if src is None:
                    continue
                with src, open(tgt, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                counter[0] += 1
                if progress:
                    progress(counter[0], len(want))
                if counter[0] >= len(want):
                    break
        if progress:
            progress(counter[0], len(want))
        return counter[0]


class _Single(_Base):
    """clip.mp4.gz -> clip.mp4"""
    kind = "gz"

    def _inner(self):
        suf = name_suffix(self.path.name)
        return self.path.name[: -len(suf)]

    def entries(self):
        opener = _SINGLE[name_suffix(self.path.name)]
        size = 0
        try:
            with opener(self.path, "rb") as f:
                while chunk := f.read(1 << 22):
                    size += len(chunk)
        except (OSError, EOFError, lzma.LZMAError) as e:
            raise ArchiveError(f"{self.path.name} could not be decompressed ({type(e).__name__}); damaged or incomplete") from e
        return [Entry(self._inner(), size)]

    def read_member(self, entry, limit=20_000_000):
        with _SINGLE[name_suffix(self.path.name)](self.path, "rb") as f:
            return f.read(limit)

    def extract(self, entries, dest, progress=None, workers=8):
        if not entries:
            return 0
        tgt = _target(dest, self._inner())
        if tgt is None:
            self.skipped += 1
            return 0
        tgt.parent.mkdir(parents=True, exist_ok=True)
        with _SINGLE[name_suffix(self.path.name)](self.path, "rb") as src, open(tgt, "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        if progress:
            progress(1, 1)
        return 1


def _run_threads(work, chunks, counter, total, progress):
    import time
    with ThreadPoolExecutor(max_workers=len(chunks)) as ex:
        futs = [ex.submit(work, c) for c in chunks]
        while not all(f.done() for f in futs):
            if progress:
                progress(counter[0], total)
            time.sleep(0.5)
        for f in futs:
            f.result()
    if progress:
        progress(total, total)


def open_archive(path) -> _Base:
    """Pick the reader from the name, then check the first bytes. Raises ArchiveError with a plain-language message."""
    p = Path(path)
    if is_unsupported_name(p.name) or sniff(p) in ("7z", "rar"):
        raise ArchiveError(f"{p.name}: .7z and .rar are not supported. Convert it to .zip or .tar.gz and add it again")
    suf = name_suffix(p.name)
    magic = sniff(p)
    if magic is None and suf is None:
        raise ArchiveError(f"{p.name} is not a compressed file the app knows (zip, tar, tar.gz, tar.bz2, tar.xz, gz, bz2, xz)")
    if magic == "zip" or (magic is None and suf == ".zip"):
        return _Zip(p)
    if magic == "tar" or suf in TAR_SUFFIXES:
        return _Tar(p)
    if magic in ("gz", "bz2", "xz"):
        # a .gz of a tar that was not named .tar.gz (name has no .tar): look inside
        try:
            with tarfile.open(p, "r:*") as t:
                next(iter(t), None)
            return _Tar(p)
        except (tarfile.TarError, EOFError, OSError):
            pass
        if suf in _SINGLE:
            return _Single(p)
        # a gzip stream without a .gz name: treat it as one file named after the archive
        raise ArchiveError(f"{p.name} is compressed ({magic}) but its name does not say what is inside; rename it, for example "
                           f"{p.name}.{magic}")
    raise ArchiveError(f"{p.name} is not a readable archive")


def find_archives(root: Path) -> list[Path]:
    """Every archive under a folder, at any depth (by name; the cheap way to scan 100,000 files)."""
    out = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d.lower() not in ("__macosx", ".git")]
        for f in fn:
            if is_archive_name(f):
                out.append(Path(dp) / f)
    return sorted(out)
