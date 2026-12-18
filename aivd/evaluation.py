"""Metrics and charts, following the Unit 1 Lec 5 'Performance Evaluation' lecture."""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import (accuracy_score, brier_score_loss, confusion_matrix, f1_score, log_loss,
                             precision_score, recall_score, roc_auc_score, roc_curve)

from .config import get_settings

NAMES = {"combined": "Combined (final)", "combined_raw": "Combined before calibration",
         "embedding": "Pretrained-model fingerprint branch",
         "forensic": "Forensic branch", "forensic_no_meta": "Forensic without file properties"}


def metrics_at(y, p, thr=0.5) -> dict:
    v = get_settings().verdict
    p = np.clip(p, v["prob_floor"], v["prob_ceil"])
    pred = (p > thr).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "AUC": float(roc_auc_score(y, p)) if len(set(y)) > 1 else float("nan"),
        "Accuracy": float(accuracy_score(y, pred)),
        "Precision": float(precision_score(y, pred, zero_division=0)),
        "Recall (TPR)": float(recall_score(y, pred, zero_division=0)),
        "Specificity (TNR)": float(tn / (tn + fp)) if (tn + fp) else float("nan"),
        "F1": float(f1_score(y, pred, zero_division=0)),
        "LogLoss": float(log_loss(y, p, labels=[0, 1])),
        "Brier": float(brier_score_loss(y, p)),
        "Uncertain share": float(((p >= v["real_below"]) & (p <= v["ai_above"])).mean()),
        "TP": int(tp), "FP": int(fp), "TN": int(tn), "FN": int(fn),
    }


def threshold_table(y, p):
    rows = []
    for t in get_settings().evaluation["threshold_table"]:
        m = metrics_at(y, p, t)
        rows.append({"threshold": t, **{k: round(m[k], 4) for k in
                                        ["Accuracy", "Precision", "Recall (TPR)", "Specificity (TNR)", "F1"]},
                     "FP": m["FP"], "FN": m["FN"]})
    return rows


NOUNS = {"video": "videos", "image": "images", "audio": "audio clips", "text": "texts"}


def noun(modality: str | None) -> str:
    """What to call the files of a data type in captions: images, videos, audio clips, texts (files if unknown or mixed)."""
    return NOUNS.get(modality or "", "files")


def save_plots(y, oof: dict, importance, comparison, out_dir, modality: str | None = None):
    v = get_settings().verdict
    fig, ax = plt.subplots(figsize=(5.5, 5))
    for k in ["combined", "embedding", "forensic", "forensic_no_meta"]:
        if k in oof:
            fpr, tpr, _ = roc_curve(y, oof[k])
            ax.plot(fpr, tpr, lw=2.6 if k == "combined" else 1.2,
                    label=f"{NAMES[k]} (AUC {roc_auc_score(y, oof[k]):.3f})")
    ax.plot([0, 1], [0, 1], "k--", lw=0.8)
    ax.set_xlabel("False positive rate (real flagged as AI)"); ax.set_ylabel("True positive rate (AI caught)")
    ax.set_title("ROC curve (cross-validated)"); ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout(); fig.savefig(out_dir / "roc.png", dpi=130); plt.close(fig)

    cm = confusion_matrix(y, oof["combined"] > 0.5, labels=[0, 1])
    fig, ax = plt.subplots(figsize=(4, 3.6))
    ax.imshow(cm, cmap="Blues")
    for (i, j), val in np.ndenumerate(cm):
        ax.text(j, i, str(val), ha="center", va="center", fontsize=16,
                color="white" if val > cm.max() / 2 else "black")
    ax.set_xticks([0, 1], ["Pred real", "Pred AI"]); ax.set_yticks([0, 1], ["Actual real", "Actual AI"])
    ax.set_title("Confusion matrix (threshold 0.5)")
    fig.tight_layout(); fig.savefig(out_dir / "confusion.png", dpi=130); plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 3.4))
    p = oof["combined"]
    ax.hist(p[y == 0], bins=20, range=(0, 1), alpha=0.7, label=f"Real {noun(modality)}")
    ax.hist(p[y == 1], bins=20, range=(0, 1), alpha=0.7, label=f"AI {noun(modality)}")
    ax.axvspan(v["real_below"], v["ai_above"], color="grey", alpha=0.15, label="Uncertain band")
    ax.set_xlabel("p_fake (cross-validated)"); ax.set_ylabel(noun(modality).capitalize()); ax.legend(fontsize=8)
    ax.set_title("How well the scores separate the classes")
    fig.tight_layout(); fig.savefig(out_dir / "score_histogram.png", dpi=130); plt.close(fig)

    top = importance.head(12).iloc[::-1]
    fig, ax = plt.subplots(figsize=(6, 4.2))
    ax.barh(top["label"], top["mean_abs_shap"], color="#2b7bba")
    ax.set_xlabel("Mean |SHAP value|"); ax.set_title("Most influential forensic signals")
    fig.tight_layout(); fig.savefig(out_dir / "feature_importance.png", dpi=130); plt.close(fig)

    if comparison:
        labels = [f"{c['branch']}: {c['model']}" for c in comparison][::-1]
        vals = [c["AUC"] for c in comparison][::-1]
        fig, ax = plt.subplots(figsize=(6, 0.45 * len(labels) + 1.2))
        ax.barh(labels, vals, color=["#d95f02" if c.get("selected") else "#9bb7d4" for c in comparison][::-1])
        ax.set_xlim(min(0.5, min(vals) - 0.05), 1.0); ax.set_xlabel("Cross-validated AUC")
        ax.set_title("Algorithm comparison (orange = selected)")
        fig.tight_layout(); fig.savefig(out_dir / "model_comparison.png", dpi=130); plt.close(fig)


def embedding_map(X, y, out_dir, k=2):
    """Unsupervised view (Unit 2 Lec 3): PCA to 2-D + K-Means. Do the classes separate without labels?"""
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    Z = PCA(n_components=2, random_state=0).fit_transform(X)
    cl = KMeans(n_clusters=k, n_init=10 if len(X) <= 20000 else 3, random_state=0).fit_predict(X)
    keep = np.random.RandomState(0).permutation(len(X))[:5000]          # the picture shows at most 5,000 points
    purity = sum(np.bincount(y[cl == c]).max() for c in np.unique(cl)) / len(y)
    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    for lab, name, mk in [(0, "Real", "o"), (1, "AI", "^")]:
        sel = keep[y[keep] == lab]
        ax.scatter(Z[sel, 0], Z[sel, 1], s=18, alpha=0.7, marker=mk, label=name)
    ax.set_title(f"Pretrained-model fingerprints, PCA view (K-Means purity {purity:.2f})")
    ax.set_xlabel("PC 1"); ax.set_ylabel("PC 2"); ax.legend()
    fig.tight_layout(); fig.savefig(out_dir / "embedding_map.png", dpi=130); plt.close(fig)
    return float(purity)


def calibration_plot(y, curves: dict, out_dir, title="Reliability curve (cross-validated)"):
    """Reliability (calibration) curve: mean predicted p_fake per bin vs the observed share of AI files.
    curves: label -> reliability() result. A perfectly calibrated model lies on the diagonal."""
    fig, ax = plt.subplots(figsize=(5.2, 5))
    ax.plot([0, 1], [0, 1], "k--", lw=0.8, label="Perfect calibration")
    for i, (label, rel) in enumerate(curves.items()):
        xs = [b["mean_predicted"] for b in rel["bins"]]
        ys = [b["observed_ai_share"] for b in rel["bins"]]
        ax.plot(xs, ys, "o-", lw=2.4 if i == len(curves) - 1 else 1.2,
                label=f"{label} (Brier {rel['brier']:.3f}, ECE {rel['ece']:.3f})")
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.set_xlabel("Mean predicted p_fake"); ax.set_ylabel("Observed share of AI files")
    ax.set_title(title); ax.legend(fontsize=7.5, loc="upper left")
    fig.tight_layout(); fig.savefig(out_dir / "calibration.png", dpi=130); plt.close(fig)


def cost_plot(policy: dict, out_dir):
    """Expected cost per file against the decision threshold (false negatives weighted more)."""
    t = [r["threshold"] for r in policy["table"]]
    c = [r["cost_per_file"] for r in policy["table"]]
    fig, ax = plt.subplots(figsize=(6, 3.4))
    ax.plot(t, c, "o-", color="#d95f02")
    ax.axvline(policy["best_threshold"], color="#2b7bba", ls="--",
               label=f"Lowest cost: threshold {policy['best_threshold']:.2f}")
    v = get_settings().verdict
    ax.axvspan(v["real_below"], v["ai_above"], color="grey", alpha=0.15, label="Uncertain band (human review)")
    ax.set_xlabel("Threshold for 'likely AI'")
    ax.set_ylabel("Expected cost per file")
    ax.set_title(f"Error cost: a missed fake costs {policy['cost_false_negative']:g}x, a false alarm "
                 f"{policy['cost_false_positive']:g}x", fontsize=9)
    ax.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(out_dir / "cost_curve.png", dpi=130); plt.close(fig)
