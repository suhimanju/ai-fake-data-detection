"""Does the noise change randomly from frame to frame, as real sensor noise does?"""
import numpy as np

from .base import FeatureExtractor, mean, register


@register
class NoiseTemporal(FeatureExtractor):
    name = "noise_temporal"
    modalities = ("video",)
    FEATURES = {
        "noise_temporal_corr": ("Noise correlation between frames", "Noise",
                                "Real sensor noise is random each frame; high correlation suggests synthesis or heavy denoising"),
    }

    def extract(self, ctx):
        corr = []
        for r1, r2 in zip(ctx.residuals, ctx.residuals_next):
            a, b = r1.ravel(), r2.ravel()
            corr.append(float(np.corrcoef(a, b)[0, 1]) if a.std() > 1e-6 and b.std() > 1e-6 else 1.0)
        return {"noise_temporal_corr": mean(corr)}
