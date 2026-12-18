"""
Probability calibration and the error-cost policy (Unit 1 Lec 5: thresholds, Unit 2 Lec 1: probabilities).

* calibrate(): compares no calibration, Platt scaling (logistic regression on the score) and isotonic regression,
  each fitted on out-of-fold scores with the SAME source-grouped folds (so calibration is validated honestly), and
  keeps the method with the lowest Brier score. The chosen calibrator is then fitted on all out-of-fold scores and
  stored in the detector, so every later p_fake is calibrated.
* reliability(): the data behind a reliability (calibration) curve: mean predicted p_fake vs the observed share of AI
  files per bin, plus the expected calibration error (ECE).
* cost_policy(): the expected cost of each threshold when a missed fake (false negative) costs more than a false
  alarm (false positive); returns the cost-minimising threshold and the cost of the app's verdict thresholds.
"""
from __future__ import annotations

import numpy as np


class Calibrator:
    """Maps a raw score in [0, 1] to a calibrated probability. method: none, platt or isotonic."""

    def __init__(self, method="none"):
        self.method = method
        self.model = None

    def fit(self, p, y):
        p = np.clip(np.asarray(p, dtype=float), 1e-4, 1 - 1e-4)
        y = np.asarray(y)
        if self.method == "platt":
            from sklearn.linear_model import LogisticRegression
            logit = np.log(p / (1 - p)).reshape(-1, 1)
            self.model = LogisticRegression(C=1e6, max_iter=1000).fit(logit, y)
        elif self.method == "isotonic":
            from sklearn.isotonic import IsotonicRegression
            self.model = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(p, y)
        return self

    def __call__(self, p):
        p = np.asarray(p, dtype=float)
        if self.method == "none" or self.model is None:
            return p
        q = np.clip(p, 1e-4, 1 - 1e-4)
        if self.method == "platt":
            return self.model.predict_proba(np.log(q / (1 - q)).reshape(-1, 1))[:, 1]
        return self.model.predict(q)


def brier(y, p):
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def reliability(y, p, bins=10):
    y, p = np.asarray(y, float), np.clip(np.asarray(p, float), 0, 1)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows, ece = [], 0.0
    for b in range(bins):
        m = idx == b
        if not m.any():
            continue
        conf, acc = float(p[m].mean()), float(y[m].mean())
        ece += m.mean() * abs(conf - acc)
        rows.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int(m.sum()),
                     "mean_predicted": round(conf, 3), "observed_ai_share": round(acc, 3)})
    return {"bins": rows, "ece": round(float(ece), 4), "brier": round(brier(y, p), 4)}


def _folds(y, folds, seed, groups):
    from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold
    if groups is not None:
        return list(StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed).split(y, y, groups))
    return list(StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed).split(y, y))


def calibrate(y, p_oof, folds, seed, groups=None, methods=("none", "platt", "isotonic"), bins=10):
    """Choose a calibration method by cross-validation on the out-of-fold scores.
    Returns (fitted Calibrator, report, cross-validated calibrated scores of the chosen method)."""
    y = np.asarray(y)
    p_oof = np.asarray(p_oof, float)
    report = {"methods": {}, "chosen": "none"}
    if folds < 2 or len(set(y)) < 2:
        report["note"] = "too few files to validate a calibration method: none applied"
        report["methods"]["none"] = reliability(y, p_oof, bins)
        return Calibrator("none"), report, p_oof
    splits = _folds(y, folds, seed, groups)
    best, best_b, best_q = "none", None, p_oof
    for m in methods:
        q = np.zeros(len(y))
        try:
            for tr, te in splits:
                if len(set(y[tr])) < 2:
                    q[te] = p_oof[te]
                    continue
                q[te] = Calibrator(m).fit(p_oof[tr], y[tr])(p_oof[te])
        except Exception as e:  # noqa: BLE001
            report["methods"][m] = {"error": f"{type(e).__name__}: {e}"}
            continue
        rel = reliability(y, q, bins)
        report["methods"][m] = rel
        if best_b is None or rel["brier"] < best_b - 1e-4:     # 'none' wins ties: change only when it helps
            best, best_b, best_q = m, rel["brier"], q
    report["chosen"] = best
    return Calibrator(best).fit(p_oof, y), report, best_q


def cost_policy(y, p, cost_fn=5.0, cost_fp=1.0, real_below=0.35, ai_above=0.65):
    """Expected cost per file for thresholds 0.05..0.95. A file is flagged as AI when p >= threshold."""
    y, p = np.asarray(y), np.asarray(p, float)
    n = max(len(y), 1)
    table = []
    for t in np.round(np.arange(0.05, 0.96, 0.05), 2):
        pred = p >= t
        fn = int(((~pred) & (y == 1)).sum())
        fp = int((pred & (y == 0)).sum())
        table.append({"threshold": float(t), "FN": fn, "FP": fp, "cost_per_file": round((cost_fn * fn + cost_fp * fp) / n, 4)})
    best = min(table, key=lambda r: (r["cost_per_file"], abs(r["threshold"] - 0.5)))
    # Bayes-optimal threshold for a calibrated probability: flag when p * C_FN > (1 - p) * C_FP
    bayes = cost_fp / (cost_fp + cost_fn)
    # the app's three-tier policy: 'uncertain' files go to a human, so only confident calls can be wrong
    confident_ai = p >= ai_above
    confident_real = p < real_below
    fn3 = int((confident_real & (y == 1)).sum())
    fp3 = int((confident_ai & (y == 0)).sum())
    uncertain = int((~confident_ai & ~confident_real).sum())
    return {"cost_false_negative": cost_fn, "cost_false_positive": cost_fp,
            "bayes_threshold": round(bayes, 3), "best_threshold": best["threshold"],
            "best_cost_per_file": best["cost_per_file"], "table": table,
            "three_tier": {"real_below": real_below, "ai_above": ai_above, "confident_missed_fakes": fn3,
                           "confident_false_alarms": fp3, "sent_to_review": uncertain,
                           "review_share": round(uncertain / n, 3),
                           "cost_per_file_excluding_review": round((cost_fn * fn3 + cost_fp * fp3) / n, 4)}}
