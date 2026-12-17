# Roles and permissions

Every user has one **role**. A role is a named list of **permissions**. The menu, the buttons and the server all follow that list, so people only see and can only do what their job needs.

## Built-in roles

| Role | Can do |
|---|---|
| **admin** | Everything, including users, roles, settings and the audit log. Locked: it cannot be edited or deleted. |
| **analyst** | Datasets (add, edit), Test and Analyse, Projects, Reports, Jobs, Assets, Models (view). No Train, Settings or user management. |
| **viewer** | Read-only: Dashboard, Datasets, Models, Results, Reports, Projects, Jobs. Action buttons are hidden. |

Analyst and viewer can be edited and later reset to their defaults (Users and system → Roles → Reset).

## Custom roles

Open **Users and system → Roles → + New role**. Give it a short name (letters, digits, `-`, `_`), a label, and tick the pages and actions it may use. Use *Start from* to copy an existing role. A role that still has users cannot be deleted: move those users first. Changes apply on the next request, without signing in again.

## Permissions

* Pages: `page.dashboard, datasets, models, train, test, analyse, results, reports, projects, jobs, assets, settings`.
* Actions: `datasets.write, datasets.import, models.manage, train.run, predict.run, reports.write, projects.write, jobs.manage, assets.manage, settings.manage, data.all_owners`.
* Admin only (cannot be granted): `users.manage`, `page.admin`.

The full list is in `configs/roles.json` (`permissions`), also served at `GET /api/v1/users/permissions`.

## How it is enforced

1. **Server (authoritative).** `configs/roles.json → rules` maps every changing API call (POST/PUT/PATCH/DELETE) to a permission. A call that matches no rule needs `users.manage`, so a forgotten route is closed, not open. A test (`tests/test_roles.py`) fails if any route has no rule.
2. **UI.** `webui/core/perms.js` hides menu items and buttons (`UI_RULES`: selector → permission) and shows a "no access" card for a page that is not allowed. This is convenience; the server still checks.

Reading data (GET) stays available to anyone signed in, except where the page itself is hidden.

## Adding a feature later

1. Add a permission to `configs/roles.json → permissions` (if none fits).
2. Add a rule `[methods, regex, permission]` for each new changing route.
3. Add the page or button selector to `webui/core/perms.js` (`PAGE_PERM` / `UI_RULES`).
4. Run `python -m pytest tests/test_roles.py`.

## New users

An admin creates the user with a first password. At first sign-in the user is asked to choose their own password, then the app opens.
