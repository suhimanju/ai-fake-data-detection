# Getting a dataset from Kaggle

The app can download a dataset from [kaggle.com](https://www.kaggle.com) and add it to one of its own datasets, the same way
an import from a folder works: the files are copied in, sorted into **real / AI**, and you can choose a **Full import** or a
**Partial import** (some files per class).

Nothing extra to install: the app talks to Kaggle's web API itself.

## 1. One-time set-up (about 3 minutes)

1. Sign in at kaggle.com (free account). Open **your profile picture → Settings → API**.
2. Create a token (**Create New Token**). Kaggle shows it once. Copy it.
   - A new-style token looks like `KGAT_…` → use it as **`KAGGLE_API_TOKEN`**.
   - The older `kaggle.json` file has a `username` and a `key` → use **`KAGGLE_USERNAME`** and **`KAGGLE_KEY`**.
3. Give it to the app **only as an environment variable**. The app never writes it to a file, the database or the log, and
   never shows it (the API only says "found / not found").

**Windows (PowerShell), for this window only:**

```powershell
$env:KAGGLE_API_TOKEN = "KGAT_paste_the_token_here"
scripts\start_app.ps1
```

To keep it for every start: `setx KAGGLE_API_TOKEN "KGAT_…"`, then open a new PowerShell window.

**Mac / Linux:**

```bash
export KAGGLE_API_TOKEN="KGAT_paste_the_token_here"
./scripts/start_app.sh
```

**Docker:** add the line to the `.env` file (it is private and never put in the image), then `docker compose up -d`:

```
KAGGLE_API_TOKEN=KGAT_paste_the_token_here
# or:  KAGGLE_USERNAME=your-name   and   KAGGLE_KEY=0123456789abcdef
```

The app also understands the standard `~/.kaggle/kaggle.json` (or `access_token`) that the official `kaggle` tool creates.
`KAGGLE_CONFIG_DIR` changes that folder.

## 2. Accept the dataset's terms once

Many datasets, and every competition, need you to accept the rules **once on the Kaggle website** while signed in
(open the dataset page and click *Download* or *Join*). Without that Kaggle answers "403" and the app says so.
Also read the dataset's **licence**: the app shows it before you download, but it is your responsibility to use the data within it.

### One central place for the sign-in (same idea as the Hugging Face token)

| What | Where |
|---|---|
| The secret | an **environment variable** on the computer that runs the app: `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` + `KAGGLE_KEY`) |
| The names of those variables | `configs/data_access.json` (names only, never a secret; change them only if your company uses other names) |
| Who reads it | one function, `aivd/kaggle.py → credentials()`. Every Kaggle request (check, download, test) is signed with it, on every page |
| What you can see | **Settings → Data access** shows *set / not set*, where it comes from and a masked form (`KGA…a1b2`). **Test the sign-in** asks Kaggle one small question |
| What is never done | the token is never saved by the app, returned by the API, put in the database, the job log or the reports |

Set it, **restart the app**, open **Settings → Data access** and press **Test the sign-in**.

## 3. Download from the app

The same *Or download a dataset from Kaggle* box (administrators only) is on every page where data can be added:

| Page | Where |
|---|---|
| **Datasets** (list) | **Download from Kaggle**: names a new dataset and tags it train or test |
| **Datasets** → a dataset | **Add data** → *Or download a dataset from Kaggle* |
| **Train** | step 2 → *Add or upload training files* → *Or download a dataset from Kaggle* |
| **Test** | step 2 → *Upload files, ZIPs or a folder to test* → *Or download a dataset from Kaggle* |
| **Projects** → a project | **Add files to check** → *Other ways* → *Or download a dataset from Kaggle* (the files go into the project; they are not sorted) |

Each box first says whether the server has a Kaggle sign-in. If not, it names the variable to set.

1. Type the dataset as `owner/name` (for example `zillow/zecon`), or paste the address of its Kaggle page
   (`https://www.kaggle.com/datasets/owner/name`). For a competition type `competition:name`.
2. **Check** shows the title, size and licence. Nothing is downloaded yet.
3. **Download** → choose **Full import** or **Partial import** (files per class, picked at random, the same every time).
4. The job shows in **Jobs** as *Kaggle download*: *asking Kaggle → downloading → unpacking → sorting*. A stopped download
   continues where it stopped when you start it again. The temporary ZIP (in `data/downloads/`) is removed at the end.
5. The new files appear in the dataset, sorted. Labels come from folder names (`real/`, `fake/`), a labels CSV or the file names,
   like any other import. If a dataset has no labels the files are *unlabelled* and you tag them in the Datasets page.

The whole ZIP is always downloaded (Kaggle sends one file); *Partial* only limits what is **added** to the dataset.
Make sure the computer has about **2.5×** the download size free (ZIP + unpacked copy + the dataset copy).

## 4. From the command line

```
python -m tools.kaggle_import --ref zillow/zecon --dataset my-dataset
python -m tools.kaggle_import --ref https://www.kaggle.com/datasets/owner/name --dataset my-dataset --max-per-class 500
```

## 5. API

| Method | Path | What it does |
|---|---|---|
| GET | `/api/v1/datasets/kaggle/status` | Is a sign-in set up? (never shows the key) — admin |
| POST | `/api/v1/datasets/kaggle/check` `{"ref": "owner/name"}` | Title, size, licence — admin |
| POST | `/api/v1/datasets/{id}/kaggle` `{"ref": "...", "all_files": true}` or `{"ref": "...", "max_per_class": 200}` | Start the download job — admin |

## 6. If it does not work

| Message | What to do |
|---|---|
| *No Kaggle sign-in found* | Set the environment variable (step 1) **in the same window/service that starts the app**, then restart the app. |
| *Kaggle refused the request (HTTP 401)* | The token is wrong, expired or was revoked. Create a new one. |
| *… (HTTP 403)* | Accept the dataset's terms on kaggle.com (step 2). |
| *Kaggle has no dataset …* (404) | Check the spelling; the dataset must be public or shared with you. |
| *Could not reach Kaggle* | No internet, or a **company proxy / security policy blocks kaggle.com**. Ask IT to allow `www.kaggle.com` and `storage.googleapis.com`. **Do not work around the policy** (VPN tricks, copying the token to another computer): agree it with IT. If downloads are not allowed, download the ZIP on an approved computer and use *Import from a path*. |
| *Kaggle did not send a ZIP file* | Usually the terms were not accepted. Same fix as 403. |

Test it from your own computer without the app: `python scripts/verify_kaggle.py --ref owner/name` (add `--download` to download).
See also [VERIFICATION.md](VERIFICATION.md).

## 7. Security notes

- The token is read from the environment only. It is sent only to kaggle.com, is not stored by the app and is not written to the
  job log, the audit log or the database.
- Only administrators can start a download. Only `kaggle.com` addresses are accepted. Files in the ZIP that would be written outside
  the temporary folder are skipped.
- Videos and other data you download stay private on your own server.
