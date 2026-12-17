"""
Users, roles, passwords and sessions.

* Passwords are never stored: only a salted PBKDF2-SHA256 hash (310,000 rounds). Wrong passwords lock the
  account for a few minutes (the counter lives in the database, so it holds across several servers).
* A login creates a SESSION (database collection "sessions") and returns a signed token (JWT, HS256) that
  names it. Clients send the token as:  Authorization: Bearer <token>
  A request is accepted only while its session is valid: not signed out, not revoked, not idle for longer than
  session_idle_minutes and not older than token_hours. Admins and users can end sessions at any time.
* Roles (least privilege):
    admin    everything: users, training, models, datasets, settings, audit log
    analyst  analyse files, predict, projects, reports, upload and manage own datasets
    viewer   read only: look at results, predictions and reports (any request that changes something is refused)
* Accounts can be switched off (active = false) and can be forced to choose a new password at next sign-in.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from .config import API_PREFIX, get_server_settings

from . import roles as _roles          # noqa: E402  - roles and permissions: configs/roles.json plus the "roles" collection

roles_module = _roles


def role_names() -> list[str]:
    return _roles.names()


def has(user: dict, perm: str) -> bool:
    """Does this signed-in user hold the permission? (admin always does)"""
    return _roles.has(user, perm)


def _check_role(role: str):
    if not _roles.exists(role):
        raise ValueError(f"unknown role '{role}'; the roles are: {', '.join(_roles.names())}")
_lock = threading.Lock()
_unknown_failures: dict[str, list[float]] = {}      # wrong passwords for names that do not exist (still slowed down)
oauth2 = OAuth2PasswordBearer(tokenUrl=f"{API_PREFIX}/auth/token", auto_error=False)
_COMMON = {"password", "password1", "passw0rd", "qwerty123", "letmein123", "welcome123", "admin12345", "123456789",
           "1234567890", "iloveyou12", "changeme123", "phoenix123", "teamphoenix"}
FMT = "%Y-%m-%d %H:%M:%S"


def now_str(ts: float | None = None) -> str:
    return time.strftime(FMT, time.localtime(ts or time.time()))


# ---------------------------------------------------------------- password hashing
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt, dk = stored.split("$")
        new = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(new, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


_DUMMY = hash_password("not-a-real-password")       # compared when the user does not exist, so timing does not reveal it


def check_password_rules(password: str, username: str = ""):
    n = get_server_settings().min_password
    if len(password) < n:
        raise ValueError(f"the password must have at least {n} characters")
    if len(password) > 256:
        raise ValueError("the password is too long (256 characters at most)")
    if password.isdigit() or password.isalpha():
        raise ValueError("the password must mix letters with numbers or symbols")
    low = password.lower()
    if low in _COMMON or (username and username.split("@")[0].lower() in low and len(username.split("@")[0]) >= 4):
        raise ValueError("the password is too easy to guess (common word or contains the username)")


# ---------------------------------------------------------------- users (database collection "users")
def _db():
    from .db import get_db
    return get_db()


def _forget():
    """A user changed: drop the 3-second session cache of this server so the change applies at once."""
    _cache.clear()


def public(u: dict) -> dict:
    out = {k: u.get(k) for k in ("username", "role", "full_name", "created", "last_login")}
    for k in ("email", "job_title", "organisation", "bio", "timezone", "avatar_color", "password_changed"):
        out[k] = u.get(k) or ""
    out["prefs"] = u.get("prefs") or {}
    out["provider"] = u.get("provider") or "password"
    out["active"] = u.get("active", True) is not False
    out["must_change_password"] = bool(u.get("must_change_password"))
    out["permissions"] = _roles.permissions_of(u.get("role", ""))
    out["role_label"] = (_roles.get(u.get("role", "")) or {}).get("label", u.get("role", ""))
    out["locked"] = bool(u.get("locked_until") and u["locked_until"] > time.time())
    return out


def list_users() -> list[dict]:
    return [public(u) for u in _db().find("users", sort="created", desc=False)]


def get_user(username: str) -> dict | None:
    return _db().get("users", username.strip().lower())


def _valid_username(username: str):
    if not username or not username.replace("_", "").replace("-", "").replace(".", "").replace("@", "").isalnum() \
            or len(username) > 64:
        raise ValueError("username: up to 64 letters, numbers, '.', '-', '_' or an e-mail address")


def create_user(username: str, password: str, role: str = "analyst", full_name: str = "",
                must_change: bool = False) -> dict:
    username = username.strip().lower()
    _valid_username(username)
    _check_role(role)
    check_password_rules(password, username)
    with _lock:
        if get_user(username):
            raise ValueError(f"user '{username}' already exists")
        doc = {"id": username, "username": username, "role": role, "full_name": full_name[:120],
               "password_hash": hash_password(password), "created": now_str(), "last_login": None,
               "active": True, "must_change_password": bool(must_change), "failed_count": 0, "locked_until": 0}
        _db().insert("users", doc)
    return public(doc)


def get_or_create_external(email: str, full_name: str, provider: str, role: str) -> dict:
    """Account for a Google (or other OpenID Connect) sign-in: the e-mail address is the username.
    No password is stored; such accounts can only sign in through their provider."""
    username = email.strip().lower()
    with _lock:
        u = get_user(username)
        if u:
            if u.get("active", True) is False:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "this account has been switched off - ask an admin")
            return public(_db().update("users", username, {"last_login": now_str()}))
        doc = {"id": username, "username": username, "role": role, "full_name": full_name[:120], "password_hash": None,
               "provider": provider, "created": now_str(), "last_login": now_str(), "active": True,
               "must_change_password": False, "failed_count": 0, "locked_until": 0}
        _db().insert("users", doc)
    return public(doc)


def set_password(username: str, password: str, must_change: bool = False, keep_session: str | None = None):
    check_password_rules(password, username)
    if not get_user(username):
        raise KeyError(username)
    _db().update("users", username.strip().lower(), {"password_hash": hash_password(password),
                                                      "must_change_password": must_change, "failed_count": 0,
                                                      "locked_until": 0, "password_changed": now_str()})
    _forget()
    revoke_user_sessions(username, except_id=keep_session, reason="password changed")


PROFILE_TEXT = {"full_name": 120, "email": 160, "job_title": 80, "organisation": 120, "bio": 300, "timezone": 64}
AVATAR_COLORS = ("phoenix", "indigo", "teal", "rose")
PREF_KEYS = {"theme": ("light", "dark"), "accent": AVATAR_COLORS}


def update_profile(username: str, fields: dict) -> dict:
    """The person's own details. Only these fields can change here (never the role or the active state)."""
    u = get_user(username)
    if not u:
        raise KeyError(username)
    out = {}
    for k, n in PROFILE_TEXT.items():
        if fields.get(k) is not None:
            v = " ".join(str(fields[k]).split()) if k != "bio" else str(fields[k]).strip()
            if len(v) > n:
                raise ValueError(f"{k.replace('_', ' ')}: at most {n} characters")
            if k == "email" and v and not (1 < v.find("@") < len(v) - 3 and " " not in v and "." in v.split("@")[-1]):
                raise ValueError("email: that does not look like an e-mail address")
            out[k] = v
    if fields.get("avatar_color") is not None:
        if fields["avatar_color"] not in AVATAR_COLORS:
            raise ValueError(f"avatar colour must be one of {', '.join(AVATAR_COLORS)}")
        out["avatar_color"] = fields["avatar_color"]
    if fields.get("prefs") is not None:
        prefs = dict(u.get("prefs") or {})
        for k, v in fields["prefs"].items():
            if k in PREF_KEYS:
                if v not in PREF_KEYS[k]:
                    raise ValueError(f"{k}: choose one of {', '.join(PREF_KEYS[k])}")
                prefs[k] = v
            elif k == "formats":
                if not isinstance(v, list) or any(f not in ("pdf", "docx", "pptx", "xlsx", "csv") for f in v):
                    raise ValueError("formats: a list of pdf, docx, pptx, xlsx, csv")
                prefs[k] = v
            elif k == "page_size":
                if v not in (25, 50, 100, 200):
                    raise ValueError("page_size: 25, 50, 100 or 200")
                prefs[k] = v
        out["prefs"] = prefs
    with _lock:
        res = _db().update("users", u["id"], out) if out else u
        _forget()
    return public(res)


def _admins() -> int:
    return _db().count("users", {"role": "admin", "active": True}) or _db().count("users", {"role": "admin"})


def update_user(username: str, role: str | None = None, full_name: str | None = None, active: bool | None = None,
                unlock: bool = False) -> dict:
    with _lock:
        u = get_user(username)
        if not u:
            raise KeyError(username)
        fields = {}
        losing_admin = (u["role"] == "admin" and u.get("active", True) is not False
                        and ((role is not None and role != "admin") or active is False))
        if losing_admin and _db().count("users", {"role": "admin", "active": True}) <= 1:
            raise ValueError("cannot remove or switch off the last active admin")
        if role is not None:
            _check_role(role)
            fields["role"] = role
        if full_name is not None:
            fields["full_name"] = full_name[:120]
        if active is not None:
            fields["active"] = bool(active)
        if unlock:
            fields.update(failed_count=0, locked_until=0)
        out = public(_db().update("users", u["id"], fields) if fields else u)
        _forget()
    if active is False or (role is not None and role != u["role"]):
        revoke_user_sessions(username, reason="account changed")       # a new role or a switched-off account applies at once
    return out


def delete_user(username: str):
    with _lock:
        u = get_user(username)
        if not u:
            raise KeyError(username)
        if u["role"] == "admin" and _db().count("users", {"role": "admin", "active": True}) <= 1:
            raise ValueError("cannot delete the last active admin")
        _db().delete("users", u["id"])
    _forget()
    revoke_user_sessions(username, reason="account deleted")


def has_users() -> bool:
    return _db().count("users") > 0


# ---------------------------------------------------------------- login with lockout (counter kept in the database)
def authenticate(username: str, password: str) -> dict:
    cfg = get_server_settings()
    username = username.strip().lower()[:64]
    now = time.time()
    u = get_user(username)
    if u is None:
        with _lock:                                                  # unknown name: slow it down the same way
            recent = [x for x in _unknown_failures.get(username, []) if now - x < cfg.lockout_minutes * 60]
            _unknown_failures[username] = recent
            if len(_unknown_failures) > 5000:
                _unknown_failures.clear()
        verify_password(password, _DUMMY)                            # same time as a real check
        with _lock:
            _unknown_failures.setdefault(username, []).append(now)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong username or password")
    if u.get("locked_until", 0) > now:
        wait = int(u["locked_until"] - now) + 1
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"too many wrong passwords - try again in {wait} seconds",
                            headers={"Retry-After": str(wait)})
    if not u.get("password_hash"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            f"this account signs in with {u.get('provider', 'its provider').capitalize()} - use that button")
    if not verify_password(password, u["password_hash"]):
        n = int(u.get("failed_count", 0)) + 1
        fields = {"failed_count": n}
        if n >= cfg.max_attempts:
            fields.update(locked_until=now + cfg.lockout_minutes * 60, failed_count=0)
        _db().update("users", u["id"], fields)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong username or password")
    if u.get("active", True) is False:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this account has been switched off - ask an admin")
    return public(_db().update("users", username, {"last_login": now_str(), "failed_count": 0, "locked_until": 0}))


# ---------------------------------------------------------------- tokens (JWT HS256) naming a session
def _secret() -> bytes:
    env = os.environ.get("AIVD_SECRET_KEY")
    if env:
        if len(env) < 32:
            raise RuntimeError("AIVD_SECRET_KEY must have at least 32 characters")
        return env.encode()
    f = get_server_settings().secret_file
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            f.chmod(0o600)
        except OSError:
            pass
    return f.read_text().strip().encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


_ISS = "aivd"
_cache: dict[str, tuple[float, dict, dict]] = {}     # session id -> (checked at, session, user): 3 s, so a busy page costs one lookup
_CACHE_S = 3.0


def client_ip(request: Request | None) -> str:
    if request is None:
        return ""
    cfg = get_server_settings()
    if cfg.trust_proxy:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else ""


def create_session(user: dict, request: Request | None = None, provider: str = "password") -> dict:
    cfg = get_server_settings()
    now = time.time()
    old = sorted(_db().find("sessions", {"username": user["username"], "revoked": False}), key=lambda s: s["created_ts"])
    for s in old[:max(0, len(old) - cfg.max_sessions + 1)]:           # too many open sessions: the oldest ends
        revoke_session(s["id"], reason="too many sessions")
    s = {"id": uuid.uuid4().hex, "username": user["username"], "created": now_str(now), "created_ts": now,
         "last_seen": now, "expires": now + cfg.token_hours * 3600, "ip": client_ip(request),
         "agent": (request.headers.get("user-agent", "") if request else "")[:200], "provider": provider,
         "revoked": False, "revoked_reason": ""}
    _db().insert("sessions", s)
    return s


def make_token(user: dict, session: dict) -> tuple[str, int]:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps({"iss": _ISS, "sub": user["username"], "jti": session["id"], "iat": int(time.time()),
                            "exp": int(session["expires"])}).encode())
    sig = _b64(hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}", int(session["expires"] - time.time())


def issue(user: dict, request: Request | None = None, provider: str = "password") -> tuple[str, int, dict]:
    """Create a session for an authenticated user. Returns (token, seconds valid, session)."""
    s = create_session(user, request, provider)
    token, ttl = make_token(user, s)
    return token, ttl, s


def read_token(token: str) -> dict:
    bad = HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token - log in again",
                        headers={"WWW-Authenticate": "Bearer"})
    try:
        head, body, sig = token.split(".")
        if json.loads(_unb64(head)).get("alg") != "HS256":
            raise bad
        good = _b64(hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(good, sig):
            raise bad
        claims = json.loads(_unb64(body))
        if claims.get("iss") != _ISS or claims["exp"] < time.time() or not claims.get("jti"):
            raise bad
        return claims
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise bad from None


def revoke_session(session_id: str, reason: str = "signed out") -> bool:
    s = _db().get("sessions", session_id)
    _cache.pop(session_id, None)
    if not s or s.get("revoked"):
        return False
    _db().update("sessions", session_id, {"revoked": True, "revoked_reason": reason, "revoked_at": now_str()})
    return True


def revoke_user_sessions(username: str, except_id: str | None = None, reason: str = "revoked") -> int:
    n = 0
    for s in _db().find("sessions", {"username": username.strip().lower(), "revoked": False}):
        if s["id"] != except_id and revoke_session(s["id"], reason):
            n += 1
    return n


def list_sessions(username: str) -> list[dict]:
    now = time.time()
    idle = get_server_settings().session_idle_minutes * 60
    out = []
    for s in _db().find("sessions", {"username": username.strip().lower(), "revoked": False}, sort="created_ts"):
        if s["expires"] > now and now - s["last_seen"] <= idle:
            out.append({"id": s["id"], "created": s["created"], "last_seen": now_str(s["last_seen"]), "ip": s["ip"],
                        "agent": s["agent"], "provider": s.get("provider", "password"),
                        "expires": now_str(s["expires"])})
    return out


def purge_sessions():
    """Remove sessions that ended long ago (keeps the collection small)."""
    cutoff = time.time() - 7 * 86400
    for s in _db().find("sessions", {"expires": {"$lt": cutoff}}, limit=500):
        _db().delete("sessions", s["id"])


# ---------------------------------------------------------------- FastAPI dependencies
SAFE = ("GET", "HEAD", "OPTIONS")
ALWAYS_OK = (f"{API_PREFIX}/auth/",)          # sign out, change password, own sessions: allowed for every role


def current_user(request: Request, token: str | None = Depends(oauth2)) -> dict:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "log in first (send Authorization: Bearer <token>)",
                            headers={"WWW-Authenticate": "Bearer"})
    claims = read_token(token)
    sid = claims["jti"]
    now = time.time()
    hit = _cache.get(sid)
    if hit and now - hit[0] < _CACHE_S:
        s, u = hit[1], hit[2]
    else:
        s = _db().get("sessions", sid)
        u = get_user(claims["sub"])
        if len(_cache) > 2000:
            _cache.clear()
        if s and u:
            _cache[sid] = (now, s, u)
    gone = HTTPException(status.HTTP_401_UNAUTHORIZED, "your session has ended - log in again",
                         headers={"WWW-Authenticate": "Bearer"})
    if not s or not u or s.get("revoked") or s["username"] != u["username"]:
        raise gone
    cfg = get_server_settings()
    if s["expires"] < now or now - s["last_seen"] > cfg.session_idle_minutes * 60:
        revoke_session(sid, "expired")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "your session expired - log in again",
                            headers={"WWW-Authenticate": "Bearer"})
    if u.get("active", True) is False:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this account has been switched off - ask an admin")
    if now - s["last_seen"] > 60:                      # sliding idle timeout, written at most once a minute
        _db().update("sessions", sid, {"last_seen": now})
        s["last_seen"] = now
    path = request.url.path
    own = path.startswith(ALWAYS_OK) or path == f"{API_PREFIX}/info"       # a person who must pick a new password may still open the app
    if u.get("must_change_password") and not own:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "you must choose a new password first (Settings -> Change your password)")
    pub = public(u)
    if request.method not in SAFE and not path.startswith(ALWAYS_OK):
        rel = path[len(API_PREFIX):] if path.startswith(API_PREFIX) else path
        need = _roles.required_permission(request.method, rel)
        if need is None:                                   # no rule covers this call: only the all-powerful role may use it
            need = "users.manage"
        if need not in pub["permissions"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, _denied_text(pub, need))
    request.state.user = pub
    request.state.session_id = sid
    return pub


def _denied_text(user: dict, perm: str) -> str:
    label = next((p["label"] for p in _roles.catalogue()["permissions"] if p["key"] == perm), perm)
    return f"your role ({user.get('role_label') or user['role']}) may not do this: {label}. Ask an admin if you need it."


def require(perm: str):
    """Dependency for a route that needs one permission (the route rules in configs/roles.json already check the method)."""
    def dep(user: dict = Depends(current_user)) -> dict:
        if perm not in user["permissions"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, _denied_text(user, perm))
        return user
    dep.__name__ = f"require_{perm.replace('.', '_')}"
    return dep


def require_any(*perms: str):
    """Dependency: the user needs at least one of these permissions."""
    def dep(user: dict = Depends(current_user)) -> dict:
        if not any(p in user["permissions"] for p in perms):
            raise HTTPException(status.HTTP_403_FORBIDDEN, _denied_text(user, perms[0]))
        return user
    dep.__name__ = "require_any_" + "_".join(p.replace(".", "_") for p in perms)
    return dep


def admin_user(user: dict = Depends(current_user)) -> dict:
    if "users.manage" not in user["permissions"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can do this")
    return user
