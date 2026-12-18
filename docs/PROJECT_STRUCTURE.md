# Project structure

What each folder and file is for. Folders marked *(made by the app)* are created at run time and are never
committed or zipped.

```
AI_Fake_Data_Detection_App_Team_Phoenix/
├── scripts/      setup_app, start_app, docker_setup  (.ps1 Windows, .sh Mac/Linux)
├── server/       the REST API and background jobs
├── aivd/         the detection engine (library)
├── tools/        command-line tools the server runs as jobs
├── webui/        the browser app (no build step)
├── client/       command-line client
├── configs/      every setting, as JSON
├── docs/         documentation, diagram, API spec
├── deploy/       nginx + container entry point
├── tests/        automated tests
└── data/ model_store/ models/ outputs/ workspace/ server_data/ secrets/   (made by the app)
```

## server/ — the API

| File | What it does |
|---|---|
| `app.py` | Builds the FastAPI app, adds security headers, gzip, rate limits, serves `webui/` |
| `routers/` | One file per endpoint group: `auth`, `users`, `datasets`, `uploads`, `models`, `training`, `detectors`, `predictions`, `analyses`, `reports`, `projects`, `assets`, `jobs`, `system` |
| `security.py` | Password hashing, tokens, roles (admin / analyst / viewer), sessions, lockout, Google sign-in |
| `audit.py`, `ratelimit.py` | Who did what (no passwords or tokens logged); request limits |
| `jobs.py` | Runs heavy work as separate processes: queues, progress, cancel, recovery after a restart |
| `db.py` | Documents in TinyDB (laptop, cached in memory) or MongoDB (several servers) |
| `storage.py` | Files on local folders or S3 |
| `datasets.py`, `projects.py`, `reports.py` | Dataset, project and report services |
| `schemas.py`, `config.py`, `util.py` | Request/response shapes, settings loader, helpers |
| `manage.py` | Admin commands (create user, reset password) — run with the server stopped |

## aivd/ — the detection engine

| File | What it does |
|---|---|
| `organize.py` | Unpacks ZIPs in parallel, picks files before extracting, labels, de-duplicates, sorts |
| `inspect_data.py`, `media_io.py` | Reads video / image / audio / text files safely |
| `features/` | One plug-in per measurement (appearance, frequency, noise, temporal, metadata, CLIP, wav2vec, GPT-2 …). Add a file here to add a measurement (see EXTENDING.md) |
| `model_registry.py` | Pretrained models: check for a local copy first, repair, copy from cache, download only if missing |
| `model_auth.py` | Hugging Face token handling and plain-language download errors |
| `detector.py`, `models.py` | The trained detector: two branches, fusion, verdict |
| `evaluation.py` | Cross-validation, ROC, confusion matrix, leakage audit |
| `analysis.py` | Evidence for one file: SHAP, frame scores, heatmaps, top-3 frames |
| `report.py`, `render.py`, `exporters.py` | One report built once, rendered to Word, PDF, PowerPoint, Excel, CSV |
| `preflight.py` | The "Check before training" list |
| `config.py`, `compat.py` | Settings; workarounds for locked-down Windows laptops |

## tools/ — what a job runs

`organize_data`, `train`, `predict`, `export_report`, `robustness_check`, `model_tool`, `import_data` are the
steps behind the buttons. `check_setup`, `check_requirements`, `check_submission` are health checks; `make_submission` builds the hackathon ZIP (README.txt, predictions.csv, no videos or secrets); `aivd/grouping.py` puts files of one source in one validation group.
`make_api_docs` rebuilds `docs/openapi.json`.

## webui/ — the browser app

Plain scripts, no build step; `index.html` lists them in load order.

| Folder | Holds |
|---|---|
| `webui/core/` | `core.js` (API calls, helpers, resumable uploads, job follower), `icons.js`, `tables.js` (sortable, resizable tables for every page), `shell.js` (menu, routing, resizable panes, the `PAGES` list), `main.js` (theme, sign-in, start) |
| `webui/pages/` | one file per page or group: `home`, `jobs`, `data` (shared dataset helpers), `train`, `test`, `analyse`, `projects`, `reports`, `datasets`, `models`, `settings`, `results`, `accounts` (sign-in, users, profile), `assets` |
| `webui/ext/` | your own pages and menu entries (see UI_EXTENDING.md) |
| `webui/style.css`, `tokens.css` | components and design tokens |

## Data folders (made by the app)

| Folder | Holds |
|---|---|
| `data/raw/<dataset>/` | What you uploaded or imported (copies; your originals are never touched) |
| `data/datasets/<id>/sorted/` | Sorted copy: type / real · fake · unlabelled |
| `model_store/` | Local copies of pretrained models (works offline) |
| `models/<type>/` | Trained detector, validation results, charts |
| `outputs/runs/`, `outputs/reports/` | Prediction runs and exported reports |
| `server_data/` | Database file, job logs, signing key |
| `secrets/` | Model tokens saved from Settings (owner-only, git/docker-ignored) |


## Added in v3.4

| Path | What it does |
|---|---|
| `aivd/fastfs.py` | Fast folder sizes, background size cache, small TTL cache |
| `webui/tokens.css` | Colours, fonts and sizes of the UI (change the look here) |
| `webui/fonts/` | Inter and JetBrains Mono, bundled so the UI looks the same offline (OFL licences included) |
| `webui/ext/extensions.js` | Your own pages and menu entries without editing the app (see `docs/UI_EXTENDING.md`) |
| `docs/UI_EXTENDING.md` | How to add a page, an accent colour, a component |


## Added in 3.5.6

| Path | What it does |
|---|---|
| `aivd/kaggle.py` | Kaggle web API client: address parsing, sign-in from the environment, metadata, resumable download |
| `tools/kaggle_import.py` | The job behind *Download from Kaggle* (download, safe unzip, copy, sort) |
| `scripts/verify_mongodb.py`, `verify_model_download.py`, `verify_kaggle.py`, `benchmark_large_dataset.py` | Checks for real MongoDB, Hugging Face, Kaggle and large datasets (docs/VERIFICATION.md) |
| `scripts/verify_docker.ps1`, `verify_docker.sh` | Docker build/start/sign-in/restart check; `-Scale` / `--scale` adds the two-server nginx check |
| `docs/KAGGLE.md`, `docs/VERIFICATION.md` | How to use Kaggle; how to check what needs your computer |
| `aivd/archives.py` | Reads zip, tar, tar.gz, tar.bz2, tar.xz and single .gz/.bz2/.xz safely, by name or first bytes; used for train, test and project data |
| `aivd/evidence.py` | Evidence for reports: batched SHAP, heatmaps, snapshot pictures, parallel workers and cache (see ARCHITECTURE.md) |

- `aivd/fsbrowse.py` - lists folders for the folder picker (Windows, macOS, Linux). `server/routers/fs.py` - `GET /fs/browse`. `webui/core/picker.js` - `attachBrowse()`.
- `configs/data_access.json` - names of the environment variables that hold the Kaggle sign-in (no secrets). `aivd/kaggle.py` - the one place that reads them. `kaggleBox()` in `webui/pages/data.js` - the one Kaggle box used on Datasets, Train, Test and Projects.
