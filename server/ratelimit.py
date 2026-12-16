"""
A small fixed-window rate limiter (per client address and kind of request), kept in memory.

It stops password guessing and runaway scripts on one server. With several servers behind a load balancer each
one counts for itself, so also set a limit in the reverse proxy (see docs/DEPLOYMENT.md).
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_win: dict[tuple, list] = {}          # key -> [window start, count]


def hit(key: tuple, limit_per_minute: int) -> int:
    """Count one request. Returns 0 when allowed, else the seconds to wait."""
    if limit_per_minute <= 0:
        return 0
    now = time.time()
    with _lock:
        w = _win.get(key)
        if w is None or now - w[0] >= 60:
            if len(_win) > 20000:                         # keep memory bounded
                for k in [k for k, v in _win.items() if now - v[0] >= 60]:
                    _win.pop(k, None)
            _win[key] = [now, 1]
            return 0
        w[1] += 1
        if w[1] > limit_per_minute:
            return int(60 - (now - w[0])) + 1
        return 0
