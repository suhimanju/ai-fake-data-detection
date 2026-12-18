"""The trained detector: two branches, their fusion, the verdict, and explanations."""
from __future__ import annotations

import os
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .config import get_settings

TREE_TYPES = ("RandomForestClassifier", "DecisionTreeClassifier", "GradientBoostingClassifier")


class Detector:
    def __init__(self, forensic_model, forensic_name, feature_names, catalog,
                 embedding_model=None, embedding_name=None, embedding_key="clip",
                 weight_forensic=1.0, background=None, modality="video"):
        self.modality = modality
        self.forensic_model = forensic_model
        self.forensic_name = forensic_name
        self.feature_names = list(feature_names)
        self.catalog = catalog                       # column -> (label, group, meaning)
        self.embedding_model = embedding_model
        self.embedding_name = embedding_name
        self.embedding_key = embedding_key
        self.weight_forensic = float(weight_forensic) if embedding_model is not None else 1.0
        self.background = background                 # small sample of training rows for SHAP
        self._tree_explainer = None

    # ---------- save / load ----------
    def save(self, path):
        self._tree_explainer = None
        self.__dict__.pop("_perm_explainer", None)
        tmp = Path(str(path) + ".tmp")
        joblib.dump(self, tmp)
        os.replace(tmp, path)

    @staticmethod
    def path_for(modality="video"):
        return get_settings().models_dir_for(modality) / "detector.joblib"

    @staticmethod
    def load(modality="video") -> "Detector":
        path = Detector.path_for(modality)
        if not path.exists():
            raise FileNotFoundError(f"No trained {modality} model at {path}. Run training for {modality} first.")
        return joblib.load(path)

    @staticmethod
    def available():
        """Data types that have a trained model."""
        s = get_settings()
        return [m for m in s.enabled_modalities if Detector.path_for(m).exists()]

    @property
    def uses_embedding(self):
        return self.embedding_model is not None

    def disable_embedding(self):
        self.embedding_model, self.weight_forensic = None, 1.0

    # ---------- scoring ----------
    def frame(self, items) -> pd.DataFrame:
        return pd.DataFrame([it["features"] for it in items]).reindex(columns=self.feature_names)

    def p_forensic(self, items):
        return self.forensic_model.predict_proba(self.frame(items))[:, 1]

    def p_embedding(self, items):
        if not self.uses_embedding or any(self.embedding_key not in it["embeddings"] for it in items):
            return None
        X = np.stack([it["embeddings"][self.embedding_key]["mean"] for it in items])
        return self.embedding_model.predict_proba(X)[:, 1]

    def frame_scores(self, emb_frames):
        """AI probability for individual frame vectors (used for the frame strip and heatmap)."""
        return self.embedding_model.predict_proba(emb_frames)[:, 1]

    def predict(self, items) -> pd.DataFrame:
        v = get_settings().verdict
        pf = self.p_forensic(items)
        pe = self.p_embedding(items)
        if pe is None:
            p, pe = pf, np.full(len(items), np.nan)
        else:
            p = self.weight_forensic * pf + (1 - self.weight_forensic) * pe
        p_raw = p
        cal = getattr(self, "calibrator", None)             # detectors trained before v3.6 have none
        if cal is not None:
            try:
                p = cal(p)
            except Exception:  # noqa: BLE001  - a calibration problem must never stop a prediction
                p = p_raw
        p = np.clip(p, v["prob_floor"], v["prob_ceil"])
        return pd.DataFrame({"filename": [it["filename"] for it in items], "p_fake": p,
                             "p_forensic": pf, "p_embedding": pe,
                             "verdict": [verdict(x) for x in p]})

    @property
    def calibration_method(self):
        cal = getattr(self, "calibrator", None)
        return getattr(cal, "method", "none") if cal is not None else "none"

    # ---------- explanations (SHAP) ----------
    def shap_matrix(self, X: pd.DataFrame) -> np.ndarray:
        import shap
        final = self.forensic_model[-1]
        if type(final).__name__ in TREE_TYPES:
            if self._tree_explainer is None:
                self._tree_explainer = shap.TreeExplainer(final)
            Xi = self.forensic_model[:-1].transform(X)
            sv = self._tree_explainer.shap_values(Xi)
        else:   # linear model or neural network: model-agnostic permutation SHAP
            ex = self.__dict__.get("_perm_explainer")          # built once, not for every file
            if ex is None:
                f = lambda d: self.forensic_model.predict_proba(pd.DataFrame(d, columns=self.feature_names))[:, 1]
                bg = self.background if self.background is not None else X
                ex = shap.Explainer(f, shap.maskers.Independent(bg.values, max_samples=50))
                self._perm_explainer = ex
            sv = ex(X.values, silent=True).values
        if isinstance(sv, list):
            sv = sv[1]
        sv = np.asarray(sv)
        if sv.ndim == 3:
            sv = sv[..., 1]
        return sv

    def explain_many(self, items, top_k=8) -> list[pd.DataFrame]:
        """SHAP explanations for many files in ONE call (much faster than one call per file). Same table as explain()."""
        if not items:
            return []
        X = self.frame(items)
        sv = self.shap_matrix(X)
        label = [self.catalog.get(f, (f, "", ""))[0] for f in self.feature_names]
        group = [self.catalog.get(f, (f, "", ""))[1] for f in self.feature_names]
        meaning = [self.catalog.get(f, (f, "", ""))[2] for f in self.feature_names]
        out = []
        for i in range(len(items)):
            df = pd.DataFrame({"feature": self.feature_names, "label": label, "group": group, "meaning": meaning,
                               "value": X.iloc[i].values, "shap": sv[i]})
            out.append(df.reindex(df["shap"].abs().sort_values(ascending=False).index).head(top_k))
        return out

    def explain(self, item, top_k=8) -> pd.DataFrame:
        return self.explain_many([item], top_k)[0]

    def global_importance(self, items, max_rows=150) -> pd.DataFrame:
        if len(items) > max_rows:                      # explain a sample: the picture needs 150 files, not 100,000
            import random
            items = random.Random(0).sample(list(items), max_rows)
        X = self.frame(items)
        sv = self.shap_matrix(X)
        return pd.DataFrame({
            "feature": self.feature_names,
            "label": [self.catalog.get(f, (f,))[0] for f in self.feature_names],
            "group": [self.catalog.get(f, (f, ""))[1] for f in self.feature_names],
            "mean_abs_shap": np.abs(sv).mean(axis=0),
        }).sort_values("mean_abs_shap", ascending=False)


def verdict(p: float) -> str:
    v = get_settings().verdict
    if p < v["real_below"]:
        return "Likely real"
    if p > v["ai_above"]:
        return "Likely AI-generated"
    return "Uncertain"


def evidence_sentences(shap_df: pd.DataFrame, n=4):
    out = []
    for _, r in shap_df.head(n).iterrows():
        side = "towards **AI-generated**" if r["shap"] > 0 else "towards **real**"
        out.append(f"**{r['label']}** = {r['value']:.3g} pushes {side} (impact {r['shap']:+.3f}). "
                   f"_{r['meaning']}_")
    return out


def occlusion_heatmaps(clip_ext, frames_bgr, score_fn, grid=7, chunk=64):
    """Grad-CAM-style maps by occlusion for SEVERAL frames at once: grey out each patch, measure the drop in AI score.
    All the occluded copies go through the model in a few big batches (faster than frame by frame).
    Returns [(rgb_image_224, heat_224 in [-1, 1])]; positive = region pushes towards AI."""
    import cv2
    torch = clip_ext.torch
    pix = clip_ext.pixel_values(list(frames_bgr))
    size = pix.shape[-1]
    step = size // grid
    per = grid * grid + 1
    batch = []
    for k in range(len(frames_bgr)):
        batch.append(pix[k].clone())
        for gy in range(grid):
            for gx in range(grid):
                p = pix[k].clone()
                p[:, gy * step:(gy + 1) * step, gx * step:(gx + 1) * step] = 0.0
                batch.append(p)
    stack = torch.stack(batch)
    scores = np.concatenate([np.asarray(score_fn(clip_ext.embed_pixels(stack[i:i + chunk]))) for i in range(0, len(stack), chunk)])
    mean = np.array(clip_ext.processor.image_mean).reshape(3, 1, 1)
    std = np.array(clip_ext.processor.image_std).reshape(3, 1, 1)
    out = []
    for k in range(len(frames_bgr)):
        sc = scores[k * per:(k + 1) * per]
        heat = (sc[0] - sc[1:]).reshape(grid, grid).astype(np.float32)
        heat = cv2.resize(heat, (size, size), interpolation=cv2.INTER_CUBIC)
        heat = heat / (np.abs(heat).max() + 1e-9)
        img = np.clip((pix[k].numpy() * std + mean).transpose(1, 2, 0) * 255, 0, 255).astype(np.uint8)
        out.append((img, heat))
    return out


def occlusion_heatmap(clip_ext, frame_bgr, score_fn, grid=7):
    """One frame: (rgb_image_224, heat_224 in [-1, 1])."""
    return occlusion_heatmaps(clip_ext, [frame_bgr], score_fn, grid)[0]


def overlay_heat(img_rgb, heat):
    import cv2
    pos = np.clip(heat, 0, 1)
    color = cv2.cvtColor(cv2.applyColorMap((pos * 255).astype(np.uint8), cv2.COLORMAP_JET), cv2.COLOR_BGR2RGB)
    a = (0.55 * pos)[..., None]
    return (img_rgb * (1 - a) + color * a).astype(np.uint8)
