"""
Trained detectors (one per data type, made by a training job): the hackathon's dataset summary,
approach (model card) and validation results, plus the charts.
"""
import shutil

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from aivd.config import get_settings

from .. import engine, jobs, security
from ..schemas import DataType, Message
from ..util import inside, read_json

router = APIRouter(prefix="/detectors", tags=["Trained detectors and results"])
CHARTS = ["roc", "confusion", "score_histogram", "model_comparison", "feature_importance", "embedding_map",
          "calibration", "cost_curve"]


def _brief(m: str) -> dict:
    s = get_settings()
    d = s.models_dir_for(m)
    v = read_json(d / "validation.json")
    card = read_json(d / "model_card.json", {}) or {}
    out = {"data_type": m, "trained": (d / "detector.joblib").exists()}
    if v and out["trained"]:
        c = v["results"]["combined"]
        out.update(trained_at=v["trained_at"], dataset=v["data"], datasets=v.get("datasets") or [v["data"]], n_files=v["n_videos"], n_real=v["n_real"],
                   n_ai=v["n_ai"], cv_folds=v["cv_folds"], note=v.get("note", ""),
                   auc=c["AUC"], accuracy=c["Accuracy"], f1=c["F1"], log_loss=c["LogLoss"],
                   forensic_algorithm=v["selected"]["forensic"], embedding_algorithm=v["selected"]["embedding"],
                   weight_forensic=v["selected"]["weight_forensic"],
                   pretrained_model=(card.get("pretrained_model") or {}).get("id"),
                   charts=[c for c in CHARTS if (d / f"{c}.png").exists()],
                   robustness=(d / "robustness.json").exists())
    return out


@router.get("", summary="Every data type and whether a detector is trained, with its headline results")
def list_detectors(user=Depends(security.current_user)):
    return [_brief(m) for m in get_settings().enabled_modalities]


@router.get("/{data_type}", summary="Model card, validation results and robustness of one detector")
def get_detector(data_type: DataType, user=Depends(security.current_user)):
    d = get_settings().models_dir_for(data_type)
    if not (d / "detector.joblib").exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no {data_type} detector trained yet")
    from aivd.preflight import interpret
    v, card = read_json(d / "validation.json"), read_json(d / "model_card.json")
    return {"summary": _brief(data_type), "model_card": card,
            "validation": v, "robustness": read_json(d / "robustness.json"),
            "advice": interpret(v, card) if v else [],
            "results_summary_md": (d / "results_summary.md").read_text(encoding="utf-8")
            if (d / "results_summary.md").exists() else None}


@router.get("/{data_type}/dashboard", summary="Everything the Results page shows for one detector, in one call")
def dashboard(data_type: DataType, log_lines: int = Query(80, ge=0, le=400), user=Depends(security.current_user)):
    """Pipeline stages, headline numbers, the model leaderboard, the confusion counts, the strongest signals,
    the end of the training log and the chart names. Nothing needs a report to be downloaded."""
    d = get_settings().models_dir_for(data_type)
    if not (d / "detector.joblib").exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no {data_type} detector trained yet")
    v, card = read_json(d / "validation.json"), read_json(d / "model_card.json", {}) or {}
    sel, res = v["selected"], v["results"]
    c = res["combined"]
    sel_data = v.get("data_selection") or {}
    stages = [
        {"n": 1, "title": "Audit data", "ok": True,
         "detail": f"{v['n_videos']} files - {v['n_real']} real - {v['n_ai']} AI" + (" - partial set" if sel_data.get("partial") else "")},
        {"n": 2, "title": "Measure features", "ok": True,
         "detail": f"{card.get('n_scalar_features', '?')} measurements - {len(card.get('feature_plugins') or [])} plug-ins"},
        {"n": 3, "title": "Pretrained fingerprint", "ok": bool(card.get("pretrained_model")),
         "detail": (card.get("pretrained_model") or {}).get("id") or "none (forensic only)"},
        {"n": 4, "title": "Train and compare", "ok": True,
         "detail": f"{sel['forensic']}" + (f" + {sel['embedding']}" if sel.get("embedding") else "")},
        {"n": 5, "title": "Validate and blend", "ok": True,
         "detail": f"{v['cv_folds']}-fold CV - AUC {c['AUC']:.3f} - forensic weight {sel['weight_forensic']}" if v["cv_folds"]
         else "no cross-validation (too few files)"}]
    names = {"combined": "Blend (final)", "embedding": "Pretrained-model branch", "forensic": "Forensic branch",
             "forensic_no_meta": "Forensic without file properties"}
    board = [{"model": names.get(k, k), "final": k == "combined", **{m: r.get(m) for m in
             ("AUC", "Accuracy", "F1", "Precision", "Recall (TPR)", "LogLoss", "Brier")}} for k, r in res.items()]
    imp = []
    ip = d / "feature_importance.csv"
    if ip.exists():
        imp = pd.read_csv(ip).head(15).fillna("").to_dict(orient="records")
    tlog = ""
    if log_lines:
        for j in jobs.list_jobs("training", 40):
            if j["status"] == "succeeded" and (j.get("params") or {}).get("data_type") == data_type:
                tlog = "\n".join(jobs.log_text(j["id"])[0].splitlines()[-log_lines:])
                break
    from aivd.preflight import interpret
    return {"data_type": data_type, "trained_at": v["trained_at"], "note": v.get("note", ""), "stages": stages,
            "kpis": {"AUC": c["AUC"], "F1": c["F1"], "Accuracy": c["Accuracy"], "Brier": c.get("Brier"),
                     "LogLoss": c["LogLoss"], "n_files": v["n_videos"], "weight_forensic": sel["weight_forensic"],
                     "uncertain_share": c.get("Uncertain share"), "checkpoints": ["detector.joblib"] +
                     [f for f in ("model_card.json", "validation.json") if (d / f).exists()]},
            "leaderboard": board, "algorithms": v["algorithm_comparison"],
            "confusion": {k: c.get(k) for k in ("TP", "FP", "TN", "FN")}, "thresholds": v["threshold_table"],
            "importance": imp, "training_log": tlog, "charts": [x for x in CHARTS if (d / f"{x}.png").exists()],
            "advice": interpret(v, card), "pretrained_model": card.get("pretrained_model"),
            "verdict_thresholds": card.get("verdict_thresholds")}


@router.get("/{data_type}/dataset-summary", summary="The training files with their properties (dataset summary)")
def dataset_summary(data_type: DataType, user=Depends(security.current_user)):
    p = get_settings().models_dir_for(data_type) / "dataset_summary.csv"
    if not p.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "train this detector first")
    ds = pd.read_csv(p)
    num = [c for c in ["duration_s", "fps", "width", "height", "size_mb", "bitrate_kbps", "sample_rate", "chars"]
           if c in ds.columns]
    by = ds.groupby("label")[num].agg(["mean", "min", "max"]).round(2) if num else pd.DataFrame()
    averages = {lab: {f"{a}_{b}": float(by.loc[lab, (a, b)]) for a, b in by.columns} for lab in by.index} if num else {}
    return {"n_files": len(ds), "n_real": int((ds.label == "Real").sum()), "n_ai": int((ds.label == "AI").sum()),
            "averages_by_class": averages, "files": ds.fillna("").to_dict(orient="records")}


@router.get("/{data_type}/charts/{name}", summary="A results chart (PNG)",
            responses={200: {"content": {"image/png": {}}}})
def chart(data_type: DataType, name: str, user=Depends(security.current_user)):
    d = get_settings().models_dir_for(data_type)
    name = name.removesuffix(".png")
    if name not in CHARTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"chart must be one of {CHARTS}")
    p = inside(d, d / f"{name}.png")
    if not p.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chart not found - train the detector first")
    return FileResponse(p, media_type="image/png")


@router.delete("/{data_type}", response_model=Message, summary="Delete a trained detector (admin)")
def delete_detector(data_type: DataType, user=Depends(security.require("train.run"))):
    d = get_settings().models_dir_for(data_type)
    if not d.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "nothing to delete")
    for p in d.iterdir():
        if p.name != "feature_cache.joblib":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    engine.forget(data_type)
    return {"message": f"{data_type} detector deleted (the feature cache is kept to speed up the next training)"}
