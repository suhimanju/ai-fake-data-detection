"""
Training pre-flight check and the plain-language reading of a finished training.

preflight()  is shown on the Train page before anything is started: every check is ok, a warning (you can
             continue) or an error (training cannot start), each with what to do about it.
interpret()  turns validation.json into advice: can this model be trusted, and what to do next.
"""
from __future__ import annotations

import json
import shutil

from . import model_auth, model_registry
from .config import get_settings, training_guidance


def _c(level, title, detail="", fix=""):
    return {"level": level, "title": title, "detail": detail, "fix": fix}


_MAN: dict = {}


def _manifest(s, ds):
    """Counts and sizes from the sorted-data manifest. A manifest of a big dataset is a huge JSON file and this runs
    on every click of the Train page, so it is read once and again only when the file changes."""
    f = s.manifest_dir / f"{ds}_manifest.json"
    try:
        st = f.stat()
    except OSError:
        return None
    sig = (st.st_size, st.st_mtime_ns)
    hit = _MAN.get(str(f))
    if hit and hit[0] == sig:
        return hit[1]
    try:
        man = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    gb = {}
    for x in man.get("files", []):
        gb[x.get("type")] = gb.get(x.get("type"), 0) + x.get("bytes", 0)
    out = {"counts": man.get("counts") or {}, "bytes_by_type": gb}
    _MAN[str(f)] = (sig, out)
    return out


def preflight(datasets: list[str], data_type: str, model_id: str | None = None, model_source: str = "auto",
              max_per_class: int | None = None, if_model_fails: str = "continue") -> dict:
    s = get_settings()
    g = training_guidance()
    checks, per = [], {}
    tot = {"real": 0, "fake": 0, "unlabelled": 0}
    if data_type not in s.modality_specs:
        return {"ok": False, "checks": [_c("error", f"Data type '{data_type}' is switched off",
                                           fix="Enable it in configs/settings.json -> modalities.")], "summary": {}}
    if not datasets:
        checks.append(_c("error", "No training data chosen", "Training needs at least one dataset with real and AI-generated "
                         f"{data_type} files.", "Tick a dataset below, or add files with 'Add data'."))
    for ds in datasets:
        man = _manifest(s, ds)
        if man is None:
            checks.append(_c("warn", f"Dataset '{ds}' has not been sorted yet",
                             "The app does not know yet how many real and AI-generated files it holds.",
                             "Open Datasets and press 'Sort'. Training also sorts it first, so you can continue."))
            continue
        c = (man.get("counts") or {}).get(data_type) or {}
        if not isinstance(c, dict):
            c = {}
        per[ds] = {"real": c.get("real", 0), "fake": c.get("fake", 0), "unlabelled": c.get("unlabelled", 0)}
        for k in tot:
            tot[k] += per[ds][k]
        if not per[ds]["real"] and not per[ds]["fake"]:
            checks.append(_c("warn", f"'{ds}' has no labelled {data_type} files",
                             "Files without a real/fake label can be tested but not trained on.",
                             "Name the folders real / fake (or original / ai), add a labels.csv (filename,label), or "
                             "put real / fake in the file names; then 'Sort again'."))
    real, fake = tot["real"], tot["fake"]
    use_r = min(real, max_per_class) if max_per_class else real
    use_f = min(fake, max_per_class) if max_per_class else fake
    need = max(1, int(s.models.get("min_files_per_class", 1)))
    if datasets and per:
        if real < need or fake < need:
            checks.append(_c("error", "Not enough labelled files",
                             f"Found {real} real and {fake} AI-generated {data_type} files; at least {need} of each are needed.",
                             "Add more labelled data, or tick more datasets."))
        else:
            lo = min(use_r, use_f)
            if lo < g["min_files_per_class_warn"]:
                checks.append(_c("warn", f"Very small training set ({use_r} real, {use_f} AI)",
                                 "With so few files the scores are not meaningful: the model can only prove the app "
                                 "works, not detect fakes reliably.",
                                 f"For a real result use at least {g['recommended_files_per_class']} files of each class."))
            elif lo < g["recommended_files_per_class"]:
                checks.append(_c("warn", f"Small training set ({use_r} real, {use_f} AI)",
                                 "Results will vary a lot from run to run.",
                                 f"Aim for {g['recommended_files_per_class']}+ files of each class."))
            else:
                checks.append(_c("ok", f"Good amount of data ({use_r} real, {use_f} AI)"))
            if min(use_r, use_f) and max(use_r, use_f) / min(use_r, use_f) > g["imbalance_ratio_warn"]:
                checks.append(_c("warn", "The two classes are very unequal",
                                 f"{use_r} real against {use_f} AI-generated files.",
                                 "Use a partial set (files per class) so both classes have the same number."))
            folds = min(int(s.models["cv_folds"]), min(use_r, use_f))
            if folds < 2:
                checks.append(_c("warn", "No cross-validation possible",
                                 "A class has fewer than 2 files, so the scores cannot be checked honestly."))
            else:
                checks.append(_c("ok", f"{folds}-fold cross-validation will check the model honestly"))
        n_files = use_r + use_f
        total_gb = sum((_manifest(s, ds) or {}).get("bytes_by_type", {}).get(data_type, 0) for ds in datasets) / 1e9
        if n_files > g["large_dataset_files"] or total_gb > g["large_dataset_gb"]:
            checks.append(_c("warn", f"Large training set ({n_files} files, {total_gb:.1f} GB)",
                             "Training reads every file and may take a long time on a laptop.",
                             "Try a partial set first (for example "
                             f"{g['partial_default_per_class']} files per class), then train on everything when happy."))
    # the pretrained model
    mid = model_id or model_registry.default_for(data_type) or "none"
    if mid == "none":
        checks.append(_c("info", "No pretrained model: forensic measurements only",
                         "Faster and fully offline, but usually less accurate than using a pretrained model."))
    else:
        try:
            m = model_registry.get(mid)
        except KeyError as e:
            m = None
            checks.append(_c("error", "Unknown pretrained model", str(e), "Choose one from the list."))
        if m:
            if data_type not in m["data_types"]:
                checks.append(_c("error", f"{mid} is not for {data_type} data", fix="Choose a model for this data type."))
            elif model_registry.is_local(mid) and model_source != "online":
                checks.append(_c("ok", f"Model '{mid}': complete local copy found",
                                 "It is used as it is: nothing is downloaded and no internet is needed."))
            elif model_source == "local" and not model_registry.hf_cache_path(mid):
                why = model_registry.weights_problem(mid)
                checks.append(_c("error", f"Model '{mid}' has no usable local copy" + (f" ({why})" if why else ""),
                                 "You chose 'use my local copy', so nothing is downloaded.",
                                 "Press 'Download now' under the model (or Pretrained models -> Download), or choose "
                                 "'Local copy, or download once if missing'."))
            else:
                r = model_auth.resolve(mid, data_type)
                if model_registry.hf_cache_path(mid):
                    checks.append(_c("ok", f"Model '{mid}' is in the Hugging Face cache on this computer"))
                elif r["token"]:
                    checks.append(_c("info", f"Model '{mid}' will be downloaded from the internet (about "
                                     f"{m.get('approx_size_mb', '?')} MB)", f"Signed in with the token from {r['source']}."))
                else:
                    checks.append(_c("warn", f"Model '{mid}' must be downloaded and no access token is set",
                                     "Hugging Face may refuse or limit anonymous downloads ('unauthenticated').",
                                     "Settings -> Model access: paste a free token (huggingface.co/settings/tokens), then "
                                     "press Test. Or import the model from a folder."))
            if if_model_fails == "continue":
                checks.append(_c("info", "If the model cannot be loaded, training continues without it",
                                 "The model card will say so."))
    cur = s.models_dir_for(data_type) / "validation.json"
    if cur.exists():
        try:
            v = json.loads(cur.read_text(encoding="utf-8"))
            checks.append(_c("info", f"This replaces the current {data_type} model",
                             f"Trained {v.get('trained_at')} on {v.get('n_videos')} files ({v.get('data')})."))
        except ValueError:
            pass
    free = shutil.disk_usage(s.models_dir.parent).free / 1e9
    if free < 2:
        checks.append(_c("error", f"Only {free:.1f} GB of disk space is free", fix="Free some space first."))
    spf = g["seconds_per_file"].get(data_type, 3)
    est = round((use_r + use_f) * spf / 60, 1)
    if datasets and per and not any(c["level"] == "error" for c in checks):
        checks.append(_c("info", f"Estimated time: about {est:.0f} min" if est >= 1 else "Estimated time: under a minute",
                         "A rough guess for a laptop CPU; the first run is slower because the files are measured "
                         "once and then remembered."))
    checks.append(_c("info", "Keep some data back for testing",
                     "Do not test on the files you trained on: their scores look perfect but prove nothing.",
                     "Keep a separate dataset (or a partial split) for the Test page."))
    order = {"error": 0, "warn": 1, "ok": 2, "info": 3}
    checks.sort(key=lambda c: order[c["level"]])
    return {"ok": not any(c["level"] == "error" for c in checks), "checks": checks,
            "summary": {"real": real, "fake": fake, "unlabelled": tot["unlabelled"], "per_dataset": per,
                        "will_use_real": use_r, "will_use_fake": use_f, "estimated_minutes": est,
                        "model": mid, "data_type": data_type}}


def interpret(v: dict, card: dict | None = None) -> list[dict]:
    """Plain-language reading of a finished training (validation.json): [{level, title, detail}]."""
    out = []
    res = v.get("results", {})
    c = res.get("combined", {})
    n = v.get("n_videos", 0)
    auc, acc = c.get("AUC"), c.get("Accuracy")
    if not v.get("cv_folds"):
        out.append(_c("warn", "The scores were not cross-validated",
                      "They are measured on the training files themselves and mean nothing.", "Add more files per class."))
    elif n < 40:
        out.append(_c("warn", f"Only {n} training files", "A test run: the numbers may look good or bad by chance.",
                      "Use 50+ files of each class for a result you can trust."))
    if auc is not None and v.get("cv_folds"):
        if auc >= 0.99 and n < 200:
            out.append(_c("warn", f"AUC {auc:.2f} looks too good",
                          "A near-perfect score on a small set often means the model found a shortcut (for example "
                          "file size or resolution) or the same scene appears in several files.",
                          "Look at 'Forensic without file properties' below; test on a separate dataset."))
        elif auc >= 0.85:
            out.append(_c("ok", f"Strong separation (AUC {auc:.2f}, accuracy {acc:.0%})"))
        elif auc >= 0.7:
            out.append(_c("warn", f"Moderate separation (AUC {auc:.2f}, accuracy {acc:.0%})",
                          "Usable for triage, not for firm decisions.", "More data or a stronger pretrained model may help."))
        else:
            out.append(_c("error", f"Weak separation (AUC {auc:.2f})",
                          "The model is not much better than guessing.",
                          "Check that the real/fake labels are right, add more data, or use a pretrained model."))
    rs = v.get("results_random_split") or {}
    if rs and v.get("cv_folds"):
        gap = rs.get("AUC_gap_vs_grouped", 0)
        sg = v.get("source_groups") or {}
        if gap > 0.03:
            out.append(_c("warn", f"A random split would have overstated the score by {gap:.2f} AUC",
                          f"Random split AUC {rs.get('AUC', 0):.2f}, source-grouped AUC {auc:.2f}. Files from the same source "
                          "look alike, so a random split lets the model remember them. The grouped number is the honest one.",
                          "Report the grouped score; add videos from more different sources."))
        else:
            out.append(_c("ok", "Validation is source-grouped",
                          f"{sg.get('n_groups', '?')} source groups kept apart; random-split AUC differs by only {gap:+.2f}."))
    elif v.get("cv_folds") and str(v.get("validation_split", "")).startswith("random"):
        out.append(_c("info", "Validation used a random split",
                      "Too few separate sources to group files, so a random split was used. If several files come from "
                      "one source the score may be optimistic."))
    nm = res.get("forensic_no_meta", {}).get("AUC")
    if nm is not None and auc is not None and auc - nm > 0.15 and v.get("cv_folds"):
        out.append(_c("warn", "Part of the score comes from file properties",
                      f"Without them the forensic branch drops from {res.get('forensic', {}).get('AUC', auc):.2f} to {nm:.2f}.",
                      "Make sure real and AI files have similar resolution, length and format."))
    pm = (card or {}).get("pretrained_model") or {}
    if pm.get("id") == "none":
        out.append(_c("info", "Trained without a pretrained model",
                      "Only the forensic measurements were used."
                      + (f" (the model '{pm.get('requested')}' could not be loaded)" if pm.get("requested") else "")))
    sel = v.get("data_selection") or {}
    if sel.get("partial"):
        a = sel.get("available", {})
        out.append(_c("info", "A partial set was used",
                      f"{sel.get('max_per_class')} files per class out of {a.get('real')} real and {a.get('fake')} AI available.",
                      "When happy with the settings, train again on the full set."))
    for w in ((v.get("data_audit") or {}).get("warnings") or [])[:4]:
        out.append(_c("warn", "Data audit", w))
    cal = v.get("calibration") or {}
    if cal.get("methods"):
        ch = cal.get("chosen", "none")
        r = cal["methods"].get(ch, {})
        out.append(_c("ok" if r.get("ece", 1) < 0.1 else "info", f"Calibration: {ch}",
                      f"Brier {r.get('brier', '?')}, expected calibration error {r.get('ece', '?')} on out-of-fold scores. "
                      "Platt scaling and isotonic regression were compared with no calibration on the same folds."))
    cp = v.get("cost_policy") or {}
    if cp:
        t3 = cp.get("three_tier", {})
        out.append(_c("info", f"Error costs: a missed fake counts {cp['cost_false_negative']:g}x a false alarm",
                      f"Lowest-cost threshold {cp['best_threshold']:.2f} (Bayes rule for calibrated scores: "
                      f"{cp['bayes_threshold']:.2f}). With the uncertain band, {t3.get('review_share', 0):.0%} of files go to "
                      f"review; {t3.get('confident_missed_fakes', 0)} fakes were confidently called real."))
    sens = [r["grouped_auc_forensic"] for r in v.get("threshold_sensitivity") or [] if r.get("grouped_auc_forensic") is not None]
    if sens:
        out.append(_c("ok" if max(sens) - min(sens) < 0.05 else "warn", "Grouping thresholds checked",
                      f"Grouped forensic AUC {min(sens):.2f}-{max(sens):.2f} across {len(sens)} pHash/cosine settings."))
    if v.get("explanation_scope"):
        out.append(_c("info", "What each explanation covers",
                      "SHAP explains the forensic branch; frame scores and the heatmap explain the pretrained-model "
                      "branch; the final p_fake is their calibrated blend."))
    out.append(_c("info", "Next step", "Go to Test and choose a dataset that was NOT used for training."))
    return out
