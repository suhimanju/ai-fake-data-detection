"""User management and the audit log (admin only)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from .. import audit, security
from ..schemas import Message, NewUser, PasswordReset, User, UserUpdate

router = APIRouter(prefix="/users", tags=["Users (admin)"], dependencies=[Depends(security.admin_user)])
audit_router = APIRouter(prefix="/audit", tags=["Users (admin)"], dependencies=[Depends(security.admin_user)])


def _ip(request: Request) -> str:
    return security.client_ip(request)


def _bad(e: Exception):
    raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


@router.get("/roles", summary="The roles and what each may do")
def roles():
    return [{"role": r, "can": security.ROLE_HELP[r]} for r in security.ROLES]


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
