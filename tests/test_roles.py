"""Roles and permissions: sign-in of new users, built-in and custom roles, route coverage."""
import os
import re

import pytest

os.environ.setdefault("AIVD_OFFLINE_TEST", "1")
os.environ.setdefault("AIVD_DATA_DIR", "server_data_test")

from fastapi.testclient import TestClient  # noqa: E402

from server import roles, security  # noqa: E402
from server.app import create_app  # noqa: E402

API = "/api/v1"


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


def _login(client, user, pw):
    from server import ratelimit
    ratelimit._win.clear()          # other tests already used up the sign-in allowance
    r = client.post(f"{API}/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def admin(client):
    if not security.get_user("admin"):
        security.create_user("admin", "Test-pass-123", "admin")
    return _login(client, "admin", "Test-pass-123")


def _make(client, admin, name, role, must_change=False):
    if security.get_user(name):
        security.delete_user(name)
    r = client.post(f"{API}/users", headers=admin, json={"username": name, "password": "First-pass-123", "role": role, "must_change_password": must_change})
    assert r.status_code in (200, 201), r.text
    return _login(client, name, "First-pass-123")


def test_new_user_with_temporary_password_can_sign_in_and_load_the_app(client, admin):
    h = _make(client, admin, "newbie", "analyst", must_change=True)
    assert client.get(f"{API}/info", headers=h).status_code == 200
    me = client.get(f"{API}/auth/me", headers=h).json()
    assert me["must_change_password"] is True and "page.dashboard" in me["permissions"]
    # other data stays closed until a password is chosen
    assert client.get(f"{API}/datasets", headers=h).status_code == 403
    r = client.post(f"{API}/auth/change-password", headers=h, json={"current_password": "First-pass-123", "new_password": "Second-pass-456"})
    assert r.status_code == 200, r.text
    h2 = _login(client, "newbie", "Second-pass-456")
    assert client.get(f"{API}/datasets", headers=h2).status_code == 200


def test_viewer_is_read_only_and_gets_readable_errors(client, admin):
    h = _make(client, admin, "vera", "viewer")
    assert client.get(f"{API}/datasets", headers=h).status_code == 200
    for method, path in (("POST", "/datasets"), ("POST", "/predictions"), ("POST", "/projects"),
                         ("POST", "/training"), ("DELETE", "/assets/dataset/anything"), ("POST", "/models/auto-download")):
        r = client.request(method, API + path, headers=h, json={})
        assert r.status_code == 403, (method, path, r.status_code)
        assert "permission" in r.json()["detail"].lower() or "not allowed" in r.json()["detail"].lower() or "role" in r.json()["detail"].lower()
    me = client.get(f"{API}/auth/me", headers=h).json()
    assert "datasets.write" not in me["permissions"] and "page.train" not in me["permissions"]


def test_analyst_can_work_but_not_administer(client, admin):
    h = _make(client, admin, "andy", "analyst")
    assert client.post(f"{API}/projects", headers=h, json={"name": "andy-proj", "media_type": "video"}).status_code in (200, 201, 422)
    assert client.get(f"{API}/users", headers=h).status_code == 403
    assert client.post(f"{API}/users/roles", headers=h, json={"name": "x", "permissions": []}).status_code == 403
    assert client.post(f"{API}/models/auto-download", headers=h, json={}).status_code == 403


def test_custom_role_lifecycle(client, admin):
    r = client.post(f"{API}/users/roles", headers=admin, json={"name": "auditor", "label": "Auditor", "description": "Reads results", "permissions": ["page.dashboard", "page.results", "page.reports"]})
    assert r.status_code in (200, 201), r.text
    assert client.post(f"{API}/users/roles", headers=admin, json={"name": "auditor", "permissions": []}).status_code in (400, 409)
    for bad in ("Bad Name!", "admin", ""):
        assert client.post(f"{API}/users/roles", headers=admin, json={"name": bad, "permissions": []}).status_code in (400, 409, 422)
    # admin-only permissions can't be handed out
    assert client.post(f"{API}/users/roles", headers=admin, json={"name": "sneaky", "permissions": ["users.manage"]}).status_code in (400, 422)
    h = _make(client, admin, "audrey2", "auditor")
    me = client.get(f"{API}/auth/me", headers=h).json()
    assert sorted(me["permissions"]) == ["page.dashboard", "page.reports", "page.results"] and me["role_label"] == "Auditor"
    assert client.post(f"{API}/projects", headers=h, json={"name": "nope", "media_type": "video"}).status_code == 403
    # changing the role takes effect without a new sign-in
    r = client.patch(f"{API}/users/roles/auditor", headers=admin, json={"permissions": ["page.dashboard", "page.results", "page.reports", "page.projects", "projects.write"]})
    assert r.status_code == 200, r.text
    security._forget() if hasattr(security, "_forget") else None
    assert client.post(f"{API}/projects", headers=h, json={"name": "auditor-proj", "media_type": "video"}).status_code != 403
    # cannot delete while somebody holds it
    assert client.delete(f"{API}/users/roles/auditor", headers=admin).status_code in (400, 409)
    client.delete(f"{API}/users/audrey2", headers=admin)
    assert client.delete(f"{API}/users/roles/auditor", headers=admin).status_code in (200, 204)


def test_admin_role_is_locked_and_builtin_can_reset(client, admin):
    assert client.patch(f"{API}/users/roles/admin", headers=admin, json={"permissions": []}).status_code in (400, 403, 409)
    assert client.delete(f"{API}/users/roles/admin", headers=admin).status_code in (400, 403, 409)
    assert client.delete(f"{API}/users/roles/viewer", headers=admin).status_code in (400, 403, 409)
    roles_list = client.get(f"{API}/users/roles", headers=admin).json()
    names = {r["name"] for r in (roles_list if isinstance(roles_list, list) else roles_list.get("roles", []))}
    assert {"admin", "analyst", "viewer"} <= names
    assert client.get(f"{API}/users/permissions", headers=admin).status_code == 200


def test_sessions_list_and_end_one(client, admin):
    _make(client, admin, "sess1", "viewer")
    _login(client, "sess1", "First-pass-123")
    s = client.get(f"{API}/users/sess1/sessions", headers=admin)
    assert s.status_code == 200
    items = s.json() if isinstance(s.json(), list) else s.json().get("sessions", [])
    assert len(items) >= 2
    sid = items[0].get("id") or items[0].get("session_id")
    assert client.delete(f"{API}/users/sess1/sessions/{sid}", headers=admin).status_code in (200, 204)


def test_every_changing_route_has_a_permission_rule(client):
    """Fail-closed safety net: a new changing route must either match a rule or be admin-only on purpose."""
    spec = client.get(f"{API}/openapi.json").json()
    rules = roles.catalogue() if False else None  # noqa: F841
    missing = []
    for path, ops in spec["paths"].items():
        rel = path[len(API):] if path.startswith(API) else path
        if rel.startswith("/auth/") or rel in ("/health",):
            continue
        for method in ops:
            if method.upper() in ("GET", "HEAD", "OPTIONS"):
                continue
            concrete = re.sub(r"\{[^}]+\}", "x", rel)
            perm = roles.required_permission(method.upper(), concrete)
            if not perm:
                missing.append((method.upper(), rel))
    assert not missing, f"routes without a permission rule: {missing}"
