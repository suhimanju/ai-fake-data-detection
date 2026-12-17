# Troubleshooting

First steps for any problem:
1. Run the health check: `.venv\Scripts\python.exe tools\check_setup.py` (Windows) or
   `.venv/bin/python tools/check_setup.py` (Mac/Linux). It names the library, file or setting at fault.
2. Look at the job's log: app → **Jobs** → the job → *Log* (or `GET /api/v1/jobs/{id}/log`).
3. Look at the server window (the terminal running `start_app`), or `docker compose logs -f app`.
4. Set `AIVD_VERBOSE=1` before starting the server to see the library warnings that are normally hidden.

## Installing and starting

| What you see | Why | What to do |
|---|---|---|
| "running scripts is disabled on this system" | PowerShell blocks scripts by default | Start scripts with `powershell -ExecutionPolicy Bypass -File .\scripts\setup_app.ps1`; if files were downloaded, run `Get-ChildItem -Recurse \| Unblock-File` once in the project folder |
| "No suitable Python found" | Python 3.10+ missing or not on PATH | Install Python 3.12 from python.org (tick *Add python.exe to PATH*), open a new terminal, run the setup again |
| A library fails to install on a very new Python | No ready-made package for that version yet | Install Python 3.12 or 3.13 as well, delete `.venv`, run the setup again (it prefers tested versions) |
| "DLL load failed ... An Application Control policy has blocked this file" | Windows Smart App Control / a company policy blocks unsigned library files | See *When Windows blocks a file* below |
| "Permission denied" running `.sh` | Not executable | `chmod +x scripts/*.sh` |
| Linux: creating `.venv` fails | venv module missing | `sudo apt install python3-venv` and run the setup again |
| "address already in use" / port 8000 busy | Another program or a second copy of the app | Close the other copy, or `start_app.ps1 -Port 8080` / `start_app.sh --port 8080` |
| Browser does not open | Started without a browser, or a remote session | Open http://localhost:8000 yourself |
| "No user exists yet" | First start without an account | `python -m server.manage create-admin` (or use *Create one* on the sign-in page) |
| Forgot the admin password | | `python -m server.manage reset-password admin` (server can keep running) |
| "too many wrong passwords - try again in N seconds" | Lockout protection | Wait 5 minutes (settings: `login_attempts_before_lockout`, `lockout_minutes`) |
| "invalid or expired token" | Token older than 8 hours, or the server key changed | Sign in again |

### When Windows blocks a file
`check_setup` lists blocked files as **BLKD**. On a **personal** Windows 11 laptop this is Smart App
Control: check with `(Get-MpComputerStatus).SmartAppControlState`. Install all Windows updates, then
Windows Security → App & browser control → Smart App Control settings. Read the note next to *Off*:
on an up-to-date Windows 11 it can be turned back on later; if it says you would need to reinstall
Windows, use Docker or WSL instead (they run Linux programs, which Smart App Control does not check).
If only `_regex` is blocked nothing needs doing - the app uses Python's built-in `re`.
On a **company or school** laptop ask the IT team; do not work around their policy.

## Data

| What you see | Why | What to do |
|---|---|---|
| Training says "Not enough labelled files" or the *Check before training* panel shows a red item | The chosen datasets have no (or one class of) labelled files | Add labelled data on the Train page (*Add or upload training files*) or open the dataset and read its warnings |
| Files found but "labelled 0" / many *unknown* | The app cannot tell real from fake | Use folder names like `real`/`fake` or `original_videos`/`fake_reels`, a `labels.csv` (`filename,label`), or real/fake/ai in the names. Use **Inspect** first to see what it understands. Aliases: `configs/dataset_rules.json` |
| "[ignored] X.zip is in data/..." | ZIPs were put next to the sorted data | Move them into `data/raw/<dataset id>/` (only that folder is read) or upload them in the app |
| Counts differ from the expected 156/156/40 | A ZIP is missing or incomplete, or duplicates were removed | Check `data/manifests/<task>_manifest.json`: `duplicates_skipped`, `unlabelled_files`, warnings |
| "is not a valid ZIP" | Incomplete download | Download that ZIP again |
| "'C:\...' is a Windows path, but the server runs on Linux" | Docker/WSL/remote server: paths are on the server | Upload from the browser, or (Docker) put the files in `imports/` and use `/imports/...` |
| "does not exist on the server computer" | Typo, or the path is on another computer | Copy the path from Explorer's address bar (quotes are fine); for another computer upload instead |
| Upload stops half-way | Connection dropped or the laptop slept | Choose the same file again: the upload resumes from the missing chunks |
| "not enough free disk space" (507) | An upload needs twice its size free | Free space or use a bigger disk |
| "files up to 20 GB are accepted" (413) | Limit | Raise `uploads.max_upload_gb` in `configs/server.json`, or split the data |

## Models and training

| What you see | Why | What to do |
|---|---|---|
| "model ... is not in model_store" | *Local copy only* chosen but no copy yet | Models page → **Download** (or **Copy from cache** if it is in the Hugging Face cache), or choose *Local copy if available* |
| Model download says **unauthenticated**, 401, 403 or rate limit | Hugging Face wants a sign-in | Settings → **Model access**: paste a free token (type Read) and press **Test**. Or set `HF_TOKEN`, or edit `configs/model_access.json`. Details: [AUTHENTICATION.md](AUTHENTICATION.md) |
| Model download fails: cannot connect / time-out | No internet, firewall or proxy | Set a proxy or mirror in Model access (never work around your organisation's policy), or download on another computer and use **Import a folder...** (config.json + *.safetensors) |
| Training stops: "the pretrained model could not be loaded" | The model is missing or access failed. This is on purpose: the app no longer silently trains without it | Fix the model (above) and train again, or choose *Continue with forensic measurements only* on the Train page |
| Results look perfect (AUC 1.00) | Very few files, or testing on files used for training | Use 50+ files per class; test on a different dataset. The report says how many tested files were also used for training |
| "Jobs running" stays on | A download or training is stuck | Jobs page → open it → **Cancel**; a job left running when the server stops is marked failed at the next start |
| A report format looks thinner than another | Old files from before v3.1 | Export again: every format is now rendered from the same full report |
| "trained with CLIP but CLIP is unavailable" | The pretrained model cannot load now | The forensic branch is used alone and the report says so; fix the model (Pretrained models page) and predict again |
| Training is very slow | CPU only, long videos | Lower `sampling.frames_per_video` (16 → 8-12) in `configs/settings.json`; measurements are cached, so a second run is much faster |
| "Very small training set" | A handful of files | Fine to prove the app works; for real numbers use at least 50 files of each class |
| AUC is perfect on a small set | Tiny data, maybe memorised | Normal for a test run; a bigger training set gives honest cross-validated numbers |

## Predictions and reports

| What you see | Why | What to do |
|---|---|---|
| p_fake 0.5 and "not scored: no trained ... model" | No detector for that data type | Train one (Train page) |
| "this project has no files yet" | Nothing uploaded/imported | Add files to the project first |
| A report stays *generating* | Export job still running or failed | Jobs page → the report_export job → Log; export again from Reports → *Export a run again* |
| No Word/PDF evidence pictures | The run was made with only xlsx/csv | Run again with pdf, docx or pptx selected |
| "predictions.csv FAILED a check" | Duplicate file names inside different folders of the test set | Rename the duplicates so each file name is unique (the submission needs one row per name) |

## Google sign-in

| What you see | What to do |
|---|---|
| No *Sign in with Google* button | Set `auth.oidc.google.enabled` (or `AIVD_GOOGLE_ENABLED=true`) and restart |
| "needs client_id ... and the secret" | Set `client_id` and the environment variable `AIVD_GOOGLE_CLIENT_SECRET` |
| Google says "redirect_uri_mismatch" | Add exactly `http://localhost:8000/api/v1/auth/oidc/google/callback` (or your https address) to the OAuth client; behind a proxy set `AIVD_PUBLIC_URL` |
| "only accounts from ... may sign in" | The `allowed_domains` list is set |

## Docker

| What you see | What to do |
|---|---|
| "Docker is not running" | Start Docker Desktop and wait until it is running |
| Build fails while downloading packages | Check the internet/proxy; run `docker compose build --no-cache` again |
| App container restarts | `docker compose logs app`; usually a bad `.env` value or no disk space |
| Forgot the admin password | `docker compose exec app python -m server.manage reset-password admin` |
| Start over completely | `docker compose down -v` (**deletes all data**), then `docker compose up -d --build` |

If you are still stuck, copy the last 30 lines of the job log or the server window and ask for help.
Never share the videos themselves.

## Version 3.2 additions

### A model download fails or the job says "running" for ever
- The log now ends with `[ok]` or `[error]` and the job finishes either way. Models whose Hugging Face repository has only `pytorch_model.bin` (for example `clip-vit-base-patch16`) are downloaded in that format; this may need `pip install --upgrade torch` (2.6 or newer).
- The recommended free models (CLIP ViT-B/32, wav2vec 2.0, GPT-2) download automatically at server start (at most once a day) and on first use. Settings: `configs/models.json` → `auto_download`. Manual: `python -m tools.model_tool auto` or the **Download all recommended** button on the Pretrained models page.
- Offline or behind a company proxy: download fails safely; train with "None (forensic measurements only)", or copy a model folder in with **Import a folder**. Do not work around a company policy - ask IT.

### A big ZIP gave only "unlabelled" files
Labels come from folder names, `labels.csv` / `labels.json`, file names, or the ZIP's own name (`train_real.zip`, `fake_part2.zip`). Add one of these and sort again with **Rebuild**. A partial upload keeps `--max-per-class` files per label after unpacking.

### Reports
The log line `report check: all sections present` confirms sections 1-8 and Appendix A/B. `predictions_report.json` lists every file with its evidence; the Excel report has an Evidence sheet.

## Large folder added only partly (v3.4)

A folder over 400 files or 5 GB is added as 100 files per class on purpose. To change it: Settings → Training guidance →
*Large folders* (turn it off, or set another number). To add everything once: import the folder path with `all_files: true`.

## Model problems (v3.4)

| You see | Meaning | Fix |
|---|---|---|
| `no file named model.safetensors found in directory …` | The local model folder has no complete weights file, or only `pytorch_model.bin` with PyTorch older than 2.6. **Not a token problem** | Train page → **Repair now**; or `pip install -U torch`; or **Import a folder** with a complete copy |
| `repository … was not found (404)` for gpt2 | Old repo name, or a download blocked on a large file | Fixed in v3.4 (`openai-community/gpt2`). If it repeats: another network/hotspot, pause antivirus/VPN, or Import a folder |
| Download stops at "Fetching 14 files 93%" | A firewall or antivirus is cutting the large file | Same as above. The app retries three ways and resumes |
| Model card says "needs repair" | The copy is incomplete | **Update from internet** (forces a fresh download) or Import |
| "Extracting …" for a long time | A very large ZIP | v3.4 shows `[done/total]` progress and extracts only media files; use **Partial set** to extract only part |
| CLI user change has no effect | TinyDB is cached by the running server | Stop the server first, then run `server.manage` |


## The screen feels slow or a page stays on "Loading"

* **Assets and cleanup** opens at once; folder sizes show "measuring…" and fill in within a few seconds (large folders take longest). If a number never appears, press the page's Refresh button.
* **Datasets** with many thousands of files list only the first 50-500 files on screen; the counts at the top are always complete.
* A grey outline for more than a few seconds means the server is busy (often a training). The Jobs page and the badge at the top show what is running.
* The app keeps small caches (folder sizes, model checks, dataset facts). They refresh by themselves; after copying files into the app folders by hand, wait a few seconds. These caches assume **one server process** (the TinyDB default); with MongoDB and several servers each server keeps its own.

## One job is running and others are waiting

Jobs run in three lanes: training, predictions, and quick jobs (sorting, imports, downloads, exports). A second *training* waits for the first (one at a time is safest on a laptop); everything else runs alongside it. The badge at the top (**N running · M waiting**) links to the Jobs page, where three cards show each lane. Change the sizes in `configs/server.json`, section `scaling` (`training_jobs`, `prediction_jobs`, `light_jobs`: a number or `"auto"`).

## A big ZIP: everything or a sample?

A ZIP larger than **500 MB** (Settings, Training guidance, "Ask about a ZIP bigger than") asks whether to extract everything or only a sample per class (default 100). The sample is chosen from the ZIP's index before extracting, so a 4 GB ZIP is not unpacked in full. Folders follow the "Large folders" rule instead.

## v3.5 notes

**Delete on the Assets page says "still using this dataset".** A training, sorting or prediction job is using it. Open the Jobs page, cancel that job (or wait), then delete again. The dialog now keeps the reason on screen instead of a short toast. Only the app's own copies are removed; your original files are never touched. Large folders disappear from the list at once and are cleaned from disk in the background.

**"This dataset is tagged as train data, so it cannot be used for testing."** Every dataset is tagged train or test. The Train page lists only train data, the Test page and the project pages list only test data. Change the tag on the Datasets page (the Use column) while no job is using the dataset. Datasets made before v3.5 show a "not tagged" label and appear in both lists until you tag them.

**Predictions on a big test set.** Files are read in parallel (set `AIVD_PREDICT_WORKERS`, default about half the CPU cores, at most 4), the CLIP model sees many files per step, and the next batch is read while the current one is scored. The result is the same as scoring one file at a time (the test suite checks this to 3 decimals). Time is still set by the CLIP model: clip-vit-base-patch32 is several times faster than clip-vit-large-patch14 on a CPU. For the hackathon, rehearse with the base model, or pick a partial set (the large-folder prompt, default 100 files).

**Reports page.** Every finished prediction run is listed with one button per format: a download button when the file exists, a "+" button to make it. "Make all" makes every missing format. The submission file predictions.csv is on the Test page and in the run's Results page.

**Resizing.** Drag the right edge of the menu, or the gap between the two columns on the Train, Test and Project pages. Double-click to reset. Sizes are kept in this browser only.

## v3.5.1 notes

**Training stopped with `EOFError` while reading the feature cache.** The cache is only a speed-up. A half-written file (for example after a stopped run) is now set aside as `*.damaged` and ignored; the files are simply measured again. Training no longer fails because of it.

**Training on very large data (100,000 files and more).** Training is built to finish whatever the size, once the model is available locally:
- Files are read by several workers (`AIVD_TRAIN_WORKERS`, default about half the cores, at most 4), the model runs on many files in one batch, and the next batch is read meanwhile.
- Measurements are saved in small numbered files (`feature_cache/part-*.joblib`). A stopped or crashed training continues where it stopped; saving never gets slower as the cache grows.
- Memory stays flat: only the compact numbers of each file are kept, never frames or per-frame vectors.
- Over 20,000 files the algorithms use lighter settings (fewer trees, early stopping); over 50,000 files the check uses 3 folds. Pictures show at most 5,000 points. The explanation chart uses a sample of 150 files.
- A file that cannot be read is skipped and listed; training only stops when a whole class has no usable file.
- Nothing is cut automatically: you always train on all the files you choose, or on the part you choose (Partial set).

**Large imports always ask.** A large folder, upload, ZIP or server path import shows a warning and lets you choose a full import or a partial import (you set the files per class). The app never picks a partial import on its own.

**Profile.** Your details, password, sign-ins, preferences, activity and API token are on the Profile page (click your name, top right). Settings is for administrators only.


## Pages stop loading while a folder uploads ("too many requests" or "Cannot set properties of null")
Fixed in 3.5.4. Each file in a folder upload is several requests, and in older versions they counted against the same
per-minute allowance as the pages (`api_rate_per_minute`, 900). Uploads now have their own allowance
(`upload_rate_per_minute` in `configs/server.json`, default 30,000) and the browser waits and retries when the server
asks it to. If you still see "too many requests", raise `upload_rate_per_minute` and restart the server. Several people
behind one proxy share one address: set `trust_proxy_headers` to true so each person is counted separately.


## "path outside the allowed folder" for one file of a folder upload
Fixed in 3.5.5: the check is now done on the file name first. It was triggered by very long paths (Windows allows
about 260 characters unless long paths are switched on) and by folders redirected by OneDrive or a junction. If a file
still fails, move the app closer to the drive root (for example `C:\aivd`) so that its folder path is shorter, or shorten
the file and folder names.

## Pages are slow with a very large dataset
Fixed in 3.5.5 (file counts are remembered). The first visit after an import counts the files once (about 0.3 s per
100,000 files on an SSD). If lists are still slow, check that the data folder is on a local disk, not a network share.


## Kaggle download

| Problem | Cause and fix |
|---|---|
| "No Kaggle sign-in is set up on the server" | Set `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` + `KAGGLE_KEY`) in the window or `.env` that starts the app, then restart. docs/KAGGLE.md |
| HTTP 401 / 403 from Kaggle | Wrong or expired token, or the dataset's terms were not accepted once on kaggle.com. |
| "Could not reach Kaggle" | No internet, or a company proxy/policy blocks kaggle.com. Ask IT to allow it; do not work around it. Offline: download the ZIP on an approved computer and use *Import from a path*. |
| Run a self-check | `python scripts/verify_kaggle.py --ref owner/name`. More checks in docs/VERIFICATION.md |


## Compressed files (zip, tar, tar.gz ...)

| Problem | Cause and fix |
|---|---|
| "is not a valid ZIP" / "could not be read to the end" | The file is damaged or the download or copy did not finish. Copy it again and compare the size. |
| ".7z and .rar are not supported" | Convert to `.zip` or `.tar.gz`, then add it again. |
| "not enough free disk space to extract" | Free space on the drive that holds the app's `data` folder, or use a Partial import. |
| A file inside an archive is missing | Entries with `..`, absolute paths or links are skipped for safety (the log says how many). Files that are not pictures, videos, audio, text or label files are not extracted. |
| A `.gz` file is ignored | A single-file `.gz` needs the inner name in its own name (`clip.mp4.gz`), so the app knows what it holds. |


## Use a model that is already on this computer
Models page -> **Add local model...** -> **Browse...** and click through the folders to the model folder (or type the path) -> **Select** -> **Add to list**. A parent folder with several models lists them all.
A model folder holds `config.json` and `model.safetensors` (or `pytorch_model.bin` with PyTorch 2.6 or newer). The kind (CLIP, wav2vec 2.0, GPT-2) is read from `config.json`.
* By default the folder is used **where it is**: nothing is copied, changed or deleted, and the model works offline. Remove only takes it off the list.
* Tick "Copy it into the app's model store" to make the app keep its own copy.
* In Docker the folder must be mounted into the container (add a volume in `docker-compose.yml`) and typed as the path inside the container.
* From a terminal: `python -m tools.model_tool scan "D:\models"` and `python -m tools.model_tool add-local "D:\models\my-clip" --id my-clip [--copy] [--default]`.
* API: `POST /api/v1/models/local/scan` and `POST /api/v1/models/local` (admin).

## Delete a downloaded model
Pretrained models page -> **Delete downloaded copy**. It removes the copy in `model_store` (and, if you tick the box, the Hugging Face cache copy). If a trained detector was made with that model, the dialog warns you: that detector needs the model to score new files, so download it again first. A folder you added with *Add local model* is never deleted, only removed from the list. API: `DELETE /api/v1/models/{id}/local?include_cache=true&force=true`.

## "Not Found" when I click Browse
The page is newer than the app that is running. Close the app window (or stop the server), start it again with `scripts\start_app.ps1` (or `docker compose up --build`), then reload the page with Ctrl+F5.

## The Kaggle box says "No Kaggle sign-in on the server"
The app reads the token from an environment variable when it starts. Set `KAGGLE_API_TOKEN` (or `KAGGLE_USERNAME` and `KAGGLE_KEY`) in the same window, then start the app again. In Docker put it in `.env` and run `docker compose up -d`. Then open Settings → Data access and press *Test the sign-in*. HTTP 403 from Kaggle: open the dataset page on kaggle.com once and accept its terms.

## The screen still looks old after an update

1. Stop the app (Ctrl+C in its terminal) and start it again **from the folder you just updated**.
2. In the browser press Ctrl+F5.
3. Look at the bottom of the left menu: it shows `Version 3.5.1` (or newer). If it is missing or shows an older number, the browser or the server is still using old files; check which folder the terminal is in when you start the app.


## Sign-in messages

* "The username or password is not right" - check both; the password is case-sensitive.
* "Too many attempts" - wait a few minutes; the account unlocks itself, or an admin can unlock it.
* "Could not open the app: ..." - the server answered but refused; read the text, then sign in again.
* "You do not have permission ..." - your role does not include that action. Ask an admin to change your role (see docs/ROLES.md).
* A new user is asked to choose a password first; that is expected.
