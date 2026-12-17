"""
Admin tasks from the command line (no server needed):

    python -m server.manage create-admin                 # asks for a username and password
    python -m server.manage create-user analyst1 --role analyst
    python -m server.manage reset-password admin
    python -m server.manage list-users
    python -m server.manage export-openapi docs/openapi.json
"""
import argparse
import getpass
import json
import os
import sys

from . import security


def ask_password(confirm=True) -> str:
    env = os.environ.get("AIVD_ADMIN_PASSWORD")
    if env:
        return env
    while True:
        p = getpass.getpass("  Password (at least 8 characters, letters and numbers): ")
        try:
            security.check_password_rules(p)
        except ValueError as e:
            print(f"  [!] {e}")
            continue
        if not confirm or getpass.getpass("  Type it again: ") == p:
            return p
        print("  [!] the two passwords are different")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin", help="create the first admin (skipped if one exists, unless --force)")
    ca.add_argument("--username", default=None)
    ca.add_argument("--force", action="store_true")
    cu = sub.add_parser("create-user")
    cu.add_argument("username")
    cu.add_argument("--role", default="analyst", help="admin, analyst, viewer or a custom role")
    cu.add_argument("--full-name", default="")
    rp = sub.add_parser("reset-password")
    rp.add_argument("username")
    sub.add_parser("list-users")
    sub.add_parser("has-users", help="exit code 0 if at least one user exists")
    eo = sub.add_parser("export-openapi")
    eo.add_argument("path", nargs="?", default="docs/openapi.json")
    a = ap.parse_args()

    try:
        if a.cmd == "create-admin":
            admins = [u for u in security.list_users() if u["role"] == "admin"]
            if admins and not a.force:
                print(f"[ok] An admin already exists ({admins[0]['username']}) - skipping")
                return
            name = a.username or os.environ.get("AIVD_ADMIN_USER") or input("  Admin username [admin]: ").strip() or "admin"
            u = security.create_user(name, ask_password(), "admin", "Administrator")
            print(f"[ok] Admin '{u['username']}' created. Use it to log in to the app.")
        elif a.cmd == "create-user":
            u = security.create_user(a.username, ask_password(), a.role, a.full_name)
            print(f"[ok] User '{u['username']}' ({u['role']}) created")
        elif a.cmd == "reset-password":
            security.set_password(a.username.lower(), ask_password())
            print("[ok] Password changed")
        elif a.cmd == "list-users":
            for u in security.list_users():
                print(f"{u['username']:20s} {u['role']:8s} last login: {u.get('last_login') or '-'}")
        elif a.cmd == "has-users":
            sys.exit(0 if security.has_users() else 1)
        elif a.cmd == "export-openapi":
            from .app import create_app
            spec = create_app().openapi()
            os.makedirs(os.path.dirname(a.path) or ".", exist_ok=True)
            with open(a.path, "w", encoding="utf-8") as f:
                json.dump(spec, f, indent=2)
            print(f"[ok] OpenAPI specification written to {a.path} ({len(spec['paths'])} paths)")
    except (ValueError, KeyError) as e:
        sys.exit(f"[error] {e}")


if __name__ == "__main__":
    main()
