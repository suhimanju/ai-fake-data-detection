# API specification

Base URL: `http://localhost:8000/api/v1` (change host/port in `configs/server.json`).
The machine-readable specification is `docs/openapi.json` (OpenAPI 3.1). With the server running,
the interactive documentation is at **http://localhost:8000/docs** (Swagger, with a *Try it out*
button for every call) and **http://localhost:8000/redoc**. A ready-made Postman collection is
`docs/postman_collection.json`.

## Conventions

* Requests and responses are JSON unless stated (uploads are `multipart/form-data` or raw bytes).
* Every call except `/health`, `/branding`, `/auth/login`, `/auth/token`, `/auth/register`,
  `/auth/providers` and the Google sign-in redirects needs the header
  `Authorization: Bearer <access_token>`.
* Errors: `{"detail": "plain-English reason"}` with status 400 (bad input), 401 (log in again),
  403 (role not allowed), 404 (not found), 409 (conflict, e.g. a job still running), 413 (too big),
  429 (too many wrong passwords), 507 (not enough disk space).
* Long tasks return **202** and a **Job** object; follow it with `GET /jobs/{id}`.
* Roles: endpoints marked *(admin)* need the admin role; everything else works for analysts too.

### The Job object
```json
{"id": "20261216-140512-ab12cd", "kind": "training", "status": "running", "progress": 0.42,
 "step": "Step 3/6: Extracting features from every video file", "params": {...}, "user": "admin",
 "created": "2026-12-16 14:05:12", "started": "...", "finished": null, "error": null,
 "result": {"report_id": "rep-..."}, "project_id": null}
```
`status`: queued → running → succeeded | failed | cancelled. `kind`: training, prediction,
report_export, data_import, model_download, model_import, robustness.

## Endpoints

### System
| Method | Path | What it does |
|---|---|---|
| GET | `/health` | Server is up; `first_run` = no account yet (no login) |
| GET | `/branding`, `/branding/logo` | App name, team, logo (no login) |
| GET | `/info` | Verdict thresholds, sampling, hackathon brief, lecture map, report formats, upload limits |
| GET | `/data-types` | video, image, audio, text: extensions, trained or not, pretrained models |
| GET | `/system/storage` *(admin)* | Database and storage back-ends, record counts, free disk |

### Authentication and users
| Method | Path | What it does |
|---|---|---|
| POST | `/auth/login` | `{"username","password"}` → `{"access_token","expires_in","user"}` |
| POST | `/auth/token` | Same with a form (used by the Swagger *Authorize* button) |
| POST | `/auth/register` | Create your own account (when `auth.allow_registration` is on); returns a token |
| GET | `/auth/providers` | Which sign-in options are on (password, registration, Google) |
| GET | `/auth/oidc/google/login` | Browser redirect to Google; the callback returns to `/#token=...` |
| GET | `/auth/me` | The logged-in user |
| POST | `/auth/change-password` | `{"current_password","new_password"}` |
| GET / POST | `/users` *(admin)* | List / create users `{"username","password","role":"admin|analyst"}` |
| PATCH / DELETE | `/users/{username}` *(admin)* | Change role or name / delete |
| POST | `/users/{username}/password` *(admin)* | Set a new password |

### Datasets - any name; only `data/raw/<dataset id>` is read
A dataset is a named set of files (id: lower case letters, digits, `-` and `_`). Any signed-in user can create one and manage their own; an admin manages all.
| Method | Path | What it does |
|---|---|---|
| GET | `/datasets?data_type=` | All datasets with raw files, sorted counts (real / fake / unlabelled per type) and warnings |
| POST | `/datasets` | `{"name","data_type":"auto|video|image|audio|text","description"?,"tags"?,"id"?}` create |
| GET / PATCH / DELETE | `/datasets/{id}` | Details / rename or describe / delete with its files |
| POST | `/datasets/inspect` *(admin)* | `{"path","labelled"}` - look at a ZIP/folder/file on the server computer: types, labels found, tips. Nothing is copied |
| POST | `/datasets/{id}/import` *(admin)* | `{"path"}` - copy a ZIP/folder/file (Windows or Linux path) into the dataset and sort it → Job |
| POST | `/datasets/{id}/files` | Multipart upload of small files (use `/uploads` with `target: "dataset"` for big ones, up to 20 GB) |
| POST | `/datasets/{id}/sort?wait=true&rebuild=false` | Unpack, label, de-duplicate, copy, write the manifest. `wait=false` → Job (kind `data_sort`) |
| GET | `/datasets/{id}/manifest`, `/datasets/{id}/files?data_type=&label=` | The manifest of the last sort / the sorted files |
| DELETE | `/datasets/{id}/files/{name}` | Delete one raw file |
| GET | `/system/limits` | Large-dataset thresholds, real/fake aliases and file extensions (used by the UI prompts) |
| GET / PUT | `/system/training-guidance` *(PUT admin)* | The numbers behind the training warnings |

Labels are found, in order: a folder named like real/fake (`original_videos`, `real`, `authentic`...
/ `fake_reels`, `fake`, `ai`, `synthetic`, `deepfake`...; full list in `configs/dataset_rules.json`),
a `labels.csv` (columns `filename,label`, label real/fake/0/1), or a word in the file name.

### Large uploads (resumable, up to 20 GB per file)
| Method | Path | What it does |
|---|---|---|
| POST | `/uploads` | `{"filename","size","target":"dataset|project","task"|"project_id","relative_path"?,"sha256"?}` → `{"id","chunk_size","total_chunks"}` |
| PUT | `/uploads/{id}/chunks/{index}` | Raw bytes of chunk *index* (`Content-Type: application/octet-stream`); any order; repeat to retry |
| GET | `/uploads/{id}` | Progress and the chunks still missing (to resume) |
| POST | `/uploads/{id}/complete?sort_now=true` | Assemble, verify size (and sha256), put the file in place, sort |
| DELETE | `/uploads/{id}` | Cancel |
| GET | `/uploads` | Unfinished uploads |

`relative_path` keeps the folder structure of a folder upload (e.g. `Training Data/fake_reels`),
which carries the labels.

### Pretrained models
| Method | Path | What it does |
|---|---|---|
| GET | `/models?data_type=video` | Catalogue with status: local copy / in Hugging Face cache / online only |
| GET | `/models/{id}` | One model |
| POST | `/models/{id}/download` *(admin)* | Download or update the local copy from Hugging Face → Job |
| POST | `/models/{id}/import` *(admin)* | `{"folder"}` copy a model folder from this computer, or `{}` from the Hugging Face cache → Job |
| DELETE | `/models/{id}/local` *(admin)* | Delete the local copy |
| POST | `/models` *(admin)* | Add another Hugging Face model `{"id","label","family":"clip|wav2vec2|gpt2","repo","data_types"}` |
| DELETE | `/models/{id}` *(admin)* | Remove a model you added |

### Model access (admin) - see docs/AUTHENTICATION.md
| Method | Path | What it does |
|---|---|---|
| GET | `/models/access` | Per data type: is a token set, where it comes from, masked form; endpoint, proxy, time-out. **Never returns a token** |
| PUT | `/models/access` | `{"tokens":{"default":"hf_...","audio":""},"token_env":{"video":"HF_TOKEN_VIDEO"},"endpoint","proxy","timeout_seconds"}` - an empty token removes it |
| POST | `/models/access/test` | `{"model_id"?}` who am I on Hugging Face, can I reach this model? Errors come with an explanation |

### Training and results
| Method | Path | What it does |
|---|---|---|
| POST | `/training/preflight` | Same body as `/training`: checks (`ok`/`info`/`warn`/`error`, each with a fix) and a summary. Nothing starts |
| POST | `/training` *(admin)* | `{"data_type":"video","datasets":["hackathon-train"],"pretrained_model":"clip-vit-base-patch32"|"none","model_source":"auto|local|online","max_per_class":null,"if_model_fails":"stop|continue","robustness_check":false}` → Job. Refused with the failed checks if pre-flight has an error |
| GET | `/detectors` | Every data type: trained?, AUC, accuracy, F1, algorithms, pretrained model |
| GET | `/detectors/{type}` | Model card, validation, robustness, summary |
| GET | `/detectors/{type}/dataset-summary` | Training files and averages per class |
| GET | `/detectors/{type}/charts/{name}` | PNG: roc, confusion, score_histogram, model_comparison, feature_importance, embedding_map |
| DELETE | `/detectors/{type}` *(admin)* | Delete a trained detector |

### Analyse one file
| Method | Path | What it does |
|---|---|---|
| POST | `/analyses` | Multipart: `file`, `data_type` (auto/video/image/audio/text), `heatmap` → p_fake, verdict, evidence, signals, frame scores, image URLs |
| GET | `/analyses`, `/analyses/{id}` | Recent results / one result |
| GET | `/analyses/{id}/images/{name}` | Evidence PNG (shap, frames, heatmap, heatmap_input, audio) |
| DELETE | `/analyses/{id}` | Delete |

### Projects
| Method | Path | What it does |
|---|---|---|
| POST | `/projects` | `{"name","description","data_type","tags"}` |
| GET | `/projects?q=&tag=&data_type=` | List / search |
| GET / PATCH / DELETE | `/projects/{id}` | Details (files, runs, reports) / change / delete |
| GET / POST | `/projects/{id}/files` | List / multipart upload of small files |
| DELETE | `/projects/{id}/files/{name}` | Remove a file |
| POST | `/projects/{id}/import` | `{"source":"dataset","dataset":"<id>"}` copy a dataset, or `{"source":"path","path":"D:/..."}` *(admin)* → Job |
| POST | `/projects/{id}/runs` | `{"report_formats":["pdf","docx","pptx","xlsx","csv"]}` predict every file → Job |

### Batch predictions
| Method | Path | What it does |
|---|---|---|
| POST | `/predictions` | `{"source":"datasets|project|folder","datasets":["<id>"],"data_types"?:["video"],"project_id"?,"folder"?,"report_formats"?}` → Job (`job.id` = run id) |
| POST | `/predictions/upload?report_formats=csv` | Multipart: a few files, predicted at once → Job |
| GET | `/predictions?project_id=&status=` | Runs |
| GET | `/predictions/{run_id}` | Checks, every row, files |
| GET | `/predictions/{run_id}/files/predictions.csv` | The submission file (`filename,p_fake`) |
| DELETE | `/predictions/{run_id}` | Delete a run |

### Reports (stored by date)
| Method | Path | What it does |
|---|---|---|
| GET | `/reports?date_from=&date_to=&project_id=&format=&q=` | Search |
| GET | `/reports/calendar` | Number of reports per day |
| GET | `/reports/formats` | pdf, docx, pptx, xlsx, csv and the defaults |
| POST | `/reports` | `{"run_id","formats",["title"]}` export a finished run again → report (with `job_id`) |
| GET | `/reports/{id}` | Status (generating/ready/failed) and files |
| GET | `/reports/{id}/files/{name}` | Download `report.pdf`, `report.docx`, `report.pptx`, `report.xlsx`, `report.csv` (the submission file predictions.csv is under `/predictions/{run}/files/`) |
| DELETE | `/reports/{id}` | Delete |

### Jobs
| Method | Path | What it does |
|---|---|---|
| GET | `/jobs?kind=&limit=` | Recent jobs |
| GET | `/jobs/{id}` | State and progress |
| GET | `/jobs/{id}/log?offset=0` | Log text from `offset`; returns the next `offset` |
| POST | `/jobs/{id}/cancel` | Cancel (your own jobs; admins any) |

## Using the API

### From the command line with curl (Windows PowerShell: use `curl.exe`)
```bash
# 1. log in and keep the token
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login -H "Content-Type: application/json" \
        -d '{"username":"admin","password":"YOUR_PASSWORD"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
H="Authorization: Bearer $TOKEN"

# 2. training data from a folder on the server computer, then train
curl -s -X POST http://localhost:8000/api/v1/datasets -H "$H" -H "Content-Type: application/json" \
     -d '{"name":"Hackathon train","data_type":"video"}'          # id: hackathon-train
curl -s -X POST http://localhost:8000/api/v1/datasets/hackathon-train/import -H "$H" -H "Content-Type: application/json" \
     -d '{"path":"/home/me/hackathon/training_zips"}'
curl -s -X POST http://localhost:8000/api/v1/training/preflight -H "$H" -H "Content-Type: application/json" \
     -d '{"data_type":"video","datasets":["hackathon-train"]}'   # what is fine, what to fix
curl -s -X POST http://localhost:8000/api/v1/training -H "$H" -H "Content-Type: application/json" \
     -d '{"data_type":"video","datasets":["hackathon-train"]}'
curl -s http://localhost:8000/api/v1/jobs/<JOB_ID> -H "$H"

# 3. test: a project, its files, a run with reports
curl -s -X POST http://localhost:8000/api/v1/projects -H "$H" -H "Content-Type: application/json" -d '{"name":"Hackathon test"}'
curl -s -X POST http://localhost:8000/api/v1/projects/<PROJECT_ID>/files -H "$H" -F "files=@test.zip"
curl -s -X POST http://localhost:8000/api/v1/projects/<PROJECT_ID>/runs -H "$H" -H "Content-Type: application/json" \
     -d '{"report_formats":["pdf","xlsx","csv"]}'
curl -s -o predictions.csv http://localhost:8000/api/v1/predictions/<RUN_ID>/files/predictions.csv -H "$H"

# one file
curl -s -X POST http://localhost:8000/api/v1/analyses -H "$H" -F "file=@clip.mp4" -F "data_type=auto"
```

### With the CLI client (works on any computer with Python, no installation)
```bash
python client/aivd_client.py login --user admin
python client/aivd_client.py model-token                      # saves a Hugging Face token (hidden prompt), then: model-test
python client/aivd_client.py train-from "D:/hackathon/training_zips" --dataset hackathon-train --data-type video --wait
python client/aivd_client.py preflight --dataset hackathon-train --data-type video
python client/aivd_client.py test-from "D:/hackathon/test.zip" --project "Hackathon test" --formats pdf,docx,xlsx,csv
python client/aivd_client.py analyse clip.mp4
python client/aivd_client.py reports --date 2026-12-16
python client/aivd_client.py --help
```
`train-from` / `test-from` upload from your computer (chunked, any size); add `--server-path`
when the path is on the server computer. Set `AIVD_SERVER=http://host:port` for a remote server.

### With Postman
1. *Import* → `docs/postman_collection.json`.
2. In the collection's *Variables*, set `baseUrl` (default `http://localhost:8000/api/v1`),
   `username` and `password`.
3. Run **Authentication → Log in (JSON)** once: its test script saves the token into the `token`
   variable, which every other request uses as its Bearer token.
4. For uploads, open the request's *Body → form-data* and choose the file.

### With Python
```python
import requests
B = "http://localhost:8000/api/v1"
tok = requests.post(f"{B}/auth/login", json={"username": "admin", "password": "..."}).json()["access_token"]
H = {"Authorization": f"Bearer {tok}"}
print(requests.post(f"{B}/analyses", headers=H, files={"file": open("clip.mp4", "rb")}).json()["verdict"])
```

## Profile (v3.5)

| Method | Path | What it does |
|---|---|---|
| GET | `/api/v1/auth/profile` | your details, role help, counts (datasets, jobs, reports, sessions), security facts and your last 25 actions |
| PATCH | `/api/v1/auth/profile` | change `full_name`, `email`, `job_title`, `organisation`, `bio`, `timezone`, `avatar_color` and `prefs` (`theme`, `accent`, `formats`, `page_size`). The role cannot be changed here |

Datasets: `POST /datasets` takes `purpose` (`train` or `test`); `GET /datasets?purpose=train|test`; `PATCH /datasets/{id}` can change the tag. `POST /datasets/{id}/import` takes `max_per_class` for a partial import and imports everything when it is left out.
