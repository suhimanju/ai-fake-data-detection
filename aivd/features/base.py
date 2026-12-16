"""
The plug-in system for features.

To add a new feature:
  1. Copy aivd/features/_template.py to a new file, e.g. aivd/features/my_feature.py
  2. Give the class a unique `name`, list its outputs in FEATURES, write extract()
  3. Add  "my_feature": true  under features.enabled in configs/settings.json
  4. Retrain (Train page, or python tools/train.py). Nothing else needs to change: the app, SHAP and the
     reports pick the new columns up automatically.
"""
from __future__ import annotations

import cv2
import numpy as np

from ..media_io import shrink

REGISTRY: dict[str, type] = {}


def register(cls):
    """Class decorator: makes a feature extractor available by its `name`."""
    if not getattr(cls, "name", None):
        raise ValueError(f"{cls.__name__} needs a `name`")
    REGISTRY[cls.name] = cls
    return cls


class FeatureExtractor:
    name: str = ""
    modalities: tuple = ("video",)  # which data types this plug-in understands: video, image, audio, text
    kind: str = "scalar"          # "scalar" = a few numbers per item, "embedding" = a vector per frame
    # feature column -> (short label, group, what it tells a human)
    FEATURES: dict[str, tuple[str, str, str]] = {}

    def setup(self, settings):
        """Load anything heavy (models) once. Return False to disable the extractor."""
        return True

    def extract(self, ctx: "VideoContext") -> dict:
        raise NotImplementedError


class VideoContext:
    """Video or image (an image is a one-frame video). Computed once, shared by plug-ins."""

    def __init__(self, path, frames, nexts, meta, settings, modality="video"):
        self.path = path
        self.modality = modality
        self.frames = frames          # BGR, original resolution
        self.nexts = nexts
        self.meta = meta
        self.settings = settings
        self._cache = {}

    def _get(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    @property
    def small(self):
        m = self.settings.sampling["analysis_max_side"]
        return self._get("small", lambda: [shrink(f, m) for f in self.frames])

    @property
    def small_next(self):
        def make():
            out = []
            for a, f in zip(self.small, self.nexts):
                b = shrink(f, max(a.shape[:2]))
                if b.shape != a.shape:
                    b = cv2.resize(b, (a.shape[1], a.shape[0]))
                out.append(b)
            return out
        return self._get("small_next", make)

    @property
    def gray(self):
        return self._get("gray", lambda: [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in self.small])

    @property
    def gray_next(self):
        return self._get("gray_next", lambda: [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
                                               for f in self.small_next])

    @staticmethod
    def noise_residual(gray: np.ndarray) -> np.ndarray:
        g8 = np.clip(gray, 0, 255).astype(np.uint8)
        return gray - cv2.medianBlur(g8, 3).astype(np.float32)

    @property
    def residuals(self):
        return self._get("res", lambda: [self.noise_residual(g) for g in self.gray])

    @property
    def residuals_next(self):
        return self._get("res_next", lambda: [self.noise_residual(g) for g in self.gray_next])


def mean(vals):
    return float(np.nanmean(vals)) if len(vals) else float("nan")


def std(vals):
    return float(np.nanstd(vals)) if len(vals) else float("nan")


class AudioContext:
    """Mono waveform plus a cached magnitude spectrogram."""

    def __init__(self, path, wave, sr, meta, settings):
        self.path, self.wave, self.sr, self.meta, self.settings = path, wave, sr, meta, settings
        self.modality = "audio"
        self._spec = None

    @property
    def spectrogram(self):
        if self._spec is None:
            from scipy.signal import stft
            f, t, z = stft(self.wave, fs=self.sr, nperseg=1024, noverlap=768)
            self._spec = (f, t, np.abs(z))
        return self._spec


class TextContext:
    def __init__(self, path, text, meta, settings):
        self.path, self.text, self.meta, self.settings = path, text, meta, settings
        self.modality = "text"
