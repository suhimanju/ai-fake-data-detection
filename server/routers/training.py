"""Train a detector for one data type (background job). Results appear under /detectors/{data_type}."""
from fastapi import APIRouter, Depends, HTTPException, status

from aivd import model_registry
from aivd.config import get_settings
from aivd.preflight import preflight

from .. import datasets as lib
from .. import jobs, security
from ..schemas import Job, TrainingRequest
from ..storage import get_storage

router = APIRouter(prefix="/training", tags=["Training"])


@router.post("/preflight", summary="Check a training setup before starting it (what is fine, what to fix)")
def check(body: TrainingRequest, user=Depends(security.current_user)):
    """Returns a list of checks, each 'ok', 'info', 'warn' or 'error' with advice on what to do. 'ok' in the answer
    is false when something blocks the training. Nothing is started and nothing is changed."""
    ids = body.dataset_ids()
    for d in ids:
        lib.valid_id(d)
    return preflight(ids, body.data_type, body.pretrained_model, body.model_source, body.max_per_class,
                     body.if_model_fails)


@router.post("", response_model=Job, status_code=202, summary="Start training (returns a job to follow)")
def start_training(body: TrainingRequest, user=Depends(security.require("train.run"))):
    """Sorts the chosen datasets, extracts the measurements, compares the algorithms with cross-validation,
    trains the final detector and writes the validation results and charts. Follow it with GET /jobs/{id}.
    Call POST /training/preflight first to see what the app thinks of the setup."""
    s = get_settings()
    if body.data_type not in s.modality_specs:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"data type '{body.data_type}' is switched off in settings")
    ids = body.dataset_ids()
    if not ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "choose at least one dataset (datasets: [\"<id>\"]) - "
                            "create one and add labelled files first")
    for d in ids:
        lib.require(d)
    lib.require_purpose(ids, "train")
    model_id = body.pretrained_model or model_registry.default_for(body.data_type) or "none"
    if model_id != "none":
        try:
            m = model_registry.get(model_id)
        except KeyError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
        if body.data_type not in m["data_types"]:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"{model_id} is for {', '.join(m['data_types'])}, not {body.data_type}")
        if body.model_source == "local" and not model_registry.is_local(model_id):
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"{model_id} has no local copy yet - download or import it first, or use model_source "
                                "'online'")
    pf = preflight(ids, body.data_type, model_id, body.model_source, body.max_per_class, body.if_model_fails)
    if not pf["ok"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"message": "training cannot start: " + "; ".join(
            c["title"] for c in pf["checks"] if c["level"] == "error"), "checks": pf["checks"]})
    args = ["-m", "tools.train", "--datasets", ",".join(ids), "--modality", body.data_type,
            "--embedding-model", model_id, "--model-source", body.model_source, "--if-model-fails", body.if_model_fails]
    if body.max_per_class:
        args += ["--max-per-class", str(body.max_per_class)]
    params = body.model_dump(exclude={"dataset"}) | {"pretrained_model": model_id, "datasets": ids}

    def pre(log):
        for d in ids:
            n = get_storage().sync_down(f"data/raw/{d}")
            if n:
                log(f"downloaded {n} files of {d} from object storage")
    return jobs.start("training", args, params, user["username"], pre=pre)


def chain_robustness(job: dict):
    """After a successful training with robustness_check=true, start the robustness job."""
    p = job.get("params", {})
    if job["kind"] == "training" and job["status"] == "succeeded" and p.get("robustness_check") \
            and p.get("data_type") in ("video", "image"):
        jobs.start("robustness", ["-m", "tools.robustness_check", "--modality", p["data_type"]],
                   {"data_type": p["data_type"], "after_job": job["id"]}, job["user"])


jobs.on_finish(chain_robustness)
