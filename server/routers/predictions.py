"""
Batch predictions: score every file of the test set, the sample, a project or a folder on this
computer, write predictions.csv (header filename,p_fake; each file once; 0-1) and export the report
in the chosen formats. Each run has its own folder outputs/runs/<run_id>/; the newest
predictions.csv is also copied to outputs/predictions.csv for the hackathon submission.
"""
import shutil
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from aivd.config import get_settings

from .. import jobs, projects, reports, security
from ..config import API_PREFIX, get_server_settings
from ..db import get_db
from ..schemas import Job, Message, PredictionRequest, ReportFormat
from ..storage import get_storage
from ..util import inside, read_json, save_upload

router = APIRouter(prefix="/predictions", tags=["Batch predictions"])
MEDIA = {".csv": "text/csv", ".json": "application/json",
         ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".png": "image/png"}


def _runs() -> Path:
    return get_settings().output_dir / "runs"


def start_run(input_dir: Path, source: str, formats, user: dict, project_id=None, extra=None, pre=None,
              run_id=None, datasets=None, types=None) -> dict:
    """Start a prediction job. formats None = defaults from configs/server.json.
    datasets: dataset ids to score (instead of input_dir); types: only these data types."""
    try:
        fmts = reports.clean_formats(get_server_settings().report_formats if formats is None else formats)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    run_id = run_id or jobs.new_id()
    out = _runs() / run_id / "predictions.csv"
    word = bool(set(fmts) & reports.NEEDS_EVIDENCE)        # every export is rendered from the Word report
    src = ["--datasets", ",".join(datasets)] if datasets else ["--input", str(input_dir)]
    args = ["-m", "tools.predict", *src, "--output", str(out)] + ([] if word else ["--no-report"])
    if types:
        args += ["--types", ",".join(types)]
    return jobs.start("prediction", args, {"source": source, "formats": fmts, **({"datasets": list(datasets)} if datasets else {}),
                       **({"data_types": list(types)} if types else {}), **(extra or {})}, user["username"],
                      result={"run_id": run_id, "run_url": f"{API_PREFIX}/predictions/{run_id}"}, job_id=run_id,
                      project_id=project_id, pre=pre)


def _dataset_pre(*ids):
    def pre(log):
        for task in ids:
            n = get_storage().sync_down(f"data/raw/{task}")
            if n:
                log(f"downloaded {n} {task} files from object storage")
    return pre


@router.post("", response_model=Job, status_code=202, summary="Predict the test set, sample, a project or a folder (job)")
def start_prediction(body: PredictionRequest, user=Depends(security.current_user)):
    s = get_settings()
    if body.project_id and not projects.get(body.project_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    ids = list(body.datasets)
    if body.source in ("test", "sample") and not ids:
        ids = [body.source]                      # the fixed names of the first versions
    if body.source in ("datasets", "test", "sample"):
        if not ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "choose at least one dataset (datasets: [\"<id>\"])")
        from .. import datasets as lib
        ids = [lib.require(d.strip().lower())["id"] for d in ids]
        lib.require_purpose(ids, "test")
        types = list(body.data_types) or None
        return start_run(Path(", ".join(ids)), "datasets", body.report_formats, user, body.project_id,
                         {"datasets": ids, "data_types": types or []}, pre=_dataset_pre(*ids), datasets=ids, types=types)
    if body.source == "project":
        if not body.project_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "give project_id")
        pid = body.project_id
        if not projects.list_files(pid):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "this project has no files yet - upload some first")
        return start_run(projects.unpacked_dir(pid), "project", body.report_formats, user, pid,
                         pre=lambda log: projects.prepare_input(pid, log))
    if "data.all_owners" not in user["permissions"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin can read a folder on the server computer")
    if not body.folder or not Path(body.folder).expanduser().is_dir():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "give an existing folder")
    return start_run(Path(body.folder).expanduser(), "folder", body.report_formats, user, body.project_id,
                     {"folder": body.folder})


@router.post("/upload", response_model=Job, status_code=202, summary="Upload a few files and predict them (job)")
def upload_and_predict(files: list[UploadFile] = File(...), report_formats: list[ReportFormat] = Query(None),
                       project_id: str | None = None, user=Depends(security.current_user)):
    """For a handful of files. For big uploads (up to 20 GB) use /uploads into a project, then source=project."""
    run_id = jobs.new_id()
    inp = _runs() / run_id / "input"
    for up in files:
        save_upload(up, inp)
    return start_run(inp, "upload", report_formats, user, project_id, {"n_files": len(files)}, run_id=run_id)


ROWS_IN_RUN = 500
_CSV: dict = {}


def _read_csv(path: Path) -> pd.DataFrame:
    """predictions_detailed.csv, read once per change (a run of 100k files is not re-parsed for every page click)."""
    st = path.stat()
    key = str(path)
    hit = _CSV.get(key)
    if hit and hit[0] == (st.st_size, st.st_mtime_ns):
        return hit[1]
    df = pd.read_csv(path)
    if len(_CSV) >= 6:
        _CSV.pop(next(iter(_CSV)))
    _CSV[key] = ((st.st_size, st.st_mtime_ns), df)
    return df


def _files(d: Path) -> list[dict]:
    out = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and "input" not in p.relative_to(d).parts and "snapshots" not in p.relative_to(d).parts \
                and p.suffix in MEDIA:
            rel = p.relative_to(d).as_posix()
            out.append({"name": rel, "size_kb": round(p.stat().st_size / 1e3, 1),
                        "url": f"{API_PREFIX}/predictions/{d.name}/files/{rel}"})
    return out


@router.get("", summary="Prediction runs, newest first (filter by project or status)")
def list_runs(project_id: str | None = None, status_: str | None = Query(None, alias="status"), limit: int = 50,
              user=Depends(security.current_user)):
    out = []
    for j in jobs.list_jobs("prediction", limit, project_id=project_id, status=status_):
        run = get_db().get("runs", j["id"]) or {}
        out.append({"run_id": j["id"], "status": j["status"], "progress": j.get("progress"), "created": j["created"],
                    "source": j["params"].get("source"), "datasets": j["params"].get("datasets", []), "project_id": j.get("project_id"), "user": j["user"],
                    "formats": j["params"].get("formats", []), "n_files": run.get("n_files"),
                    "verdict_counts": run.get("verdict_counts"), "all_checks_passed": run.get("all_checks_passed"),
                    "report_id": (j.get("result") or {}).get("report_id")})
    return out


@router.get("/{run_id}", summary="One run: the checks, the rows and the files to download")
def get_run(run_id: str, user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    job = jobs.get(run_id)
    if not d.exists() and not job:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found")
    rows, n_rows = [], 0
    det = d / "predictions_detailed.csv"
    if det.exists():
        df = _read_csv(det)
        n_rows = len(df)
        df = df.head(ROWS_IN_RUN)           # big runs: use /items (paged, searchable) for the rest
        keep = [c for c in ["filename", "type", "p_fake", "p_forensic", "p_embedding", "verdict", "note"] if c in df.columns]
        rows = df[keep].astype(object).where(df[keep].notna(), None).to_dict(orient="records")
    return {"run_id": run_id, "job": job, "report": read_json(d / "predictions_report.json"),
            "rows": rows, "n_rows": n_rows, "rows_truncated": n_rows > len(rows), "files": _files(d) if d.exists() else []}


def _hist(values, bins=10):
    counts = [0] * bins
    for x in values:
        counts[min(bins - 1, int(max(0.0, min(1.0, float(x))) * bins))] += 1
    return [{"from": round(i / bins, 2), "to": round((i + 1) / bins, 2), "count": c} for i, c in enumerate(counts)]


@router.get("/{run_id}/analysis", summary="The analysis of a run, ready to show in the app (no report download needed)")
def run_analysis(run_id: str, user=Depends(security.current_user)):
    """Totals, verdict split, score histogram, per-type results, the checks, the models used and their validation,
    and which files have a full evidence page."""
    d = inside(_runs(), _runs() / run_id)
    det = d / "predictions_detailed.csv"
    if not det.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this run has no results (yet)")
    df = _read_csv(det)
    rep = read_json(d / "predictions_report.json", {}) or {}
    s = get_settings()
    vc = df["verdict"].value_counts().to_dict()
    by_type = {}
    for m, g in df.groupby("type"):
        by_type[m] = {"n": int(len(g)), "mean_p": round(float(g["p_fake"].mean()), 4),
                      "verdicts": g["verdict"].value_counts().to_dict()}
    models = {}
    for m in by_type:
        v = read_json(s.models_dir_for(m) / "validation.json")
        if v:
            c = v["results"]["combined"]
            models[m] = {"forensic": v["selected"]["forensic"], "embedding": v["selected"]["embedding"],
                         "AUC": c["AUC"], "Accuracy": c["Accuracy"], "F1": c["F1"], "trained_at": v["trained_at"],
                         "n_train": v["n_videos"]}
    ev = read_json(d / "report" / "evidence.json", {}) or {}
    return {"run_id": run_id, "created": rep.get("created"), "source": rep.get("source"), "datasets": rep.get("datasets"),
            "n_files": int(len(df)), "verdicts": vc, "mean_p": round(float(df["p_fake"].mean()), 4),
            "histogram": _hist(df["p_fake"]), "by_type": by_type, "models": models, "checks": rep.get("checks"),
            "all_checks_passed": rep.get("all_checks_passed"), "seconds": rep.get("seconds"),
            "thresholds": {"real_below": s.verdict["real_below"], "ai_above": s.verdict["ai_above"]},
            "overlap_with_training": rep.get("overlap_with_training"), "labelled_eval": rep.get("labelled_eval"),
            "not_scored": rep.get("not_scored", []), "evidence_for": [e["filename"] for e in ev.get("files", [])],
            "has_report": bool(list((d / "report").glob("*.docx"))) if (d / "report").exists() else False}


@router.get("/{run_id}/items", summary="Predictions of a run: search, filter by verdict or type, sort, page")
def run_items(run_id: str, verdict: str | None = None, data_type: str | None = None, q: str | None = None,
              sort: str = Query("p_fake", pattern="^(p_fake|filename|verdict|type)$"), desc: bool = True,
              limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    det = d / "predictions_detailed.csv"
    if not det.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this run has no results (yet)")
    df = _read_csv(det)
    if verdict:
        df = df[df["verdict"] == verdict]
    if data_type:
        df = df[df["type"] == data_type]
    if q:
        df = df[df["filename"].str.contains(q, case=False, regex=False)]
    df = df.sort_values(sort, ascending=not desc)
    keep = [c for c in ["filename", "type", "p_fake", "p_forensic", "p_embedding", "verdict", "note", "seen_in_training"]
            if c in df.columns]
    page = df[keep].iloc[offset:offset + limit]
    return {"total": int(len(df)), "items": page.astype(object).where(page.notna(), None).to_dict(orient="records")}


@router.get("/{run_id}/evidence", summary="The full evidence of ONE file of a run (drivers, frames, heatmap, summary)")
def run_evidence(run_id: str, filename: str, user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    ev = read_json(d / "report" / "evidence.json", {}) or {}
    hit = next((e for e in ev.get("files", []) if e["filename"] == filename), None)
    row = None
    det = d / "predictions_detailed.csv"
    if det.exists():
        df = _read_csv(det)
        r = df[df["filename"] == filename]
        if len(r):
            row = r.iloc[0].astype(object).where(r.iloc[0].notna(), None).to_dict()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found in this run")
    base = f"{API_PREFIX}/predictions/{run_id}/files/report/"
    out = {"row": row, "evidence": hit}
    if hit:
        out["urls"] = {k: base + hit[k] for k in ("snapshot", "heat") if hit.get(k)}
        out["top_frames"] = [{"rank": i + 1, "frame": t["frame"], "p_frame": t["p"], "url": base + t["image"]}
                             for i, t in enumerate(hit.get("tops", []))]
    return out


@router.get("/{run_id}/gallery", summary="Snapshots of a run: one picture per file that has evidence (heatmap of its most suspicious frame)")
def run_gallery(run_id: str, verdict: str | None = None, limit: int = Query(60, ge=1, le=300), offset: int = Query(0, ge=0),
                user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    ev = read_json(d / "report" / "evidence.json", {}) or {}
    det = d / "predictions_detailed.csv"
    rows = {}
    if det.exists():
        df = _read_csv(det)
        rows = {r["filename"]: r for r in df.astype(object).where(df.notna(), None).to_dict(orient="records")}
    base = f"{API_PREFIX}/predictions/{run_id}/files/report/"
    items = []
    for e in ev.get("files", []):
        r = rows.get(e["filename"], {})
        if verdict and r.get("verdict") != verdict:
            continue
        pic = e.get("heat") or e.get("snapshot")
        if pic:
            items.append({"filename": e["filename"], "verdict": r.get("verdict"), "p_fake": r.get("p_fake"),
                          "type": r.get("type"), "peak_frame": e.get("peak_frame"), "url": base + pic})
    items.sort(key=lambda x: -(x["p_fake"] or 0))
    return {"total": len(items), "items": items[offset:offset + limit]}


@router.get("/{run_id}/files/{name:path}", summary="Download predictions.csv or another file of the run")
def download(run_id: str, name: str, user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    p = inside(d, d / name)
    if not p.is_file() or p.suffix not in MEDIA:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return FileResponse(p, media_type=MEDIA[p.suffix], filename=p.name)


@router.delete("/{run_id}", response_model=Message, summary="Delete a run and its files")
def delete_run(run_id: str, user=Depends(security.current_user)):
    d = inside(_runs(), _runs() / run_id)
    j = jobs.get(run_id)
    if j and j["status"] in ("queued", "running"):
        raise HTTPException(status.HTTP_409_CONFLICT, "the run is still going - cancel it first")
    if d.exists():
        shutil.rmtree(d)
    get_storage().delete_prefix(f"outputs/runs/{run_id}")
    get_db().delete("runs", run_id)
    return {"message": "run deleted (its exported reports are kept)"}


def publish_latest(job: dict):
    """Copy the newest successful predictions.csv to outputs/predictions.csv (the file to submit)."""
    if job["kind"] == "prediction" and job["status"] == "succeeded":
        src = _runs() / job["id"] / "predictions.csv"
        if src.exists():
            shutil.copy2(src, get_settings().output_dir / "predictions.csv")


jobs.on_finish(publish_latest)
