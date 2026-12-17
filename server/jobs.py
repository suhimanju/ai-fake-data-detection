"""
Background jobs: long tasks (training, batch predictions, model downloads, report exports) run as
separate Python processes so the server stays responsive. A job's state is a document in the
database collection "jobs"; its full log is kept in server_data/jobs/<job_id>/log.txt.

Heavy jobs (training, predictions) run in the order they were started, as many at a time as
configs/server.json -> scaling: three lanes (training, prediction, light), each sized by a number or "auto" from the CPU cores,
so a long training never blocks a prediction, a sort, a download or an export. Each job remembers the server (node) that runs it, so several servers can
share one database.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aivd.config import PROJECT_DIR

from .db import get_db
from .config import get_server_settings

HEAVY = {"training", "prediction", "robustness"}
# Three separate lanes, so one long job never blocks a different kind of work:
#   training   : training, robustness check           (memory hungry: 1 at a time by default)
#   prediction : predictions, project runs            (run next to a training job)
#   light      : sorting, imports, downloads, exports (always answer quickly)
LANE = {"training": "training", "robustness": "training", "prediction": "prediction"}
_pools: dict[str, ThreadPoolExecutor] = {}     # created on first use, sized from configs/server.json -> scaling


def lane_of(kind: str) -> str:
    return LANE.get(kind, "light")


def lane_sizes() -> dict:
    s = get_server_settings()
    return {"training": s.training_jobs, "prediction": s.prediction_jobs, "light": s.light_jobs}


def _pool(lane: str) -> ThreadPoolExecutor:
    with _lock:
        if lane not in _pools:
            _pools[lane] = ThreadPoolExecutor(max_workers=max(1, lane_sizes()[lane]), thread_name_prefix=f"job-{lane}")
        return _pools[lane]


def thread_budget(lane: str) -> int:
    """CPU threads one job may use, so parallel jobs share the cores instead of fighting over them."""
    cores = os.cpu_count() or 2
    if lane == "light":
        return max(1, min(2, cores // 2))
    sizes = lane_sizes()
    return max(1, cores // max(1, sizes["training"] + sizes["prediction"]))


def queue_state() -> dict:
    """For the UI: per lane how many run, how many wait, and the lane's size."""
    out = {l: {"size": n, "running": 0, "queued": 0} for l, n in lane_sizes().items()}
    for j in get_db().find("jobs", {"status": {"$in": ["queued", "running"]}}):
        if j.get("node") not in (None, get_server_settings().node):
            continue
        out[lane_of(j["kind"])][j["status"]] += 1
    return out


_procs: dict[str, subprocess.Popen] = {}
_lock = threading.Lock()
_listeners = []                      # callables(job) run after a job finishes (e.g. reload models)
PROGRESS = re.compile(r"\[\s*(\d+)/(\d+)\]")
STEP = re.compile(r"STEP (\d+)/(\d+)\s+(.*)")


def _dir(job_id: str) -> Path:
    return get_server_settings().jobs_dir / job_id


def _write(job: dict):
    _dir(job["id"]).mkdir(parents=True, exist_ok=True)
    db = get_db()
    if db.get("jobs", job["id"]) is None:
        db.insert("jobs", job)
    else:
        db.update("jobs", job["id"], {k: v for k, v in job.items() if k != "id"})


def _set(job_id: str, **fields):
    get_db().update("jobs", job_id, fields)


def get(job_id: str) -> dict | None:
    return get_db().get("jobs", job_id)


def list_jobs(kind: str | None = None, limit: int = 50, project_id: str | None = None,
              status: str | None = None) -> list[dict]:
    flt = {k: v for k, v in (("kind", kind), ("project_id", project_id), ("status", status)) if v}
    return get_db().find("jobs", flt, sort="created", desc=True, limit=limit)


def data_type_of(job: dict) -> str | None:
    """What the job works on: video, image, audio, text, or mixed (a dataset or a run holding more than one kind).
    None for jobs that are not about data (model downloads, report exports)."""
    from . import datasets as lib
    p = job.get("params") or {}
    if job.get("kind") in ("model_download", "model_import"):
        return None
    t = p.get("data_type")
    if t and t != "auto":
        return t
    found = set(p.get("data_types") or [])
    ids = [i for i in (p.get("datasets") or [p.get("dataset") or p.get("task")]) if i]
    for i in ids:
        try:
            d = lib.get(i, create_legacy=False)
            if not d:
                continue
            kinds = {m for m, c in lib._manifest_facts(i)["counts"].items() if sum(c.values()) > 0}
            found |= kinds or ({d["data_type"]} if d.get("data_type") not in (None, "auto") else set())
        except Exception:  # noqa: BLE001  (a label must never break the job list)
            continue
    if len(found) == 1:
        return next(iter(found))
    return "mixed" if found or (ids and not found) else None


def with_type(job: dict | None) -> dict | None:
    """The job record plus a `data_type` field for the lists and the job page."""
    if job is None:
        return None
    if job.get("kind") == "report_export":          # a report export is tagged like the prediction run it reports on
        p = dict(job.get("params") or {})
        if not p.get("datasets") and p.get("run_id"):
            src = get(p["run_id"]) or {}
            sp = src.get("params") or {}
            if sp.get("datasets"):
                p["datasets"] = sp["datasets"]
            elif sp.get("source"):
                p["source_label"] = sp["source"]
        job = {**job, "params": p}
    return {**job, "data_type": data_type_of(job)}


def log_text(job_id: str, offset: int = 0) -> tuple[str, int]:
    f = _dir(job_id) / "log.txt"
    if not f.exists():
        return "", 0
    with open(f, "rb") as fh:
        fh.seek(offset)
        data = fh.read()
    return data.decode("utf-8", errors="replace"), offset + len(data)


def on_finish(fn):
    _listeners.append(fn)


def recover_after_restart():
    """Jobs of THIS server that were queued or running when it stopped are marked as interrupted
    (jobs of other servers sharing the database are left alone)."""
    node = get_server_settings().node
    for j in get_db().find("jobs", {"status": {"$in": ["queued", "running"]}}):
        if j.get("node") not in (None, node):
            continue
        _set(j["id"], status="failed", finished=time.strftime("%Y-%m-%d %H:%M:%S"),
             error="the server was stopped while this job was running - start it again")


def _progress(job: dict, line: str):
    m = STEP.search(line)
    if m:
        job["step"] = f"Step {m.group(1)}/{m.group(2)}: {m.group(3).strip()}"
        job["progress"] = max(job.get("progress", 0), round((int(m.group(1)) - 1) / int(m.group(2)), 3))
    m = PROGRESS.search(line)
    if m and int(m.group(2)) > 0:
        frac = int(m.group(1)) / int(m.group(2))
        if job["kind"] == "training":       # feature extraction is step 3 of 6
            frac = 2 / 6 + frac / 6
        job["progress"] = round(max(job.get("progress", 0), min(frac, 0.99)), 3)


def _run(job_id: str, cmd: list[str], env_extra: dict, pre=None):
    job = get(job_id)
    if job["status"] == "cancelled":
        return
    if pre is not None:                   # e.g. download the files from object storage first
        _set(job_id, status="running", step="preparing files")
        try:
            with open(_dir(job_id) / "log.txt", "a", encoding="utf-8") as fh:
                pre(lambda msg: (fh.write(msg + "\n"), fh.flush()))
        except Exception as e:  # noqa: BLE001
            _set(job_id, status="failed", error=f"preparing the files failed: {e}",
                 finished=time.strftime("%Y-%m-%d %H:%M:%S"))
            return
    job.update(status="running", started=time.strftime("%Y-%m-%d %H:%M:%S"), progress=0.0)
    _set(job_id, status="running", started=job["started"], progress=0.0)
    n = str(thread_budget(lane_of(job["kind"])))
    threads = {k: os.environ.get(k, n) for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")}
    env = {**os.environ, **threads, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", **env_extra}
    log = _dir(job_id) / "log.txt"
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"$ {' '.join(cmd[1:])}\n")
        fh.flush()
        try:
            p = subprocess.Popen(cmd, cwd=str(PROJECT_DIR), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 env=env, text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            _set(job_id, status="failed", error=str(e), finished=time.strftime("%Y-%m-%d %H:%M:%S"))
            return
        with _lock:
            _procs[job_id] = p
        last_save = 0.0
        for line in p.stdout:
            fh.write(line)
            fh.flush()
            _progress(job, line)
            if time.time() - last_save > 1.0:
                cur = get(job_id)
                if cur and cur["status"] == "cancelled":
                    break
                _set(job_id, progress=job.get("progress", 0), step=job.get("step"))
                last_save = time.time()
        code = p.wait()
        with _lock:
            _procs.pop(job_id, None)
    cur = get(job_id) or job
    if cur["status"] == "cancelled":
        job.update(status="cancelled", step="cancelled")
    elif code == 0:
        job.update(status="succeeded", progress=1.0, step="finished")
    else:
        tail = log_text(job_id)[0].strip().splitlines()[-6:]
        job.update(status="failed", error=" | ".join(tail) or f"exit code {code}", exit_code=code, step="failed")
    job["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    fields = {k: job.get(k) for k in ("status", "progress", "step", "error", "finished", "exit_code")}
    if job.get("kind") == "prediction" and (job.get("params") or {}).get("formats"):
        # the report export is started by a listener and its id is stored on the job: show "succeeded" only after that,
        # so a page that reads the finished job always finds the report id
        job = {**(get(job_id) or job), **fields}
        for fn in _listeners:
            try:
                fn(job)
            except Exception as e:  # noqa: BLE001
                print(f"[warning] job listener failed: {e}")
        _set(job_id, **fields)
        return
    _set(job_id, **fields)
    job = get(job_id)
    for fn in _listeners:
        try:
            fn(job)
        except Exception as e:  # noqa: BLE001
            print(f"[warning] job listener failed: {e}")


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def start(kind: str, args: list[str], params: dict, user: str, result: dict | None = None,
          env: dict | None = None, job_id: str | None = None, project_id: str | None = None,
          pre=None) -> dict:
    """args: the python command line after 'python', e.g. ['-m', 'tools.train', '--data', 'train']."""
    job_id = job_id or new_id()
    lane = lane_of(kind)
    ahead = sum(1 for j in get_db().find("jobs", {"status": {"$in": ["queued", "running"]}})
                if lane_of(j["kind"]) == lane and j.get("node") in (None, get_server_settings().node))
    waits = ahead >= lane_sizes()[lane]
    job = {"id": job_id, "kind": kind, "status": "queued", "params": params, "user": user,
           "created": time.strftime("%Y-%m-%d %H:%M:%S"), "started": None, "finished": None,
           "progress": 0.0, "step": f"waiting in line ({ahead - lane_sizes()[lane] + 1} before it)" if waits else "starting",
           "error": None, "result": result or {}, "project_id": project_id, "node": get_server_settings().node}
    _write(job)
    (_dir(job_id) / "log.txt").write_text("", encoding="utf-8")
    pool = _pool(lane)
    pool.submit(_run, job_id, [sys.executable, *args], env or {}, pre)
    return job


def cancel(job_id: str) -> dict:
    job = get(job_id)
    if job is None:
        raise KeyError(job_id)
    if job["status"] in ("succeeded", "failed", "cancelled"):
        return job
    job.update(status="cancelled", finished=time.strftime("%Y-%m-%d %H:%M:%S"), error="cancelled by the user")
    _set(job_id, status="cancelled", finished=job["finished"], error=job["error"])
    with _lock:
        p = _procs.get(job_id)
    if p and p.poll() is None:
        p.terminate()
    return job


def busy() -> list[dict]:
    return get_db().find("jobs", {"status": {"$in": ["queued", "running"]}})


def set_result(job_id: str, **fields):
    """Merge fields into the job's result (used by listeners, e.g. the report ids)."""
    j = get(job_id)
    if j:
        _set(job_id, result={**(j.get("result") or {}), **fields})


def auto_download_models():
    """On server start: fetch the recommended free models that are missing, in one background job.
    Skipped when switched off in configs/models.json, in tests, or when it was tried less than 15 minutes ago (so a failed try, for example without internet, is retried soon)."""
    import os
    from aivd import model_registry
    cfg = model_registry.auto_settings()
    if not (cfg.get("enabled") and cfg.get("on_server_start")) or os.environ.get("AIVD_OFFLINE_TEST") == "1":
        return None
    missing = model_registry.missing_auto_models()
    if not missing:
        return None
    marker = model_registry.store_dir() / ".auto_download_tried"
    if marker.exists() and time.time() - marker.stat().st_mtime < 900:
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(time.strftime("%Y-%m-%d %H:%M:%S"))
    if any(j["kind"] == "model_download" for j in get_db().find("jobs", {"status": {"$in": ["queued", "running"]}})):
        return None
    return start("model_download", ["-m", "tools.model_tool", "auto"],
                 {"model_id": "all recommended", "models": missing, "automatic": True}, "system")
