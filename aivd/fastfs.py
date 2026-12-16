"""Fast folder sizes and a small time-limited cache, shared by the server and the engine.

dir_size_mb walks with os.scandir (about 3x faster than Path.rglob + stat) and never follows links.
SizeCache answers at once from memory and calculates unknown or old sizes in a background thread, so a page
that shows many folder sizes never waits for the disk."""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def dir_size_bytes(p) -> int:
    p = str(p)
    try:
        if os.path.isfile(p):
            return os.path.getsize(p)
    except OSError:
        return 0
    total, stack = 0, [p]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def dir_size_mb(p) -> float:
    return round(dir_size_bytes(p) / 1e6, 1)


class SizeCache:
    """size_mb(path) -> MB, or None while it is being calculated. Old values are returned until the new one is ready."""

    def __init__(self, ttl: float = 120.0, workers: int = 3):
        self.ttl, self._v, self._busy = ttl, {}, set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="sizes")

    def _calc(self, key: str):
        try:
            mb = dir_size_mb(key)
        except Exception:  # noqa: BLE001
            mb = 0.0
        with self._lock:
            self._v[key] = (time.time(), mb)
            self._busy.discard(key)

    def get(self, p) -> float | None:
        key = str(p)
        now = time.time()
        with self._lock:
            hit = self._v.get(key)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
            if key not in self._busy:
                self._busy.add(key)
                self._pool.submit(self._calc, key)
            return hit[1] if hit else None

    def pending(self) -> int:
        with self._lock:
            return len(self._busy)

    def forget(self, p=None):
        with self._lock:
            if p is None:
                self._v.clear()
            else:
                self._v.pop(str(p), None)


class TTL:
    """Tiny cache for a few seconds: ttl.get(key, fn). clear() after something changes."""

    def __init__(self, seconds: float = 10.0):
        self.seconds, self._v, self._lock = seconds, {}, threading.Lock()

    def get(self, key, fn):
        now = time.time()
        with self._lock:
            hit = self._v.get(key)
        if hit and now - hit[0] < self.seconds:
            return hit[1]
        val = fn()
        with self._lock:
            self._v[key] = (now, val)
        return val

    def clear(self):
        with self._lock:
            self._v.clear()


def signature(folder: Path) -> tuple:
    """What changed in a folder's top level: (name, size, mtime) of every entry. Cheap, used to cache checks."""
    try:
        with os.scandir(folder) as it:
            return tuple(sorted((e.name, e.stat().st_size, e.stat().st_mtime_ns) for e in it))
    except OSError:
        return ()
