"""
Audit log: who did what, when, from where, and whether it worked.

Every sign-in, sign-out, failed login, account change, session revoke and every request that changes
something (POST, PUT, PATCH, DELETE) is written to the database collection "audit". Admins read it under
Users and system -> Audit log (or GET /api/v1/audit). Entries are never edited; old ones are removed after
audit_retention_days (configs/server.json -> security).

Passwords, tokens and file contents are never written to the log.
"""
from __future__ import annotations

import time
import uuid

from .config import get_server_settings
from .db import get_db

_last_purge = 0.0


def log(action: str, user: str | None = None, target: str = "", outcome: str = "ok", detail: str = "",
        ip: str = "", role: str = "") -> None:
    """Never raises: a failing audit write must not break the request that caused it."""
    global _last_purge
    try:
        now = time.time()
        get_db().insert("audit", {"id": f"{int(now * 1000):013d}-{uuid.uuid4().hex[:8]}", "ts": now,
                                  "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                                  "user": user or "-", "role": role, "action": action, "target": str(target)[:200],
                                  "outcome": outcome, "detail": str(detail)[:500], "ip": ip,
                                  "node": get_server_settings().node})
        if now - _last_purge > 3600:               # once an hour: drop entries older than the retention time
            _last_purge = now
            cutoff = now - get_server_settings().audit_days * 86400
            for e in get_db().find("audit", {"ts": {"$lt": cutoff}}, limit=500):
                get_db().delete("audit", e["id"])
    except Exception:  # noqa: BLE001
        pass


def search(user: str | None = None, action: str | None = None, outcome: str | None = None, text: str | None = None,
           limit: int = 100, offset: int = 0) -> dict:
    flt = {k: v for k, v in (("user", user), ("outcome", outcome)) if v}
    if not action and not text:                    # the common case: let the database count and page (a log can be huge)
        db = get_db()
        return {"total": db.count("audit", flt), "entries": db.find("audit", flt, sort="ts", desc=True, limit=offset + limit)[offset:]}
    rows = get_db().find("audit", flt, sort="ts", desc=True, limit=0)
    if action:
        rows = [r for r in rows if r["action"].startswith(action)]
    if text:
        t = text.lower()
        rows = [r for r in rows if t in (r["target"] + r["detail"] + r["action"] + r["user"]).lower()]
    return {"total": len(rows), "entries": rows[offset:offset + limit]}
