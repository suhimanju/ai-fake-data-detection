"""Roles and permissions.

The catalogue of permissions and the built-in roles live in configs/roles.json. Custom roles (and edits to the
analyst and viewer defaults) are kept in the database collection "roles". The admin role is locked: it always has
every permission, so nobody can lock themselves out. Everything else asks this module, never a role name.
"""
from __future__ import annotations

import re
import threading
import time

from aivd.config import CONFIG_DIR, load_json

_lock = threading.Lock()
_cfg_cache: dict = {}
_roles_cache: tuple[float, dict] | None = None
_TTL = 3.0                                    # seconds; another server process sees a change within this time
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def _db():
    from .db import get_db
    return get_db()


def catalogue() -> dict:
    """configs/roles.json (read once)."""
    if not _cfg_cache:
        _cfg_cache.update(load_json(CONFIG_DIR / "roles.json"))
        _cfg_cache["_rules"] = [(set(m.split(",")), re.compile(p), perm) for m, p, perm in _cfg_cache.get("rules", [])]
        _cfg_cache["_keys"] = [p["key"] for p in _cfg_cache["permissions"]]
    return _cfg_cache


def reload_catalogue():
    _cfg_cache.clear()
    forget()


def permission_keys() -> list[str]:
    return list(catalogue()["_keys"])


def grantable_keys() -> list[str]:
    return [p["key"] for p in catalogue()["permissions"] if not p.get("admin_only")]


def forget():
    global _roles_cache
    _roles_cache = None


def _load() -> dict:
    """name -> role document (built-ins merged with the database)."""
    global _roles_cache
    now = time.time()
    if _roles_cache and now - _roles_cache[0] < _TTL:
        return _roles_cache[1]
    out: dict[str, dict] = {}
    for name, b in catalogue()["builtin"].items():
        perms = permission_keys() if b["permissions"] == "*" else list(b["permissions"])
        out[name] = {"name": name, "label": b["label"], "description": b["description"], "permissions": perms,
                     "builtin": True, "locked": bool(b.get("locked")), "customised": False, "default": list(perms)}
    try:
        stored = _db().find("roles", sort="created", desc=False)
    except Exception:  # noqa: BLE001  - a database hiccup must not lock everybody out: fall back to the defaults
        stored = []
    for d in stored:
        n = d["id"]
        if n in out:                                           # an edited built-in (never admin)
            if not out[n]["locked"]:
                out[n].update(permissions=[p for p in d.get("permissions", []) if p in catalogue()["_keys"]],
                              description=d.get("description") or out[n]["description"], customised=True)
        else:
            out[n] = {"name": n, "label": d.get("label") or n, "description": d.get("description", ""),
                      "permissions": [p for p in d.get("permissions", []) if p in catalogue()["_keys"]],
                      "builtin": False, "locked": False, "customised": False, "created": d.get("created", ""),
                      "created_by": d.get("created_by", "")}
    _roles_cache = (now, out)
    return out


def names() -> list[str]:
    return list(_load())


def exists(name: str) -> bool:
    return name in _load()


def get(name: str) -> dict | None:
    return _load().get(name)


def permissions_of(role: str) -> list[str]:
    r = _load().get(role)
    return list(r["permissions"]) if r else []                 # an unknown role has no rights at all


def has(user: dict, perm: str) -> bool:
    return perm in (user.get("permissions") or permissions_of(user.get("role", "")))


def role_help(role: str) -> str:
    r = _load().get(role)
    return r["description"] if r else ""


def required_permission(method: str, path: str) -> str | None:
    """The permission a changing API call needs (path relative to /api/v1), or None when no rule covers it."""
    for methods, rx, perm in catalogue()["_rules"]:
        if method in methods and rx.search(path):
            return perm
    return None


# ---------------------------------------------------------------- administration
def _clean_perms(perms) -> list[str]:
    ok = set(grantable_keys())
    bad = [p for p in perms if p not in ok]
    if bad:
        raise ValueError("unknown or admin-only permission: " + ", ".join(sorted(bad)))
    seen = []
    for p in perms:
        if p not in seen:
            seen.append(p)
    return seen


def _check_pages(perms: list[str]):
    if not any(p.startswith("page.") for p in perms):
        raise ValueError("choose at least one page, otherwise the role has nothing to open")


def summary(include_counts: bool = True) -> list[dict]:
    counts: dict[str, int] = {}
    if include_counts:
        for u in _db().find("users"):
            counts[u.get("role", "")] = counts.get(u.get("role", ""), 0) + 1
    out = []
    for r in _load().values():
        out.append({**{k: v for k, v in r.items() if k != "default"}, "users": counts.get(r["name"], 0),
                    "can": r["description"]})
    order = {n: i for i, n in enumerate(catalogue()["builtin"])}
    return sorted(out, key=lambda r: (order.get(r["name"], 99), r["name"]))


def create(name: str, label: str, description: str, permissions: list[str], by: str) -> dict:
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("role name: 2 to 32 characters, start with a letter, then letters, numbers, '-' or '_'")
    with _lock:
        if exists(name):
            raise ValueError(f"a role called '{name}' already exists")
        perms = _clean_perms(permissions)
        _check_pages(perms)
        _db().insert("roles", {"id": name, "label": (label or name)[:40], "description": description[:300], "permissions": perms,
                               "created": time.strftime("%Y-%m-%d %H:%M:%S"), "created_by": by})
    forget()
    return get(name)


def update(name: str, label: str | None, description: str | None, permissions: list[str] | None) -> dict:
    r = get(name)
    if not r:
        raise KeyError(name)
    if r["locked"]:
        raise ValueError("the admin role is locked: it always has every permission")
    fields: dict = {}
    if permissions is not None:
        perms = _clean_perms(permissions)
        _check_pages(perms)
        fields["permissions"] = perms
    if description is not None:
        fields["description"] = description[:300]
    if label is not None and not r["builtin"]:
        fields["label"] = label[:40]
    with _lock:
        if _db().get("roles", name):
            _db().update("roles", name, fields)
        else:                                                 # first edit of a built-in role: store it as an override
            doc = {"id": name, "label": r["label"], "description": r["description"], "permissions": r["permissions"],
                   "created": time.strftime("%Y-%m-%d %H:%M:%S"), "created_by": "built-in"}
            doc.update(fields)
            _db().insert("roles", doc)
    forget()
    return get(name)


def reset(name: str) -> dict:
    r = get(name)
    if not r or not r["builtin"] or r["locked"]:
        raise ValueError("only the analyst and viewer defaults can be reset")
    _db().delete("roles", name)
    forget()
    return get(name)


def delete(name: str) -> None:
    r = get(name)
    if not r:
        raise KeyError(name)
    if r["builtin"]:
        raise ValueError("the built-in roles cannot be deleted (analyst and viewer can be reset to their defaults)")
    n = _db().count("users", {"role": name})
    if n:
        raise ValueError(f"{n} user(s) still have the role '{name}': give them another role first")
    _db().delete("roles", name)
    forget()
