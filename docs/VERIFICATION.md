# Verification: how to check the parts that need your computer

The automated test suite (`python -m pytest -q tests`, 37 tests, about 3 minutes, no internet) checks the app's logic,
API, database layer (TinyDB and MongoDB through a stand-in), S3 storage (through a stand-in), Kaggle import (through a stand-in) and
the browser pages. Some things can only be proven on a real computer with a real network or real services.
This page lists each one, the script that checks it, and how to read the result. Every script prints
`[ok]`, `[SLOW]` or `[FAIL]` lines and ends with `RESULT: PASS` or `FAIL`.

| # | What | Why it needs you | Script | Time |
|---|---|---|---|---|
| 1 | Real Hugging Face model downloads | needs the internet / your proxy | `scripts/verify_model_download.py` | 1–15 min |
| 2 | Docker build and start | needs Docker | `scripts/verify_docker.ps1` / `.sh` | 5–20 min |
| 3 | Several servers behind nginx | needs Docker | `scripts/verify_docker.ps1 -Scale` / `.sh --scale` | +5 min |
| 4 | Google sign-in | needs your Google account | checklist below | 15 min |
| 5 | Real MongoDB speed | needs a real MongoDB | `scripts/verify_mongodb.py` | 1–3 min |
| 6 | Large dataset (100,000 files): pages and training | needs time and disk | `scripts/benchmark_large_dataset.py` | 10 min – hours |
| 7 | Kaggle download | needs a Kaggle account | `scripts/verify_kaggle.py` | 2 min |

> **Company security policy.** If a script says a site is blocked (huggingface.co, kaggle.com, Docker Hub, Google), do **not** work
> around it. Ask IT to allow the site, or use the offline routes (import a model or a ZIP from an approved computer).

Open a terminal in the project folder first. Windows: PowerShell, then `.venv\Scripts\Activate.ps1` (the set-up script made the `.venv`).
Mac/Linux: `source .venv/bin/activate`.

---

## 1. Real Hugging Face downloads

```
python scripts\verify_model_download.py
python scripts\verify_model_download.py --model clip-vit-base-patch32     # the real model, about 600 MB
```

- Step 1 reaches huggingface.co. **FAIL here = network/proxy/policy**, not an app fault.
- Step 2 downloads a tiny test model (about 1 MB) and writes it to disk: proves the downloader, the disk and (if set) `HF_TOKEN`.
- With `--model` the app's own downloader (`tools.model_tool`) fetches the real model into `models/`.
- Then in the app: **Models → the model → Check** should say *downloaded*. Run a training with *Use the downloaded copy*; the log must say
  the model was loaded from `models/` and no internet is needed any more (disconnect the network to prove it).
- Gated models need a token: `$env:HF_TOKEN="hf_..."` (PowerShell) before starting the app, or save it in **Settings → Model access**.

## 2. Docker build and start

Install Docker Desktop and start it. Then:

```
scripts\docker_setup.ps1          # first time: creates .env (asks for the admin password)
scripts\verify_docker.ps1
```

Mac/Linux: `./scripts/docker_setup.sh` then `./scripts/verify_docker.sh`.

It builds the image, starts the app and MongoDB, waits for *healthy*, signs in as the admin from `.env`, confirms the app uses
**MongoDB**, restarts the app and signs in again. All lines `[ok]` = Docker works. Typical failures:

| Line | Meaning / fix |
|---|---|
| `docker compose up failed` | read the messages above it. Image download blocked (company registry) → ask IT; no disk space → free 10 GB. |
| `MongoDB container is healthy` FAIL | `docker compose logs mongodb`. Often not enough RAM for Docker Desktop (give it 6 GB+ in Settings → Resources). |
| `the app uses MongoDB` FAIL | `.env` has `AIVD_DB_BACKEND=tinydb`. Remove the line or set `mongodb`. |

Your data is kept in Docker volumes. The script never runs `down -v`.

## 3. Several servers behind nginx

```
scripts\verify_docker.ps1 -Scale          # Mac/Linux: ./scripts/verify_docker.sh --scale
```

This starts the `scale` and `full` profiles: two app copies (`app`, `app2`), MongoDB, MinIO (S3 storage) and nginx on port 8080.
It signs in **through nginx** and sends 30 requests with one token; all 30 must succeed (the token is accepted by both servers, because sessions
live in MongoDB) and both servers must have seen requests. Note: the rate limit and the small caches are **per server**, so with N servers each
user's allowance is N times larger.

## 4. Google sign-in (manual checklist)

Needs your own Google Cloud project. The full set-up is in [AUTHENTICATION.md](AUTHENTICATION.md) (section *Google sign-in*): the redirect URI is
`http://localhost:8000/api/v1/auth/oidc/google/callback`, and the secret goes in the environment variable `AIVD_GOOGLE_CLIENT_SECRET`, never in a file.
When it is set up, check these in order:

1. The sign-in page shows **Sign in with Google**. (If not: `AIVD_GOOGLE_ENABLED=true` and the id/secret are set in the window that starts the app, then restart.)
2. Click it, choose a Google account (while the Google project is in *Testing*, the account must be listed under *Test users*) → you come back to the app signed in.
3. **Admin → Users**: the Google e-mail is listed (role *analyst*, or *admin* if it is in `admin_emails`). Sign out and in again: the same user is re-used.
4. Negative checks: press *Cancel* on Google's screen → the app shows an error and you stay signed out. An e-mail outside `allowed_domains` is refused.
5. `redirect_uri_mismatch` from Google = the URI differs by even one character (http/https, port): copy it exactly.
6. **Admin → Audit** shows the sign-in, and **no token or secret** appears anywhere in it.
7. Set `AIVD_GOOGLE_ENABLED=false`, restart: the button is gone.

## 5. Real MongoDB speed

Start MongoDB (Docker: `docker compose up -d mongodb`; Windows service: `net start MongoDB`), then:

```
python scripts\verify_mongodb.py                                      # mongodb://localhost:27017, 20,000 records
python scripts\verify_mongodb.py --rows 100000 --compare              # bigger, and the same checks on TinyDB
python scripts\verify_mongodb.py --url "mongodb://user:pass@host:27017"
```

It uses its own temporary database and deletes it. Reading *newest 50*, *count*, *get by id*, *update*, *delete* must stay under the limits
printed on each line (they are generous: real MongoDB is normally far below them). **SLOW** lines mean: slow disk, too little RAM for the
database cache (`AIVD_MONGO_CACHE_GB`), or an antivirus scanning the data folder.

## 6. Large dataset (100,000 files)

Start the app first. Then:

```
python scripts\benchmark_large_dataset.py --files 100000                           # import + page speed
python scripts\benchmark_large_dataset.py --files 20000 --train --model none        # also trains
python scripts\benchmark_large_dataset.py --files 5000 --train --model clip-vit-base-patch32
```

- It makes tiny synthetic pictures (about 1 GB for 100,000), imports them like the *Import* button, and times the Datasets, Dataset,
  Assets, Jobs and Home calls twice. **Every line must be `[ok]`** (limit 2 s; 5 s for Assets). It deletes the dataset at the end (`--keep` to keep it).
- With `--train` it trains and prints the minutes it took, so you can plan a real training. Rule of thumb: forensic measurements only is minutes
  per 10,000 images; a pretrained CLIP model on CPU is much slower (hours for 100,000 images) and much faster on a GPU.
- Hardware: 4 CPU cores, 8 GB RAM (16 GB for the large CLIP model), SSD with about 2.2× the data size free.
- To check with **your** real files instead: add them in the app (Full import) and open Home, Datasets, Train and Assets: each must open in about a second.

## 7. Kaggle

```
$env:KAGGLE_API_TOKEN = "KGAT_..."                     # PowerShell; see docs/KAGGLE.md
python scripts\verify_kaggle.py                         # sign-in found? kaggle.com reachable?
python scripts\verify_kaggle.py --ref owner/name        # title, size, licence
python scripts\verify_kaggle.py --ref owner/name --download
```

Then do it once in the app: Datasets → a dataset → *Or download from Kaggle* → **Check** → **Download** → watch the job in **Jobs**.

---

## Re-running the automated tests

Always on a **copy** of the project (the tests write data):

```
python -m pytest -q tests                                          # TinyDB
set AIVD_DB_BACKEND=mongodb & set AIVD_MONGODB_URL=mongomock:// & set AIVD_STORAGE_BACKEND=s3 & set AIVD_TEST_MOTO=1 & python -m pytest -q tests
```

(PowerShell: set each with `$env:NAME="value"` first.) All tests must pass; run the whole file, not single tests (they build on each other).

## What was and was not proven by the author

Proven in the author's test environment: the automated suite on TinyDB and on MongoDB-through-a-stand-in with S3-through-a-stand-in;
the pages and themes in a real browser (Chrome engine); a 100,000-image import and page speeds on TinyDB; the Kaggle import against a local stand-in.
**Not** proven there (no internet to those services, no Docker, no real MongoDB): items 1–7 above. That is why these scripts exist.
