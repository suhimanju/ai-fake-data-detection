"""
Data audit before training (Team Phoenix data-preparation core; Unit 1 Lec 2 and Lec 3: biased samples).

1. Metadata confounder check: FPS, resolution, aspect ratio, duration, file size, bitrate and sharpness compared
   between real and AI files. A property that on its own separates the classes (single-feature AUC far from 0.5) is a
   shortcut: the model could learn the file format instead of the fakery.
2. Cross-class duplicates: a real and an AI file with (almost) the same keyframe is a labelling or data problem.
3. K-Means scene clusters on the frozen ResNet-18 fingerprints (Unit 2 Lec 3): if most clusters hold only one class,
   scenes and labels are confounded (the model can learn the scene).
Never raises: whatever cannot be computed is left out with a note.
"""
from __future__ import annotations

import math

import numpy as np

META_COLUMNS = [("fps", "Frames per second"), ("width", "Frame width (px)"), ("height", "Frame height (px)"),
                ("aspect", "Aspect ratio"), ("duration_s", "Duration (s)"), ("size_mb", "File size (MB)"),
                ("bitrate_kbps", "Bitrate (kbit/s)")]
FEATURE_COLUMNS = [("sharpness_mean", "Sharpness")]


def _auc(y, x):
    from sklearn.metrics import roc_auc_score
    x = np.asarray(x, dtype=float)
    ok = np.isfinite(x)
    if ok.sum() < 4 or len(set(np.asarray(y)[ok])) < 2 or np.nanstd(x[ok]) == 0:
        return 0.5
    return float(roc_auc_score(np.asarray(y)[ok], x[ok]))


def confounders(items, y, threshold=0.8):
    rows = []
    for key, label, src in [(k, l, "meta") for k, l in META_COLUMNS] + [(k, l, "features") for k, l in FEATURE_COLUMNS]:
        vals = []
        for it in items:
            v = (it.get(src) or {}).get(key)
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                vals.append(math.nan)
        vals = np.array(vals, dtype=float)
        if not np.isfinite(vals).any():
            continue
        auc = _auc(y, vals)
        strength = max(auc, 1 - auc)
        r, a = vals[np.asarray(y) == 0], vals[np.asarray(y) == 1]
        rows.append({"property": key, "label": label,
                     "real_mean": round(float(np.nanmean(r)), 3) if np.isfinite(r).any() else None,
                     "ai_mean": round(float(np.nanmean(a)), 3) if np.isfinite(a).any() else None,
                     "single_feature_auc": round(auc, 3),
                     "flag": "shortcut risk" if strength >= threshold else ("watch" if strength >= 0.7 else "ok")})
    return rows


def cross_class_duplicates(names, y, phashes, max_bits=4):
    if not phashes or all(h is None for h in phashes):
        return []
    from .source_fingerprint import hamming_matrix
    D = hamming_matrix(phashes)
    y = np.asarray(y)
    out = []
    for a, b in zip(*np.where(np.triu(D <= max_bits, 1))):
        if y[a] != y[b]:
            out.append({"real": names[a] if y[a] == 0 else names[b], "ai": names[b] if y[a] == 0 else names[a],
                        "bits": int(D[a, b])})
            if len(out) >= 50:
                break
    return out


def scene_clusters(E, y, max_clusters=20, seed=42):
    if E is None or len(E) < 6:
        return None
    from sklearn.cluster import KMeans
    n = len(E)
    k = int(min(max_clusters, max(2, n // 15), n))
    lab = KMeans(n_clusters=k, random_state=seed, n_init=10).fit_predict(E)
    y = np.asarray(y)
    clusters, single, purity_sum = [], 0, 0
    for c in range(k):
        m = lab == c
        real, ai = int((y[m] == 0).sum()), int((y[m] == 1).sum())
        if real + ai == 0:
            continue
        if min(real, ai) == 0:
            single += 1
        purity_sum += max(real, ai)
        clusters.append({"cluster": c, "real": real, "ai": ai})
    return {"k": k, "purity": round(purity_sum / n, 3), "single_class_clusters": single,
            "clusters": clusters, "labels": lab.tolist()}


def audit(items, y, names, phashes=None, E=None, settings=None):
    out = {"warnings": []}
    try:
        out["confounders"] = confounders(items, y)
        for r in out["confounders"]:
            if r["flag"] == "shortcut risk":
                out["warnings"].append(
                    f"{r['label']} alone separates real from AI (AUC {r['single_feature_auc']:.2f}: real mean "
                    f"{r['real_mean']}, AI mean {r['ai_mean']}). The model could learn this property instead of the fakery; "
                    "compare with 'Forensic without file properties'.")
    except Exception as e:  # noqa: BLE001
        out["confounders"] = []
        out["warnings"].append(f"confounder check failed: {type(e).__name__}: {e}")
    try:
        out["cross_class_duplicates"] = cross_class_duplicates(names, y, phashes)
        if out["cross_class_duplicates"]:
            out["warnings"].append(f"{len(out['cross_class_duplicates'])} real/AI pairs share an almost identical "
                                   "keyframe: check those labels.")
    except Exception as e:  # noqa: BLE001
        out["cross_class_duplicates"] = []
        out["warnings"].append(f"duplicate check failed: {type(e).__name__}: {e}")
    try:
        mc = (settings.grouping.get("kmeans_max_clusters", 20) if settings is not None else 20)
        sc = scene_clusters(E, y, mc)
        if sc:
            out["scene_clusters"] = {k: v for k, v in sc.items() if k != "labels"}
            if sc["single_class_clusters"] >= 0.75 * sc["k"]:
                out["warnings"].append(f"{sc['single_class_clusters']} of {sc['k']} scene clusters hold only one class: "
                                       "scenes and labels are confounded, so grouped validation matters.")
    except Exception as e:  # noqa: BLE001
        out["warnings"].append(f"scene clustering failed: {type(e).__name__}: {e}")
    return out
