"""Frequency analysis (FFT): generators tend to remove or distort fine detail."""
import cv2
import numpy as np

from .base import FeatureExtractor, mean, register, std

_WIN = np.outer(np.hanning(256), np.hanning(256))
_YY, _XX = np.indices((256, 256))
_R = np.sqrt((_YY - 128) ** 2 + (_XX - 128) ** 2)
_RBIN = _R.astype(int)
_RR = np.arange(4, 120)


def hf_and_slope(gray):
    g = cv2.resize(gray, (256, 256), interpolation=cv2.INTER_AREA)
    g = g - g.mean()
    spec = np.abs(np.fft.fftshift(np.fft.fft2(g * _WIN))) ** 2
    hf = spec[_R > 64].sum() / (spec[_R > 2].sum() + 1e-9)
    prof = np.bincount(_RBIN.ravel(), spec.ravel()) / np.maximum(np.bincount(_RBIN.ravel()), 1)
    slope = np.polyfit(np.log(_RR), np.log(prof[_RR] + 1e-9), 1)[0]
    return float(hf), float(slope)


@register
class Frequency(FeatureExtractor):
    name = "frequency"
    modalities = ("video", "image")
    FEATURES = {
        "hf_ratio_mean": ("Fine-detail energy", "Frequency", "Share of image energy in the finest details"),
        "hf_ratio_std": ("Fine-detail change over time", "Temporal consistency", "Detail that comes and goes between frames"),
        "spectral_slope_mean": ("Spectral slope", "Frequency", "How fast detail fades with frequency; natural photos follow a typical curve"),
    }

    def extract(self, ctx):
        hfs, slopes = zip(*(hf_and_slope(g) for g in ctx.gray))
        return {"hf_ratio_mean": mean(hfs), "hf_ratio_std": std(hfs), "spectral_slope_mean": mean(slopes)}
