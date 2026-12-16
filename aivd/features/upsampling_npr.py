"""
Up-sampling fingerprint, after the NPR detector used in the course's Lab 7
(Tan et al., "Rethinking the Up-Sampling Operations in CNN-based Generative Network", CVPR 2024).

Generators build images by repeatedly enlarging (up-sampling) feature maps. That leaves a
regular relationship between neighbouring pixels. We shrink each frame by 2, enlarge it back
with nearest-neighbour, and measure what is left (the residual). This is measured on the
ORIGINAL resolution, because resizing would destroy the pixel relationships.
Lab 7 also showed the weakness: JPEG re-compression and ordinary enlarging change this signal.
"""
import cv2
import numpy as np

from .base import FeatureExtractor, mean, register, std


def npr_stats(gray, crop=512):
    h, w = gray.shape
    c = min(crop, h - h % 2, w - w % 2)
    y0, x0 = (h - c) // 2, (w - c) // 2
    x = gray[y0:y0 + c, x0:x0 + c]
    up = np.repeat(np.repeat(x[::2, ::2], 2, 0), 2, 1)
    res = np.abs(x - up)
    grad = np.abs(np.diff(x, axis=1)).mean() + np.abs(np.diff(x, axis=0)).mean() + 1e-6
    # periodic energy: residual at odd columns vs odd rows (2-pixel grid pattern)
    period = res[:, 1::2].mean() / (res[1::2, :].mean() + 1e-6)
    return float(res.mean()), float(res.mean() / grad), float(period)


@register
class UpsamplingNPR(FeatureExtractor):
    name = "upsampling_npr"
    modalities = ("video", "image")
    FEATURES = {
        "npr_residual_mean": ("Up-sampling residual (NPR)", "Generator fingerprint", "Pixel-neighbour pattern left by generator up-sampling (Lab 7)"),
        "npr_residual_ratio": ("NPR residual vs texture", "Generator fingerprint", "Same residual, corrected for how textured the frame is"),
        "npr_residual_std": ("NPR change over time", "Generator fingerprint", "Stability of the fingerprint across frames"),
        "npr_grid_balance": ("2-pixel grid balance", "Generator fingerprint", "Horizontal vs vertical up-sampling pattern"),
    }

    def extract(self, ctx):
        stats = [npr_stats(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)) for f in ctx.frames]
        m, r, p = zip(*stats)
        return {"npr_residual_mean": mean(m), "npr_residual_ratio": mean(r),
                "npr_residual_std": std(m), "npr_grid_balance": mean(p)}
