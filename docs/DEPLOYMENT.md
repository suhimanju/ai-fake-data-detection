# Build and deployment guide

Three ways to run the app, from simplest to most production-like. All of them run the same code.

| | A. Laptop (local) | B. Docker (one computer) | C. Server deployment |
|---|---|---|---|
| For | the hackathon, testing | a clean, repeatable install | a team, several users |
| Install | `scripts/setup_app` | `scripts/docker_setup` | Docker Compose profile `full`, or your platform |
| Database | TinyDB file | TinyDB file in a volume | MongoDB |
| Files | local folders | Docker volumes | S3-compatible storage (MinIO, AWS S3...) |
| Address | http://localhost:8000 | http://localhost:8000 | https://your-domain behind a reverse proxy |

---

## A. Laptop (Windows, macOS, Linux)

Needs: Python 3.10-3.14 (the script installs it on Windows with winget if missing), ~8 GB free disk,
internet for the first install.

```powershell
# Windows (PowerShell, in the project folder)
powershell -ExecutionPolicy Bypass -File .\scripts\setup_app.ps1          # add -DownloadModels to fetch CLIP now
powershell -ExecutionPolicy Bypass -File .\scripts\start_app.ps1          # later starts
```
```bash
# macOS / Linux / WSL
chmod +x scripts/*.sh
./scripts/setup_app.sh                                                     # add --download-models to fetch CLIP now
./scripts/start_app.sh                                                     # later starts
```
The setup checks what is installed, installs only what is missing (Python, `.venv`, libraries),
checks that Windows lets the library files run, asks for the admin password and opens the app.
Manual equivalent:
```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt          # Windows: .venv\Scripts\python.exe
.venv/bin/python tools/check_setup.py
.venv/bin/python -m server.manage create-admin
.venv/bin/python -m server                                   # http://localhost:8000
```

## B. Docker on one computer

Needs: Docker Desktop (Windows/macOS) or Docker Engine + Compose (Linux), ~10 GB free disk.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\docker_setup.ps1        # Windows
```
```bash
./scripts/docker_setup.sh                                                   # macOS / Linux
```
The script checks Docker, writes `.env` from `.env.example` (asking for the admin password), builds
the image (5-15 minutes the first time), starts it and opens http://localhost:8000.

Manual equivalent:
```bash
cp .env.example .env          # then edit AIVD_ADMIN_PASSWORD
docker compose up -d --build
docker compose logs -f app    # watch the start; Ctrl+C stops watching, not the app
```
Everyday commands: `docker compose stop` / `start` / `restart app` / `down` (keeps the data volumes)
/ `down -v` (**deletes** all data). Update after a code change: `docker compose up -d --build`.

**Data inside Docker.** Data lives in named volumes (`aivd_data`, `aivd_models`, `aivd_outputs`...).
Upload through the browser, or put files in the project's `imports/` folder (or set
`AIVD_IMPORTS_DIR` in `.env` to any folder) and use *Path on this computer* with `/imports/...`.
Copy files out: `docker compose cp app:/app/outputs/reports ./reports_backup`.

**Pretrained models in Docker.** If the download needs a token put `HF_TOKEN=hf_...` in `.env` (or use Settings → Model access: the token is kept in the `aivd_secrets` volume). Set `AIVD_DOWNLOAD_MODELS=1` in `.env` to download CLIP on the
first start, or use the Models page. They are kept in the `aivd_model_store` volume.

## Which database? (new in 3.5.5)
| Situation | Use |
|---|---|
| One person, one laptop, a few thousand records | **TinyDB** (default when you run the scripts; nothing to install) |
| Docker (`docker compose up -d --build`) | **MongoDB** (started automatically in its own container, data in the `aivd_mongo` volume) |
| Several people, long job history, audit log kept for months, a server | **MongoDB**, on the server or a managed service |

TinyDB keeps the whole database in memory and rewrites one JSON file, which is fine for thousands of records and
slows down gradually beyond about 30,000. How big your *datasets* are does not matter for either database: the
database stores only the small dataset records, the images and videos stay on disk (or in S3), and the file counts
shown in lists are remembered in the dataset record instead of being counted again on every page load.
Run MongoDB locally without Docker: install MongoDB Community, then set `AIVD_DB_BACKEND=mongodb` and
`AIVD_MONGODB_URL=mongodb://localhost:27017` (environment variables or `configs/server.json`).
Minimum for the server: 4 CPU cores, 8 GB RAM (16 GB for training with the large CLIP model), SSD disk with room for your data
(raw copy + sorted copy, so about 2.2 times the size of the data), Docker 24+ or Python 3.11+.

## C. Server deployment (team use)

1. **Full stack with Docker Compose** (app + MongoDB + MinIO object storage):
   ```bash
   ./scripts/docker_setup.sh --full          # or: docker compose --profile full up -d --build
   ```
   This switches on in `.env`: `AIVD_DB_BACKEND=mongodb`, `AIVD_MONGODB_URL=mongodb://mongodb:27017`,
   `AIVD_STORAGE_BACKEND=s3`, `AIVD_S3_ENDPOINT_URL=http://minio:9000`, bucket and keys.
   Change `AWS_SECRET_ACCESS_KEY` before the first start. MinIO's console: http://localhost:9001.
2. **Managed services instead**: point `AIVD_MONGODB_URL` at MongoDB Atlas (or any MongoDB 5+),
   and the S3 settings at AWS S3 / Wasabi / Cloudflare R2 (`AIVD_S3_ENDPOINT_URL` empty for AWS).
   Give the access key only the rights it needs on that one bucket.
3. **HTTPS and the network.** Keep the container on `127.0.0.1` and put a reverse proxy in front
   (Caddy, nginx, Traefik, a cloud load balancer) that terminates HTTPS and forwards to port 8000.
   Allow uploads of 20 GB in the proxy (nginx: `client_max_body_size 64m` is enough, because uploads
   come in 32 MB chunks) and raise its read timeout to 300 s. Set `AIVD_PUBLIC_URL=https://your-domain`.
   Example Caddyfile: `aivd.example.org { reverse_proxy 127.0.0.1:8000 }`.
4. **Google sign-in** (optional; step by step with troubleshooting in [AUTHENTICATION.md](AUTHENTICATION.md)): Google Cloud Console → APIs & Services → Credentials → *Create
   OAuth client ID* → *Web application*; authorised redirect URI:
   `https://your-domain/api/v1/auth/oidc/google/callback` (locally `http://localhost:8000/api/v1/auth/oidc/google/callback`).
   Then set `AIVD_GOOGLE_ENABLED=true`, `AIVD_GOOGLE_CLIENT_ID=...`, `AIVD_GOOGLE_CLIENT_SECRET=...`
   (in `.env` or the environment), and optionally `allowed_domains` / `admin_emails` in
   `configs/server.json`. Restart the app; the sign-in page shows *Sign in with Google*.
5. **Registration**: `AIVD_ALLOW_REGISTRATION=false` for closed installations; admins then create
   accounts on *Users & system*.
6. **Workers and scale.** With TinyDB run a single server process (the default). With MongoDB you can
   run more app containers behind the proxy, but heavy jobs run on the container that received them;
   for heavy use give that container more CPU/RAM (or a GPU: install the CUDA build of PyTorch).
7. **Backups.** MongoDB: `mongodump`; TinyDB: copy `server_data/aivd_db.json`; files: the bucket
   (versioning on) or the volumes. Keep `server_data/secret.key` - without it every login token is
   invalid (users just log in again).

## Environment variables

| Variable | Meaning (default) |
|---|---|
| `AIVD_HOST`, `AIVD_PORT` | address and port the server listens on (`127.0.0.1`, `8000`) |
| `AIVD_PUBLIC_URL` | external https address, for Google sign-in behind a proxy |
| `AIVD_DATA_DIR` | folder for the database file, job logs, keys (`server_data`) |
| `AIVD_DB_BACKEND` | `tinydb` or `mongodb`; `AIVD_TINYDB_FILE`, `AIVD_MONGODB_URL`, `AIVD_MONGODB_DATABASE` |
| `AIVD_STORAGE_BACKEND` | `local` or `s3`; `AIVD_S3_BUCKET`, `AIVD_S3_PREFIX`, `AIVD_S3_REGION`, `AIVD_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` |
| `AIVD_MAX_UPLOAD_GB` | largest single upload (20) |
| `AIVD_ALLOW_REGISTRATION` | self-registration on/off (true) |
| `AIVD_GOOGLE_ENABLED`, `AIVD_GOOGLE_CLIENT_ID`, `AIVD_GOOGLE_CLIENT_SECRET` | Google sign-in |
| `AIVD_ADMIN_USER`, `AIVD_ADMIN_PASSWORD` | first admin created by `create-admin` / the container (only if no account exists) |
| `AIVD_DOWNLOAD_MODELS` | Docker: download the default model on the first start (0) |
| `HF_HOME` | Hugging Face cache folder |
| `AIVD_VERBOSE` | 1 = show library warnings normally hidden |
| `HF_TOKEN` (and any name you set in `configs/model_access.json`) | Hugging Face access token for model downloads - see AUTHENTICATION.md |
| `AIVD_OFFLINE_TEST` | **tests only**: random model weights, fake downloads |

## Building and checking a release

```bash
python -m pip install -r requirements-dev.txt
AIVD_OFFLINE_TEST=1 python -m pytest tests -q          # API end-to-end tests (TinyDB + local storage)
AIVD_OFFLINE_TEST=1 AIVD_DB_BACKEND=mongodb AIVD_MONGODB_URL=mongomock:// \
  AIVD_STORAGE_BACKEND=s3 AIVD_TEST_MOTO=1 python -m pytest tests -q   # same tests on MongoDB + S3 (simulated)
python tools/make_api_docs.py                         # refresh docs/openapi.json and the Postman collection
docker compose build                                  # container image
```
Run the tests on a **copy** of the project: they write data, models and users.


## Scaling to many users (version 3.3)

* **One computer, several people:** jobs run in three lanes that do not block each other: `training_jobs` (training), `prediction_jobs` (predictions) and `light_jobs` (sorting, imports, downloads, exports) in `configs/server.json → scaling`. Each is a number or `"auto"` (chosen from the CPU cores: on an 8-core laptop 1 training, 2 predictions and 4 light jobs at once). Running jobs share the CPU: each gets cores ÷ (training + prediction jobs) threads. Raise `training_jobs` only if the machine has the memory.
* **Several copies of the app:** use MongoDB and S3 (`database.backend = mongodb`, `storage.backend = s3`), give every copy the same `AIVD_SECRET_KEY`, a different `AIVD_NODE_ID`, and put nginx in front: `docker compose --profile scale up -d --build` starts two app copies, MongoDB, MinIO and nginx (`deploy/nginx.conf`; open http://localhost:8080). Sessions, users, lockouts, audit log and jobs live in the database, so any copy can answer any request. Set `AIVD_TRUST_PROXY=1` behind a proxy so addresses in the audit log are the real ones. Add TLS at the proxy.
* **More API processes on one server:** `scaling.api_workers` (MongoDB only; TinyDB is a single file and allows one process).
* **A job runs on the copy that started it.** If that copy restarts, only its own unfinished jobs are marked failed.
* **Honest limits:** the rate limiter and a 3-second user cache are per copy (a determined caller can get N times the limit with N copies; nginx adds a shared login limit); training is CPU/GPU bound, so more copies help more people at once, not one training faster. This was tested with automated tests on TinyDB+local and MongoDB(mock)+S3(mock); the Docker build and the multi-copy compose profile were not run in the build environment.

### Models are ready when the app starts (version 3.3)

The three free lecture models (CLIP ViT-B/32 for video and images, wav2vec 2.0 base for audio, GPT-2 for text; about 1.5 GB in total) are downloaded in three places, so training works at once:

1. **During setup:** `setup_app.ps1` / `setup_app.sh` / `docker_setup.sh` download them by default (add `-SkipModels` / `--skip-models` to skip).
2. **When the server starts:** anything still missing is fetched in the background (a job on the Jobs page); a failed try, for example without internet, is retried at the next start after 15 minutes.
3. **At first use:** training or predicting downloads a missing model itself.

Internet access to huggingface.co is needed once. Behind a company proxy or firewall, ask IT to allow it, or copy the model folders into `model_store/` (Pretrained models page -> Import). Nothing is downloaded in the automated tests.

### Predictions on large datasets

* Files are measured by several workers at once: `AIVD_PREDICT_WORKERS` (a number; default automatic = about half the CPU cores, at most 4, and 1 for small runs). Scores are identical to a one-at-a-time run and stay in file order.
* The job log prints every file up to 200 files, then every 25th (every 100th above 5,000), plus every file that could not be scored.
* The Word report gives detailed evidence for the most suspicious `detail_items_max` files (50); only the top `heatmap_files` (20) of them also get occlusion heatmaps; `predictions.csv` and the app's table list every file.
* The app pages through a run's results (`/predictions/{id}/items`) and keeps the parsed table in memory while it does not change; `GET /predictions/{id}` returns at most 500 rows (`n_rows` is the total).

## Environment variables added in 3.5

| Variable | Meaning | Default |
|---|---|---|
| `AIVD_TRAIN_WORKERS` | files measured at the same time during training | half the CPU cores, at most 4 |
| `AIVD_PREDICT_WORKERS` | same, for prediction runs (also used by training when the line above is not set) | half the CPU cores, at most 4 |

Both are per server process. For several servers, give each its own share of the cores. Feature caches live in the model folder of each server (`models/<type>/feature_cache`); with several servers on shared storage, train on one server at a time.

## Which speed-ups apply where (local, Docker, server)

| Improvement | Laptop (no Docker, TinyDB) | Docker (MongoDB) | Several servers |
|---|---|---|---|
| Remembered dataset file counts (pages open fast with 100,000 files) | yes | yes | yes (per server) |
| Separate, larger upload rate limit; retry on 429 | yes | yes | yes (per server) |
| Faster TinyDB lookups | yes | not used | not used |
| MongoDB database | optional (`AIVD_DB_BACKEND=mongodb`) | default | required |
| Sortable, resizable tables; split browser code | yes | yes | yes |
| Evidence snapshots: one SHAP call, parallel pictures, cache | yes | yes | yes (cache is per server) |
| Archives (zip, tar, tar.gz ...) unpacked in any depth | yes | yes | yes |
| Kaggle download | yes (token in the environment) | yes (token in `.env`) | yes |

Everything in the first column needs no setup; just start the app as usual (`scripts/start_app.ps1` or `.sh`).


## Kaggle sign-in on a server
Put `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` and `KAGGLE_KEY`) in the environment, exactly like `HF_TOKEN`: in Docker in the private `.env` file (`docker-compose.yml` passes it on with `env_file`), on a Linux server in the service's environment file or a secret manager. Never in the image, in git or in `configs/`. Check it in **Settings → Data access**.
