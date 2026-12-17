"""Log in, see who you are, change your password."""
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm

from .. import audit, security
from ..config import API_PREFIX, get_server_settings
from ..schemas import LoginRequest, Message, PasswordChange, ProfileUpdate, RegisterRequest, TokenResponse, User

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _token(user, request: Request, provider: str = "password"):
    token, ttl, s = security.issue(user, request, provider)
    audit.log("auth.login", user["username"], f"session {s['id'][:8]}", ip=s["ip"], role=user["role"],
              detail=f"via {provider}")
    return {"access_token": token, "token_type": "bearer", "expires_in": ttl, "user": user}


def _login(username: str, password: str, request: Request):
    ip = security.client_ip(request)
    try:
        user = security.authenticate(username, password)
    except HTTPException as e:
        audit.log("auth.login_failed", username[:64], outcome="denied", detail=str(e.detail), ip=ip)
        raise
    return _token(user, request)


@router.post("/login", response_model=TokenResponse, summary="Log in with a JSON body")
def login(body: LoginRequest, request: Request):
    """Returns a token that names a new session. Send it on every other call as `Authorization: Bearer <access_token>`."""
    return _login(body.username, body.password, request)


@router.post("/token", response_model=TokenResponse, summary="Log in with a form (used by the Swagger 'Authorize' button)")
def token(request: Request, form: OAuth2PasswordRequestForm = Depends()):
    return _login(form.username, form.password, request)


@router.get("/me", response_model=User, summary="The logged-in user")
def me(user=Depends(security.current_user)):
    return user


@router.get("/profile", summary="Your profile: details, what you may do, your numbers and recent activity")
def profile(request: Request, user=Depends(security.current_user)):
    from ..db import get_db
    db, name = get_db(), user["username"]
    n_jobs = lambda **f: db.count("jobs", {"user": name, **f})          # counted by the database, never loaded in full
    recent = db.find("audit", {"user": name}, sort="ts", desc=True, limit=25)
    full = security.get_user(name) or {}
    return {"user": security.public(full) if full else user,
            "role_help": security.roles_module.role_help(user["role"]),
            "all_roles": [{"role": r["name"], "can": r["description"]} for r in security.roles_module.summary(False)],
            "stats": {"datasets": db.count("datasets", {"owner": name}),
                      "jobs": n_jobs(), "jobs_running": n_jobs(status={"$in": ["queued", "running"]}),
                      "jobs_failed": n_jobs(status="failed"),
                      "predictions": n_jobs(kind="prediction", status="succeeded"),
                      "trainings": n_jobs(kind="training", status="succeeded"),
                      "reports": db.count("reports", {"user": name}),
                      "sessions": len(security.list_sessions(name))},
            "security": {"has_password": bool(full.get("password_hash")), "provider": full.get("provider") or "password",
                         "password_changed": full.get("password_changed") or "", "last_login": full.get("last_login"),
                         "min_password_length": get_server_settings().min_password},
            "recent": [{"time": e["time"], "action": e["action"], "target": e.get("target", ""), "outcome": e.get("outcome", "ok"),
                        "ip": e.get("ip", "")} for e in recent]}


@router.patch("/profile", response_model=User, summary="Update your own details and preferences")
def update_profile(body: ProfileUpdate, request: Request, user=Depends(security.current_user)):
    try:
        out = security.update_profile(user["username"], body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    audit.log("auth.profile_update", user["username"], detail=", ".join(sorted(body.model_dump(exclude_none=True))),
              ip=security.client_ip(request), role=user["role"])
    return out


@router.post("/logout", response_model=Message, summary="Sign out: ends this session at once")
def logout(request: Request, user=Depends(security.current_user)):
    security.revoke_session(request.state.session_id, "signed out")
    audit.log("auth.logout", user["username"], ip=security.client_ip(request), role=user["role"])
    return {"message": "signed out"}


@router.get("/sessions", summary="Your open sessions (where you are signed in)")
def my_sessions(request: Request, user=Depends(security.current_user)):
    cur = request.state.session_id
    return [{**s, "current": s["id"] == cur} for s in security.list_sessions(user["username"])]


@router.delete("/sessions/{session_id}", response_model=Message, summary="End one of your sessions")
def end_session(session_id: str, request: Request, user=Depends(security.current_user)):
    s = security._db().get("sessions", session_id)
    if not s or s["username"] != user["username"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    security.revoke_session(session_id, "ended by the user")
    audit.log("auth.session_end", user["username"], session_id[:8], ip=security.client_ip(request), role=user["role"])
    return {"message": "session ended"}


@router.post("/logout-others", response_model=Message, summary="Sign out everywhere except here")
def logout_others(request: Request, user=Depends(security.current_user)):
    n = security.revoke_user_sessions(user["username"], except_id=request.state.session_id, reason="signed out everywhere")
    audit.log("auth.logout_others", user["username"], detail=f"{n} sessions", ip=security.client_ip(request), role=user["role"])
    return {"message": f"{n} other session(s) ended"}


@router.post("/change-password", response_model=Message, summary="Change your own password (other sessions end)")
def change_password(body: PasswordChange, request: Request, user=Depends(security.current_user)):
    full = security.get_user(user["username"])
    if not full.get("password_hash"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "this account signs in with its provider and has no password")
    if not security.verify_password(body.current_password, full["password_hash"]):
        audit.log("auth.password_change", user["username"], outcome="denied", detail="wrong current password",
                  ip=security.client_ip(request), role=user["role"])
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "the current password is wrong")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "choose a password that is different from the current one")
    try:
        security.set_password(user["username"], body.new_password, keep_session=request.state.session_id)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    audit.log("auth.password_change", user["username"], ip=security.client_ip(request), role=user["role"])
    return {"message": "password changed; your other sessions were ended"}


# ---------------------------------------------------------------- self-registration
@router.post("/register", response_model=TokenResponse, status_code=201,
             summary="Create your own account (if allow_registration is on) and log in")
def register(body: RegisterRequest, request: Request):
    cfg = get_server_settings()
    if not cfg.allow_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "self-registration is switched off - ask an admin for an account")
    role = cfg.registration_role if security.roles_module.exists(cfg.registration_role) and cfg.registration_role != "admin" else "analyst"
    if not security.has_users():
        role = "admin"                      # the very first account of a new installation administers it
    try:
        user = security.create_user(body.username, body.password, role, body.full_name)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    audit.log("auth.register", user["username"], detail=f"role {role}", ip=security.client_ip(request), role=role)
    return _token(user, request)


# ---------------------------------------------------------------- sign in with Google (OpenID Connect)
_discovery: dict = {}


def _provider(name: str) -> dict:
    p = get_server_settings().oidc.get(name)
    if not p or not p.get("enabled"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"sign-in with '{name}' is not enabled (configs/server.json -> auth.oidc)")
    if not p.get("client_id") or not os.environ.get(p.get("client_secret_env", "")):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"'{name}' sign-in needs client_id in configs/server.json and the secret in the "
                            f"environment variable {p.get('client_secret_env')}")
    return p


def _endpoints(p: dict) -> dict:
    url = p["discovery_url"]
    if url not in _discovery:
        r = httpx.get(url, timeout=10)
        r.raise_for_status()
        _discovery[url] = r.json()
    return _discovery[url]


def _redirect_uri(request: Request, name: str) -> str:
    base = get_server_settings().public_url or str(request.base_url).rstrip("/")
    return f"{base}{API_PREFIX}/auth/oidc/{name}/callback"


def _sign(data: str) -> str:
    return data + "." + hmac.new(security._secret(), data.encode(), hashlib.sha256).hexdigest()


def _unsign(value: str) -> str | None:
    data, _, sig = (value or "").rpartition(".")
    good = hmac.new(security._secret(), data.encode(), hashlib.sha256).hexdigest()
    return data if data and hmac.compare_digest(good, sig) else None


@router.get("/providers", summary="How people can sign in: password, registration, Google (no login needed)")
def providers():
    cfg = get_server_settings()
    out = []
    for name, p in cfg.oidc.items():
        if p.get("enabled"):
            out.append({"id": name, "label": p.get("label", f"Sign in with {name.capitalize()}"),
                        "login_url": f"{API_PREFIX}/auth/oidc/{name}/login",
                        "configured": bool(p.get("client_id") and os.environ.get(p.get("client_secret_env", "")))})
    return {"password": True, "registration": cfg.allow_registration, "providers": out}


@router.get("/oidc/{name}/login", summary="Start 'Sign in with Google' (the browser is redirected to Google)")
def oidc_login(name: str, request: Request):
    p = _provider(name)
    ep = _endpoints(p)
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    q = {"client_id": p["client_id"], "response_type": "code", "scope": "openid email profile",
         "redirect_uri": _redirect_uri(request, name), "state": state, "nonce": nonce, "prompt": "select_account"}
    resp = RedirectResponse(f"{ep['authorization_endpoint']}?{urlencode(q)}", status_code=302)
    resp.set_cookie("aivd_oidc", _sign(f"{name}|{state}|{nonce}|{int(time.time())}"), max_age=600, httponly=True,
                    samesite="lax", secure=request.url.scheme == "https")
    return resp


@router.get("/oidc/{name}/callback", include_in_schema=False)
def oidc_callback(name: str, request: Request, code: str = "", state: str = "", error: str = ""):
    def fail(msg):
        return RedirectResponse("/#login_error=" + quote(msg), status_code=302)
    if error:
        return fail(f"sign-in cancelled ({error})")
    p = _provider(name)
    data = _unsign(request.cookies.get("aivd_oidc", ""))
    if not data:
        return fail("the sign-in took too long or cookies are blocked - try again")
    c_name, c_state, _nonce, ts = data.split("|")
    if c_name != name or not hmac.compare_digest(c_state, state) or time.time() - int(ts) > 600:
        return fail("invalid sign-in state - try again")
    ep = _endpoints(p)
    try:
        tok = httpx.post(ep["token_endpoint"], timeout=15, data={
            "code": code, "client_id": p["client_id"], "client_secret": os.environ[p["client_secret_env"]],
            "redirect_uri": _redirect_uri(request, name), "grant_type": "authorization_code"})
        tok.raise_for_status()
        info = httpx.get(ep["userinfo_endpoint"], timeout=15,
                         headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
        info.raise_for_status()
        info = info.json()
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return fail(f"could not complete the sign-in ({type(e).__name__})")
    email = (info.get("email") or "").lower()
    if not email or info.get("email_verified") is False:
        return fail("your account has no verified e-mail address")
    domains = [d.lower() for d in p.get("allowed_domains", [])]
    if domains and email.split("@")[-1] not in domains:
        return fail(f"only accounts from {', '.join(domains)} may sign in")
    role = "admin" if email in [a.lower() for a in p.get("admin_emails", [])] or not security.has_users() \
        else get_server_settings().registration_role
    if not get_server_settings().allow_registration and not security.get_user(email) and security.has_users() \
            and email not in [a.lower() for a in p.get("admin_emails", [])]:
        return fail("no account exists for this e-mail - ask an admin to create one")
    try:
        user = security.get_or_create_external(email, info.get("name", ""), name, role)
    except HTTPException as e:
        audit.log("auth.login_failed", email, outcome="denied", detail=str(e.detail), ip=security.client_ip(request))
        return fail(str(e.detail))
    # the browser gets a one-time code (valid 60 s), not the token: tokens never appear in addresses or history
    code_id = secrets.token_urlsafe(32)
    security._db().insert("oidc_codes", {"id": hashlib.sha256(code_id.encode()).hexdigest(), "username": user["username"],
                                         "provider": name, "expires": time.time() + 60})
    resp = RedirectResponse(f"/#code={code_id}", status_code=302)
    resp.delete_cookie("aivd_oidc")
    return resp


@router.post("/exchange", response_model=TokenResponse, include_in_schema=False)
def exchange(body: dict, request: Request):
    """Trade the one-time code from the Google sign-in redirect for a session token."""
    key = hashlib.sha256(str(body.get("code", "")).encode()).hexdigest()
    row = security._db().get("oidc_codes", key)
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "the sign-in code is not valid - sign in again")
    security._db().delete("oidc_codes", key)                        # single use
    u = security.get_user(row["username"])
    if row["expires"] < time.time() or not u or u.get("active", True) is False:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "the sign-in code expired - sign in again")
    return _token(security.public(u), request, row["provider"])
