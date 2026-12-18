# Architecture

![Architecture](architecture.png)

*Editable source: `architecture.drawio` (open at app.diagrams.net or in draw.io desktop). Folder-by-folder
description: [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md).*

**In one sentence:** the browser, the CLI and Postman all talk to one REST API; the API starts background
jobs; each job runs an engine tool that measures files, trains a detector and writes results and reports.

## Modules and layers (v3.5.5)
Each layer only talks to the one below it, so any of them can be replaced or scaled on its own:

| Layer | Where | Can be swapped for |
|---|---|---|
| Browser client | `webui/core`, `webui/pages` (plain scripts per page) | any front end that speaks the REST API |
| REST API | `server/routers/*` (thin: check the user, call a service, shape the answer) | more app copies behind nginx |
| Services | `server/datasets.py`, `jobs.py`, `projects.py`, `reports.py`, `security.py`, `audit.py` (the rules) | - |
| Repositories | `server/db.py` (`insert/get/update/delete/find/count`, same for every database) and `server/storage.py` (`put/list/delete`, same for every file store) | TinyDB or MongoDB; local disk or S3/MinIO |
| Engine | `aivd/*`, `tools/*` (run as separate processes by the job runner) | a separate worker machine |

Heavy numbers (how many files a dataset holds, how big it is) are never worked out while a page is being drawn: they
are counted once when the dataset changes and kept in its record.

## The four layers

| Layer | Folder | Job |
|---|---|---|
| Clients | `webui/`, `client/` | Show things and call the API. They do no detection |
| API | `server/` | Sign-in, roles, validation, job control, storage. Fast: never does heavy work itself |
| Engine tools | `tools/` | One process per job, so a crash or cancel never takes the server down |
| Detection engine | `aivd/` | Sort, measure, train, explain, report |

## How a prediction is made

1. **Sort** — unpack ZIPs, label files (folder names → `labels.csv` → file-name words), remove duplicates.
2. **Measure** — forensic plug-ins (noise, frequency, appearance, temporal, metadata) plus a pretrained model
   fingerprint (CLIP for video/images, wav2vec 2.0 for audio, GPT-2 for text).
3. **Train** — compare four algorithms with cross-validation; keep the best per branch; choose the blend.
4. **Score** — `p_fake` from 0.02 to 0.98: below 0.35 *likely real*, above 0.65 *likely AI-generated*, between
   *uncertain*. Every verdict comes with evidence (SHAP, frame heatmaps, top-3 frames, spectrogram).
5. **Report** — one report, built once, shown in the app and exported to Word, PDF, PowerPoint, Excel, CSV.

## Pretrained models: local first

Choose **My local copy** (no internet), **Local copy, or download once if missing** (default) or **Internet every
time**. A local copy *is* the offline copy. Before training the app checks the folder (complete weights file,
PyTorch version) and shows *use / copy from cache / repair / download*. A complete copy is never downloaded again.

## Jobs

Training, predictions, exports and downloads return a job id at once. Heavy jobs run one at a time per pool,
light jobs in a second pool. Progress and logs: `GET /jobs/{id}`. A job running when the server stops is marked
failed on the next start.

## Security

Salted PBKDF2 passwords, server-side sessions, roles (admin / analyst / viewer), lockout after 5 wrong passwords,
audit log without secrets, security headers, rate limits, safe ZIP extraction, listens on `127.0.0.1` by default,
secrets only in environment variables. Details: [AUTHENTICATION.md](AUTHENTICATION.md).

## Speed

ZIPs are read by index: only media files are extracted, in parallel, and with *partial set* only the chosen files
are extracted at all. Sorting uses hard links and a fast fingerprint of each file. TinyDB is cached in memory with
a 2-second flush (single server; use MongoDB for several). Responses are gzipped and the UI polls slowly when its
tab is hidden.

## Very large folders

A folder over `large_dataset_files` (400) files or `large_dataset_gb` (5) GB is added as a **partial set**, automatically,
with a notice: `folder_partial_per_class` files per class (default **100**, same pick every time). It applies to a folder
chosen in the browser and to a folder path imported on the server (`POST /datasets/{id}/import`; send `all_files: true`
to add everything). Change it in **Settings → Training guidance → Large folders** or `configs/server.json → training`.
ZIP files are not affected. You can add more files later.

## Delete safely

*Assets and cleanup* removes only the app's own copies (extracted, sorted, runs, reports, detectors, downloaded
models, job logs). Your original files are never deleted.

## Back-ends

| | Laptop (default) | Deployment |
|---|---|---|
| Database | TinyDB file | MongoDB |
| Files | local folders | S3-compatible store |
| Servers | one | several behind nginx (`docker compose --profile scale`) — see [DEPLOYMENT.md](DEPLOYMENT.md) |


## Performance design (v3.4)

* **Three job lanes** (`server/jobs.py`): training, prediction and light jobs have their own thread pools and do not queue behind each other. Each running job gets cores / (training + prediction jobs) threads through the OMP/MKL environment variables. `GET /api/v1/jobs/queue` reports the lanes.
* **Folders are never measured inside a request** (`aivd/fastfs.py`): sizes come from a background `SizeCache`; `/assets` answers at once with `null` sizes and a `pending` count, and the page polls until it reaches 0.
* **Signature caches**: model folders (`aivd/model_registry.py`) and dataset manifests (`server/datasets.py`) are re-read only when their size or modified time changes.
* **Browser**: identical GETs share one request and are cached for 2.5 s; pages show a skeleton while loading; the badge polls every 8 s (20 s in a hidden tab).
* **UI layers**: `webui/tokens.css` (design tokens), `webui/style.css` (components), pages. See `docs/UI_EXTENDING.md`.

## v3.5 additions

- **Dataset tags.** Each dataset has a `purpose` (`train` or `test`). The server enforces it: training accepts only train data, predictions and projects only test data (`require_purpose` in `server/datasets.py`). Datasets from before tagging are `untagged` and appear in both lists.
- **Training pipeline for large data** (`tools/train.py`). Reader threads measure files (`extract_parts`), the CLIP model runs on many files in one batch, and the next batch is read meanwhile. Results go to a **sharded feature cache** (`models/<type>/feature_cache/part-*.joblib`): only new measurements are written, each shard is swapped in atomically, damaged shards are set aside, and a stopped run resumes. Items are slimmed to features, metadata and the mean embedding, so memory stays flat. `aivd/models.py::build(name, branch, seed, n)` lightens the algorithms above 20,000 files.
- **Prediction pipeline** (`tools/predict.py`): the same reader/batch/prefetch design, with a safety copy `_partial.csv` on huge runs.
- **Delete** renames a dataset folder to a tombstone at once and removes the files in a background pool (`remove_tree_later`).
- **Profiles.** `GET/PATCH /auth/profile`; details and preferences are stored on the user record (`server/security.py::update_profile`). The role and active state can never be changed there.
- **Imports.** The app never cuts data on its own. The browser asks for a full or a partial import (files per class) for a large folder, upload, ZIP or server path; `max_per_class` carries the choice.


## Archives (v3.5.6)

`aivd/archives.py` is the only code that knows about compressed formats; the organiser, the inspector, projects and the importers ask it.

| Format | How it is read | Notes |
|---|---|---|
| `.zip` | index first (instant), then only the wanted files, 8 threads | a *partial* import picks files **before** extracting, so a 4 GB ZIP of which 200 files are wanted writes 200 files |
| `.tar`, `.tar.gz`/`.tgz`, `.tar.bz2`, `.tar.xz` | one pass to list, one pass to extract (a compressed tar cannot be read at random) | streamed: memory stays flat whatever the size |
| `.gz`, `.bz2`, `.xz` (one file, e.g. `clip.mp4.gz`) | decompressed to the inner name | |
| `.7z`, `.rar` | **not supported**: reported clearly, nothing else stops | convert to zip or tar.gz |

* **Detection**: by name (longest suffix first) and, for a file given directly, by its first bytes, so a wrong or missing extension still works.
* **Recursion**: every archive found at any folder depth is unpacked into `data/raw/_extracted/<dataset>/<archive name>/`; archives found inside those are unpacked in turn (up to 8 levels). Train and test datasets use the same code. An unchanged archive is not unpacked again.
* **Safety**: entries with `..`, absolute or drive paths, links, devices and `__MACOSX` are skipped and counted; free disk space is checked before a large extraction; a damaged or unfinished archive is reported and skipped.
* **Scaling**: unpacking runs in the background job (never in a web request), uses threads for ZIPs, and streams. To add a format, add a reader class in `aivd/archives.py` and list its suffix.

## Evidence module (v3.5.6)

`aivd/evidence.py` produces everything a report needs to show *why* a file got its verdict; the Word, PDF, PowerPoint, Excel and CSV writers only read it (`evidence.json`).

1. `Detector.explain_many` computes SHAP for all files of a data type in one call (the permutation explainer is built once).
2. A cache key (file size and time, the trained model's file, probability, verdict, picture settings) finds earlier work in `data/evidence_cache/`; hits are copied into the report folder.
3. The misses are drawn by `report.evidence_workers` threads (default: half the CPU cores, at most 4). Pictures use matplotlib's `Figure` objects (no shared state). The neural-network heatmap step takes a lock, so it runs one file at a time, and all of a file's top frames go through the model together (`occlusion_heatmaps`).
4. One damaged file only gets an error note; the others continue.

Settings (`configs/settings.json` -> `report`): `heatmaps`, `heatmap_files` (20: only the most suspicious files get heatmaps), `heatmap_frames` (3), `heatmap_grid` (7, the most suspicious frame), `heatmap_grid_others` (5, the 2nd and 3rd frames: about half the work), `snapshot_dpi` (110), `evidence_workers` ("auto"), `evidence_cache` (true), `evidence_cache_max` (3000 entries). For the quickest reports on a slow computer: `heatmap_frames` 1, `heatmap_grid` 5. The speed-up depends on the computer: the largest gain is from the cache and the single SHAP call; extra workers help most when decoding videos and drawing dominate (many cores), less when the neural network does (few cores).


### Large result tables
The table of every file is written as raw XML rows in Word (about 30x faster than python-docx row by row), as plain-text cells in pieces of 300 rows in PDF, and capped at the top 200 rows in PowerPoint (the full list is in Excel, CSV and Word). 20,000 files: Word table 0.7 s, PDF 2 s, PowerPoint 0.3 s, Excel 4 s.


## Honest validation (v3.5.7)

Cross-validation is **source-grouped**: `aivd/grouping.py` puts files that share a source (same file-name stem, or
near-identical pretrained-model fingerprints of the same class) into one group, and `StratifiedGroupKFold` keeps each
group on one side of every split. Training also scores the chosen models with a plain random split and stores the
difference (`results_random_split.AUC_gap_vs_grouped` in `validation.json`): a big gap means sources leak across a random
split. If a class has fewer than 5 groups the app falls back to a random split and says so. `tools/make_submission.py`
builds the ZIP the hackathon brief asks for.


## Data preparation core and evaluation (v3.6)

Training (`tools/train.py`, step 4) now runs, in this order:

1. `aivd/source_fingerprint.py` - middle keyframe of every video or image: 64-bit pHash (OpenCV DCT) and a frozen
   ResNet-18 embedding from `grouping.fingerprint_model` (default `model_store/resnet-18`), cached in
   `models/<type>/fingerprint_cache.joblib`. Independent of the model chosen for training.
2. `aivd/data_audit.py` - confounder check (single-property AUC per file property), real/AI duplicate keyframes,
   K-Means scene clusters. Results in `validation.json -> data_audit`; warnings in the log, the Results page and the report.
3. `aivd/grouping.py` - union-find over file names, pHash (<= `phash_max_distance` bits) and ResNet-18 cosine
   (>= `cosine_threshold`), same class only, thresholds tightened when a group would exceed `max_group_share`;
   `sensitivity()` repeats it over `sensitivity_phash` x `sensitivity_cosine`.
4. Algorithms compared with StratifiedGroupKFold (unchanged), then `aivd/calibration.py` chooses none / Platt /
   isotonic by Brier score on the same folds and computes the error-cost policy from `configs/settings.json -> costs`.
5. The detector stores the calibrator (`Detector.calibrator`), so `Detector.predict` returns calibrated p_fake.

The visual plug-in (`aivd/features/clip_embedding.py`, name kept for compatibility) loads CLIP with
`CLIPVisionModelWithProjection` and every other image model with `AutoModel` (pooled output), and checks that the
pretrained weights were really loaded. Model families live in `aivd/model_registry.py` (`BUILTIN_FAMILIES`) plus
`configs/models.json -> families`.
