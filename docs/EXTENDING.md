# Extending the app

The app is built so that most changes touch **one file and one setting**. After any change, run the
tests (`AIVD_OFFLINE_TEST=1 python -m pytest tests -q`) and, if the API changed,
`python tools/make_api_docs.py`.

## Common changes, step by step

### 1. Add a new measurement (forensic signal)
1. Copy `aivd/features/_template.py` to `aivd/features/my_signal.py`.
2. Set `name`, `modalities` (e.g. `("video", "image")`) and the `FEATURES` dictionary
   (`column: (label, group, meaning)`); return the numbers from `extract(ctx)`.
   `ctx.frames`, `ctx.gray`, `ctx.residuals` (video/image), `ctx.wave`/`ctx.sr` (audio) and
   `ctx.text` (text) are ready to use.
3. Switch it on in `configs/settings.json` → `features.enabled.my_signal: true`.
4. Map its group to a lecture in `configs/lecture_map.json` → `feature_groups` (used by the reports).
5. Retrain. SHAP, the Results page and every report pick it up automatically.

### 2. Use another pretrained model
* Same family (another CLIP, wav2vec 2.0 or GPT-2 checkpoint): Models page → *Add another Hugging
  Face model*, or add an entry to `configs/models.json`. Then choose it on the Train page. If it is gated or private, give it a token under `by_model` in `configs/model_access.json` (or Settings → Model access).
* New family (e.g. a video transformer): write an embedding plug-in like
  `aivd/features/clip_embedding.py` (`kind = "embedding"`, return `{"frames": ..., "mean": ...}`),
  add the family to `FAMILY_PLUGIN` and `apply()` in `aivd/model_registry.py`, and add the model to
  `configs/models.json`.

### 3. Add a machine-learning algorithm
Add a function decorated with `@model("name", "description")` in `aivd/models.py` that returns a
scikit-learn pipeline, then list it in `configs/settings.json` → `models.forensic_candidates` or
`embedding_candidates`. Cross-validation decides whether it is used.

### 4. Add a data type (e.g. PDF documents)
1. `configs/dataset_rules.json` → `modalities`: extensions and real/fake folder names.
2. `configs/settings.json` → `modalities.enabled`.
3. A reader in `aivd/media_io.py` and a context in `aivd/features/base.py` / `aivd/extract.py`.
4. At least one plug-in for it. The API, UI dropdowns, training and reports follow automatically
   (the UI list of types is in `webui/app.js` → `TYPES`).

### 5. Add a report format
Write `to_<fmt>(data, out_dir)` in `aivd/exporters.py` (all data is in the dictionary from
`collect()`), add it to `FORMATS` and to `export()`, and to `FORMATS` in `webui/app.js`.

### 6. Add an API endpoint
1. Create or extend a router in `server/routers/` (request/response models in `server/schemas.py`).
2. Register a new router in `server/app.py` (`include_router`).
3. Use `Depends(security.current_user)` or `security.admin_user` for access control.
4. Long work: start a job with `jobs.start(kind, ["-m", "tools.my_tool", ...], params, user)`.
5. Add a test in `tests/test_api.py`; run `python tools/make_api_docs.py`.

### 7. Add a page to the web app
Add an entry to `PAGES` in `webui/app.js` (title, icon, render function) and write
`async function pageX(el, rest)` using `api()`, `dropZone()`, `followJob()` and the CSS classes in
`webui/style.css` (`card`, `grid g2`, `switch`, `seg`, `chips`, `pill`).

### 8. Change where data lives
* Database: `configs/server.json` → `database.backend` (`tinydb` / `mongodb`). Another NoSQL store
  (Azure Cosmos DB for MongoDB usually works as is through the mongodb back-end; DynamoDB or Firestore) means one more class with
  `insert/get/update/delete/find/count` in `server/db.py`.
* Files: `storage.backend` (`local` / `s3`). Azure Blob or Google Cloud Storage: one more class with
  `put_file/ensure_local/list/delete/delete_prefix/sync_down/sync_up` in `server/storage.py`
  (or use their S3-compatible endpoints).

### 9. Branding
Replace `webui/branding/logo.svg` (app) and `logo.png` (reports); names in `configs/server.json` → `branding`.

## Ideas for future enhancements

**Detection quality**
* Fine-tune the last layers of CLIP (or a video transformer such as VideoMAE / TimeSformer) instead of
  only using frozen features, with data augmentation (re-compression, resizing, crops).
* Audio track of videos (lip-sync consistency, voice cloning traces) - today only frames are used.
* Face-focused analysis (face detection → per-face scores), common in deepfake benchmarks.
* Calibration (Platt / isotonic) and per-generator thresholds; uncertainty from cross-validation spread.
* LIME explanations next to SHAP; Grad-CAM for a fine-tuned CNN.
* Provenance checks: C2PA / Content Credentials, invisible watermarks (e.g. SynthID detectors).
* Adversarial robustness tests from the course labs (noise, JPEG evasion) as part of training.

**Product**
* Live job updates with WebSockets instead of polling; e-mail or Teams/Slack notice when a job ends.
* Sharing projects between users, per-project roles, an audit log of who ran what.
* Multi-file comparison view; side-by-side report of two models.
* Scheduled re-scans of a watched folder or bucket; a browser extension that checks a video on a page.
* Translation of the UI and reports.

**Operations**
* GPU support in the Docker image (CUDA PyTorch) and a job queue with several workers (Celery/RQ +
  Redis) so heavy jobs can run in parallel on several machines.
* Single sign-on with Microsoft Entra ID / Okta (the OpenID Connect code already supports adding
  providers in `configs/server.json` → `auth.oidc`), and two-factor login.
* Model registry with versions (MLflow), A/B comparison and rollback.
* Monitoring: Prometheus metrics, structured logs, alerts on failed jobs.
* Encryption at rest for uploads, automatic deletion after N days (data retention policy).


## Conventions (keep these when you extend the app)

* **Names in the interface**: sentence case ("Analyse a file", "Pretrained models"), acronyms in capitals
  (PDF, CSV, API, ZIP, AUC, SHAP), data types as *Video, Image, Audio, Text*, classes as *Real* and *AI-generated*.
* **Names in code and files**: Python `snake_case` for modules, functions and JSON keys; `PascalCase` for classes;
  dataset ids lower case (`^[a-z0-9][a-z0-9_-]{0,47}$`); data types lower case (`video`, `image`, `audio`, `text`);
  API paths lower case with hyphens (`/training-guidance`); environment variables `AIVD_UPPER_SNAKE`;
  report files `AI_Fake_Data_Detection_Report_<YYYYmmdd_HHMM>.<ext>`; `predictions.csv` columns lower case (`filename,p_fake`).
* **One source for report content**: add or change a report section once in `aivd/report.py` (it records blocks);
  `aivd/render.py` turns the same blocks into PDF, PowerPoint, Excel and CSV. Do not write per-format content.
* **Secrets** go in environment variables or `secrets/`; never in `configs/` that you share.
* **Fixed dataset names**: do not add code that assumes `train`, `sample` or `test`. They are ordinary datasets.
