"""
TEMPLATE for a new feature. Files starting with _ are not loaded.

1. Copy this file to e.g. aivd/features/face_regions.py (no leading underscore)
2. Rename the class, set a unique `name`, describe each output column in FEATURES
3. Add  "face_regions": true  under features.enabled in configs/settings.json
4. Retrain (Train page, or python tools/train.py); the app, SHAP and the reports pick it up automatically

Useful inputs on `ctx`:
  ctx.frames / ctx.nexts      sampled frames and the frame after each (BGR, full resolution)
  ctx.small / ctx.small_next  the same, shrunk to analysis_max_side
  ctx.gray / ctx.gray_next    shrunk greyscale float32 frames
  ctx.residuals               noise residual of each grey frame
  ctx.meta                    width, height, fps, duration_s, size_mb, bitrate_kbps
  (audio plug-ins get ctx.wave, ctx.sr, ctx.spectrogram; text plug-ins get ctx.text)
"""
import numpy as np

from .base import FeatureExtractor, mean, register


@register
class MyNewFeature(FeatureExtractor):
    name = "my_new_feature"
    modalities = ("video", "image")      # which data types it supports: video, image, audio, text
    FEATURES = {
        "my_value_mean": ("My value", "My group", "What a high value suggests"),
    }

    def extract(self, ctx):
        values = [float(np.mean(g)) for g in ctx.gray]      # replace with your measurement
        return {"my_value_mean": mean(values)}
