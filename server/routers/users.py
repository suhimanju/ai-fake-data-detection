"""User management and the audit log (admin only)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from .. import audit, roles, security
from ..schemas import Message, NewRole, NewUser, PasswordReset, RoleUpdate, User, UserUpdate

router = APIRouter(prefix="/users", tags=["Users (admin)"], dependencies=[Depends(security.admin_user)])
audit_router = APIRouter(prefix="/audit", tags=["Users (admin)"], dependencies=[Depends(security.admin_user)])


def _ip(request: Request) -> str:
    return security.client_ip(request)


def _bad(e: Exception):
    raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.get("/roles", summary="The roles, what each may do and how many users have it")
def list_roles():
    return roles.summary()


@router.get("/permissions", summary="Every permission a role can be given (pages and actions)")
def list_permissions():
    return [{k: v for k, v in p.items()} for p in roles.catalogue()["permissions"]]


@router.post("/roles", status_code=201, summary="Create a custom role")
def create_role(body: NewRole, request: Request, admin=Depends(security.admin_user)):
    try:
        r = roles.create(body.name, body.label, body.description, body.permissions, admin["username"])
    except ValueError as e:
        _bad(e)
    audit.log("role.create", admin["username"], r["name"], detail=f"{len(r['permissions'])} permissions", ip=_ip(request), role="admin")
    return r


@router.patch("/roles/{name}", summary="Change what a role may do (the admin role is locked)")
def update_role(name: str, body: RoleUpdate, request: Request, admin=Depends(security.admin_user)):
    try:
        r = roles.update(name.lower(), body.label, body.description, body.permissions)
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "role not found") from None
    except ValueError as e:
        _bad(e)
    security._forget()
    audit.log("role.update", admin["username"], r["name"], detail=f"{len(r['permissions'])} permissions", ip=_ip(request), role="admin")
    return r


@router.post("/roles/{name}/reset", summary="Put analyst or viewer back to its default permissions")
def reset_role(name: str, request: Request, admin=Depends(security.admin_user)):
    try:
        r = roles.reset(name.lower())
    except ValueError as e:
        _bad(e)
    security._forget()
    audit.log("role.reset", admin["username"], name.lower(), ip=_ip(request), role="admin")
    return r


@router.delete("/roles/{name}", response_model=Message, summary="Delete a custom role (nobody may still have it)")
def delete_role(name: str, request: Request, admin=Depends(security.admin_user)):
    try:
        roles.delete(name.lower())
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "role not found") from None
    except ValueError as e:
        _bad(e)
    audit.log("role.delete", admin["username"], name.lower(), ip=_ip(request), role="admin")
    return {"message": f"role {name} deleted"}


@router.get("", response_model=list[User], summary="List users")
def list_users():
    return security.list_users()


@router.post("", response_model=User, status_code=201, summary="Create a user")
def create_user(body: NewUser, request: Request, admin=Depends(security.admin_user)):
    try:
        u = security.create_user(body.username, body.password, body.role, body.full_name, body.must_change_password)
    except ValueError as e:
        _bad(e)
    audit.log("user.create", admin["username"], u["username"], detail=f"role {u['role']}", ip=_ip(request), role="admin")
    return u


@router.patch("/{username}", response_model=User, summary="Change a user's role, name, active state, or unlock them")
def update_user(username: str, body: UserUpdate, request: Request, admin=Depends(security.admin_user)):
    try:
        u = security.update_user(username.lower(), body.role, body.full_name, body.active, body.unlock)
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found") from None
    except ValueError as e:
        _bad(e)
    audit.log("user.update", admin["username"], username.lower(), ip=_ip(request), role="admin",
              detail=", ".join(f"{k}={v}" for k, v in body.model_dump(exclude_none=True).items()))
    return u


@router.post("/{username}/password", response_model=Message, summary="Set a new password for a user (their sessions end)")
def reset_password(username: str, body: PasswordReset, request: Request, admin=Depends(security.admin_user)):
    try:
        security.set_password(username.lower(), body.new_password, body.must_change_password)
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found") from None
    except ValueError as e:
        _bad(e)
    audit.log("user.password_reset", admin["username"], username.lower(), ip=_ip(request), role="admin")
    return {"message": f"password of {username} changed; their sessions were ended"}


@router.get("/{username}/sessions", summary="Open sessions of a user")
def user_sessions(username: str):
    return security.list_sessions(username)


@router.delete("/{username}/sessions/{session_id}", response_model=Message, summary="End one session of a user")
def end_user_session(username: str, session_id: str, request: Request, admin=Depends(security.admin_user)):
    sess = security._db().get("sessions", session_id)
    if not sess or sess["username"] != username.lower():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    security.revoke_session(session_id, "ended by an admin")
    audit.log("user.session_revoked", admin["username"], username.lower(), detail=session_id[:8], ip=_ip(request), role="admin")
    return {"message": "session ended"}


@router.delete("/{username}/sessions", response_model=Message, summary="End every session of a user")
def end_user_sessions(username: str, request: Request, admin=Depends(security.admin_user)):
    if not security.get_user(username):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    n = security.revoke_user_sessions(username, reason="ended by an admin")
    audit.log("user.sessions_revoked", admin["username"], username.lower(), detail=f"{n} sessions", ip=_ip(request), role="admin")
    return {"message": f"{n} session(s) of {username} ended"}


@router.delete("/{username}", response_model=Message, summary="Delete a user")
def delete_user(username: str, request: Request, admin=Depends(security.admin_user)):
    if username.lower() == admin["username"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "you cannot delete yourself")
    try:
        security.delete_user(username.lower())
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found") from None
    except ValueError as e:
        _bad(e)
    audit.log("user.delete", admin["username"], username.lower(), ip=_ip(request), role="admin")
    return {"message": f"user {username} deleted"}


@audit_router.get("", summary="The audit log: who did what and when (newest first)")
def audit_log(user: Optional[str] = None, action: Optional[str] = Query(None, description="prefix, e.g. auth. or user."),
              outcome: Optional[str] = Query(None, description="ok, denied or error"), text: Optional[str] = None,
              limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    return audit.search(user, action, outcome, text, limit, offset)
