"""Sensor noise level: real cameras add grain; generated pixels are often too clean."""
from .base import FeatureExtractor, mean, register, std


@register
class Noise(FeatureExtractor):
    name = "noise"
    modalities = ("video", "image")
    FEATURES = {
        "noise_mean": ("Sensor-noise level", "Noise", "Real camera sensors add grain; generated frames are often too clean"),
        "noise_std": ("Noise-level change over time", "Temporal consistency", "Noise level drifting between frames"),
    }

    def extract(self, ctx):
        lv = [r.std() for r in ctx.residuals]
        return {"noise_mean": mean(lv), "noise_std": std(lv)}
