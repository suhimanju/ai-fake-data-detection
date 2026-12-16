"""How each frame looks: sharpness, colour, contrast, edges, compression blocks."""
import cv2
import numpy as np

from .base import FeatureExtractor, mean, register, std


def _colorfulness(bgr):
    b, g, r = [c.astype(np.float32) for c in cv2.split(bgr)]
    rg, yb = r - g, 0.5 * (r + g) - b
    return float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))


def _blockiness(gray):
    d = np.abs(np.diff(gray, axis=1))
    if d.shape[1] < 16:
        return 1.0
    return float(d[:, 7::8].mean() / (d.mean() + 1e-6))


@register
class Appearance(FeatureExtractor):
    name = "appearance"
    modalities = ("video", "image")
    FEATURES = {
        "sharpness_mean": ("Sharpness", "Appearance", "AI frames are often unnaturally smooth or uniformly crisp"),
        "sharpness_std": ("Sharpness change over time", "Temporal consistency", "Real footage refocuses and blurs with motion"),
        "saturation_mean": ("Colour saturation", "Colour", "Generators often over-saturate colours"),
        "saturation_std": ("Saturation spread", "Colour", "How varied colour intensity is within a frame"),
        "colorfulness_mean": ("Colourfulness", "Colour", "Overall vividness"),
        "brightness_mean": ("Brightness", "Appearance", "Average light level"),
        "brightness_std": ("Brightness change over time", "Temporal consistency", "Lighting flicker or drift"),
        "contrast_mean": ("Contrast", "Appearance", "Spread of dark and light tones"),
        "edge_density_mean": ("Edge density", "Appearance", "Amount of fine structure and outlines"),
        "blockiness_mean": ("Compression blockiness", "Compression", "8x8 block edges left by video compression"),
    }

    def extract(self, ctx):
        sharp, sat, sat_sd, col, bri, con, edge, block = ([] for _ in range(8))
        for f, g, full in zip(ctx.small, ctx.gray, ctx.frames):
            hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
            sharp.append(np.log1p(cv2.Laplacian(g, cv2.CV_32F).var()))
            sat.append(hsv[..., 1].mean()); sat_sd.append(hsv[..., 1].std())
            col.append(_colorfulness(f)); bri.append(hsv[..., 2].mean()); con.append(g.std())
            edge.append((cv2.Canny(g.astype(np.uint8), 100, 200) > 0).mean())
            block.append(_blockiness(cv2.cvtColor(full, cv2.COLOR_BGR2GRAY).astype(np.float32)))
        return {"sharpness_mean": mean(sharp), "sharpness_std": std(sharp),
                "saturation_mean": mean(sat), "saturation_std": mean(sat_sd),
                "colorfulness_mean": mean(col), "brightness_mean": mean(bri), "brightness_std": std(bri),
                "contrast_mean": mean(con), "edge_density_mean": mean(edge), "blockiness_mean": mean(block)}
