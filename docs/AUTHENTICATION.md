# Authentication guide

There are **two different sign-ins** in this app. People often mix them up, so read this first.

| | What it is for | Who uses it | Where you set it up |
|---|---|---|---|
| **A. Signing in to the app** | Who may open the web app, the API and the command-line client | You and your team | [Section 1](#1-signing-in-to-the-app) (password, registration, Google sign-in, API token) |
| **B2. Data access (Kaggle)** | How the app downloads datasets from kaggle.com | The server | Environment variable `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` + `KAGGLE_KEY`); names in `configs/data_access.json`; see `docs/KAGGLE.md` |
| **B. Model access** | How the app downloads the pretrained models (CLIP, wav2vec 2.0, GPT-2) from Hugging Face | The server, not a person | [Section 2](#2-model-access-downloading-pretrained-models) (token in an environment variable, in the app, or in a config file) |

If a model download says **"unauthenticated"**, **401**, **403** or **rate limit**, you need **B**. It has
nothing to do with your app password or with Google sign-in.

---

## 1. Signing in to the app

### 1.1 Username and password

* The first admin is created by the setup script (it asks for the password) or by
  `python -m server.manage create-admin` (set `AIVD_ADMIN_USER` / `AIVD_ADMIN_PASSWORD` to skip the questions).
* Passwords are stored only as salted PBKDF2-SHA256 hashes (310,000 rounds). A password needs 8+ characters.
* After `login_attempts_before_lockout` wrong passwords (default 5) the account waits `lockout_minutes` (default 5).
* A login gives a **token** that is valid for `token_hours` (default 8). All of these are in `configs/server.json`.

### 1.2 Roles

| Role | Can do |
|---|---|
| **analyst** | Analyse files, test datasets, make projects and reports, create and manage their own datasets |
| **admin** | Everything: train, manage all datasets, pretrained models, model access, users, settings |

### 1.3 Self-registration

Switched on by default: the sign-in page shows **Create one**. New accounts become *analyst*
(`auth.registration_role`). To close registration set `AIVD_ALLOW_REGISTRATION=false` (or
`auth.allow_registration: false` in `configs/server.json`); an admin then creates accounts under
**Users and system**. An admin can change a role at any time.

### 1.4 Sign in with Google

Optional. It uses the standard OpenID Connect flow: the app never sees the Google password.

**Step by step**

1. Open <https://console.cloud.google.com/> and create (or pick) a project.
2. *APIs & Services → OAuth consent screen*: choose **External** (or **Internal** for a Google Workspace
   organisation), fill in the app name and your e-mail, and add the scopes `openid`, `email`, `profile`.
   While the app is in *Testing*, add your Google accounts under **Test users**.
3. *APIs & Services → Credentials → Create credentials → OAuth client ID → Web application*.
4. Under **Authorised redirect URIs** add exactly:
   * on your own computer: `http://localhost:8000/api/v1/auth/oidc/google/callback`
   * on a server: `https://your-domain/api/v1/auth/oidc/google/callback` (and set `AIVD_PUBLIC_URL=https://your-domain`)
5. Copy the **Client ID** and **Client secret**.
6. Give them to the app. The secret goes in an **environment variable**, never in a file:

   | Windows (PowerShell, for this window) | macOS / Linux | Docker (`.env` file) |
   |---|---|---|
   | `$env:AIVD_GOOGLE_ENABLED="true"` | `export AIVD_GOOGLE_ENABLED=true` | `AIVD_GOOGLE_ENABLED=true` |
   | `$env:AIVD_GOOGLE_CLIENT_ID="...apps.googleusercontent.com"` | `export AIVD_GOOGLE_CLIENT_ID=...` | `AIVD_GOOGLE_CLIENT_ID=...` |
   | `$env:AIVD_GOOGLE_CLIENT_SECRET="..."` | `export AIVD_GOOGLE_CLIENT_SECRET=...` | `AIVD_GOOGLE_CLIENT_SECRET=...` |

   (To make it permanent on Windows use *System properties → Environment variables*.)
7. Restart the app. The sign-in page shows **Sign in with Google**.

**Options** (`configs/server.json` → `auth.oidc.google`):

* `allowed_domains`: for example `["mycollege.edu"]` limits sign-in to that e-mail domain (empty = any Google account).
* `admin_emails`: these addresses get the *admin* role. Everyone else becomes an *analyst*.
* If **no account exists yet**, the first Google user becomes admin. Create the admin account first
  (setup script) if you do not want that.
* A Google user is matched by e-mail; no password is stored for them. If registration is closed, only e-mails that already have an account (or are in `admin_emails`) can sign in.

**If it does not work**

| Message | Cause | Fix |
|---|---|---|
| Google error `redirect_uri_mismatch` | The redirect URI in Google differs from the one the app uses | Copy it exactly (http vs https, port, no trailing slash). Behind a proxy set `AIVD_PUBLIC_URL` |
| `access_denied` / "app not verified" | Consent screen is in *Testing* and your account is not a test user | Add the account under *Test users* |
| "only accounts from ... may sign in" | `allowed_domains` does not include the e-mail domain | Change `allowed_domains` |
| "no account exists for this e-mail" | Registration is closed and the e-mail has no account | An admin creates the account, or add the address to `admin_emails` |
| No Google button | Not enabled, or the client id is empty | Check the three variables and restart |

### 1.5 Using the API and the command-line client

* `POST /api/v1/auth/login` with `{"username","password"}` returns `access_token`. Send it as
  `Authorization: Bearer <token>` on every call. Interactive documentation: `/docs`.
* `python client/aivd_client.py login --user admin` asks for the password and keeps the token in
  `~/.aivd_token` (readable by you only). Or set `AIVD_TOKEN`.
* **Settings → Use the API** in the web app shows your current token and ready-to-copy examples.
* Treat a token like a password: it works until it expires.

---

## 2. Model access (downloading pretrained models)

The app uses small pretrained models as a second opinion next to its own forensic measurements:
**CLIP** (video, image), **wav2vec 2.0** (audio), **GPT-2** (text). They are downloaded once from
Hugging Face and then kept in `model_store/` for offline use.

Hugging Face can refuse or limit anonymous downloads (a corporate or college network, many downloads
from one address, or a "gated" model). The fix is a free **access token**.

### 2.1 Get a token (2 minutes)

1. Create a free account at <https://huggingface.co/join>.
2. Open <https://huggingface.co/settings/tokens> → **Create new token** → type **Read** → copy it (`hf_...`).
3. If a model is **gated**, open its page once while signed in and accept the licence.

### 2.2 Tell the app the token: three ways

The app looks in this order and **uses the first token it finds** (so an environment variable wins):

| Order | Where | Best for | How |
|---|---|---|---|
| 1 | **Environment variable** | Servers, Docker, shared machines | `HF_TOKEN=hf_...` (Windows: `$env:HF_TOKEN="hf_..."`; Docker: in `.env`) |
| 2 | **The app: Settings → Model access** | Most people | Paste the token, press **Save**, then **Test**. Saved in `secrets/model_tokens.json` on the server computer (owner-only permissions on macOS/Linux, never in `configs/`, never returned by the API; only a masked form such as `hf_…ab12` is shown) |
| 3 | **Config file** `configs/model_access.json` | A personal laptop where you want a file | Put the token in `"token"`. It is plain text: **do not share or commit this file** |

You can use a **different token per type of data** (video, image, audio, text) or per model:

```jsonc
// configs/model_access.json  (the file has comments explaining every field)
{
  "endpoint": "",                    // a Hugging Face mirror, e.g. https://hf-mirror.example.com
  "proxy": "",                       // e.g. http://proxy.mycollege.edu:8080
  "timeout_seconds": 30,             // a download that cannot connect stops after this long instead of hanging
  "default":      { "token_env": "HF_TOKEN",       "token": "" },
  "by_data_type": {
    "video": { "token_env": "HF_TOKEN_VIDEO", "token": "" },
    "audio": { "token_env": "",               "token": "" }
  },
  "by_model": { "clip-vit-base-patch32": { "token_env": "", "token": "" } }
}
```

The most specific entry wins: **model → data type → default**. In the web app the **Settings → Model access**
table has one row per kind of data; leave a row empty to use the default.

### 2.3 Check that it works

* **Settings → Model access → Test**: shows who you are signed in as and (if you pick a model) whether that
  model can be reached. Errors come with a plain explanation and a fix.
* **Train** page: the line under *Pretrained model* says whether a token is set; the **pre-flight check**
  repeats the warning before you start.
* Command line: `python client/aivd_client.py model-test --model clip-vit-base-patch32`.

### 2.4 What the messages mean

| You see | Meaning | Do this |
|---|---|---|
| `unauthenticated` / `401` | No token, or an invalid or expired one | Add a token (2.2). Create a new token if it was revoked |
| `403` / "gated" / "access to this model is restricted" | The model needs a licence | Open the model page on huggingface.co while signed in and accept it |
| `429` / "rate limit" | Too many anonymous downloads | Add a token |
| "cannot connect" / time-out | No internet, a firewall or proxy | Set `proxy` or `endpoint`; or download the model on another computer and use **Pretrained models → Import a folder** |
| `404` | Wrong model id | Check the id on the Pretrained models page |

> **Company or college network:** if downloads are blocked, ask your IT team to allow `huggingface.co`
> or to give you a proxy or mirror address. Do not try to get around their policy. Importing a model folder
> copied from another computer is always allowed, because no download is involved.

### 2.5 Safety rules the app follows

* Tokens are **never** returned by the API, written to logs or put in reports. The UI and API only show whether one is set, where it
  comes from, and a masked form.
* A token saved in the app lives in `secrets/model_tokens.json`; the folder is excluded from Git and from the Docker image
  (`.gitignore`, `.dockerignore`), and in Docker it is a separate volume.
* Prefer an environment variable on any shared computer or server.

---

## 3. Quick reference

| I want to... | Do this |
|---|---|
| Let teammates create their own accounts | Nothing: it is on. Close it with `AIVD_ALLOW_REGISTRATION=false` |
| Let only my college sign in with Google | `allowed_domains: ["mycollege.edu"]` |
| Fix "unauthenticated" when downloading a model | Section 2.2, then **Test** in Settings |
| Use a different token for audio models | **Settings → Model access → Audio models** row |
| Keep tokens out of files | Use environment variables (`HF_TOKEN`, `AIVD_GOOGLE_CLIENT_SECRET`) |
| Rotate a leaked token | Revoke it on huggingface.co, create a new one, save it again |


## 4. Users, roles, sessions and the audit log (version 3.3)

**Roles.** `admin`: everything (users, training, models, settings, audit log). `analyst`: analyse files, predict, projects, reports, own datasets. `viewer`: read only (results, predictions, reports); every change is refused by the server, and the app hides the buttons. Change a role under *Users and system*; it takes effect within seconds.

**Sessions.** Every sign-in creates a session stored in the database. A token names its session, so *Sign out* ends it at once on the server (not just in the browser). A session also ends after `session_idle_minutes` without use (default 60) and after `token_hours` in total. Each person has at most `max_sessions_per_user` sessions (the oldest ends first). *Settings -> Where you are signed in* lists them; you can end one or sign out everywhere else. Changing a password ends all other sessions. Disabling or deleting a user ends theirs.

**Passwords.** At least `min_password_length` (10) characters, not a common password, not containing the user name. An account made by an admin, or whose password an admin reset, must choose its own password at the next sign-in (the app asks first). After 5 wrong passwords the account is locked for 5 minutes; an admin can unlock it earlier. Unknown user names take as long as known ones, so the answer does not reveal who exists.

**Google sign-in.** The browser receives a one-time code (valid 60 s, used once), never the token itself, and the app trades it for a session.

**Audit log.** *Users and system -> Audit log* (and `GET /api/v1/audit`) shows sign-ins, failed sign-ins, role and account changes, and every request that changes something: who, when, from which address, and whether it worked. Passwords, tokens and file contents are never written. Entries are removed after `audit_retention_days` (365).

**Secrets.** Put the signing key in the environment variable `AIVD_SECRET_KEY` (32+ characters, the same on every copy of the app). Without it a random key is made in `server_data/secret.key`. Google and cloud secrets are environment variables only.

**Protections in the server.** Rate limits per address (login and API), security headers (content security policy, frame, referrer, permissions, `no-store` on the API, HSTS over https), a request id on every response, and a generic error message that never shows internal details. Settings: `configs/server.json -> security`.


## Kaggle (dataset downloads) in one paragraph
Same rule as the Hugging Face token: **the secret is an environment variable**, read by one function (`aivd/kaggle.py`) for every Kaggle request. `configs/data_access.json` only holds the *names* of the variables. **Settings → Data access** shows whether it is set and where from (masked), and tests it. The token is never saved by the app, returned by the API or written to a log. If your company blocks kaggle.com, ask IT; do not work around it. Steps: `docs/KAGGLE.md`.
