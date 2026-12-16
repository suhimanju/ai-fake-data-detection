"""Motion between neighbouring frames: flicker, optical flow and texture morphing."""
import cv2
import numpy as np

from .base import FeatureExtractor, mean, register, std


@register
class Temporal(FeatureExtractor):
    name = "temporal"
    modalities = ("video",)
    FEATURES = {
        "flicker_mean": ("Frame-to-frame change", "Motion", "Average pixel change between neighbouring frames"),
        "flicker_std": ("Variation of frame change", "Motion", "Bursty vs smooth change"),
        "flow_mag_mean": ("Motion amount (optical flow)", "Motion", "How much things move"),
        "flow_mag_std": ("Motion unevenness", "Motion", "Some regions move, others do not"),
        "warp_error_mean": ("Texture morphing error", "Motion", "Error left after following the motion; generated textures tend to melt and morph"),
        "warp_error_ratio": ("Morphing relative to motion", "Motion", "Morphing error per unit of motion"),
    }

    def extract(self, ctx):
        flick, flow_m, flow_s, warp = [], [], [], []
        for g1, g2 in zip(ctx.gray, ctx.gray_next):
            h = max(int(256 * g1.shape[0] / g1.shape[1]), 16)
            a = cv2.resize(g1, (256, h)); b = cv2.resize(g2, (256, h))
            flick.append(np.abs(a - b).mean())
            flow = cv2.calcOpticalFlowFarneback(a.astype(np.uint8), b.astype(np.uint8), None,
                                                0.5, 3, 15, 3, 5, 1.2, 0)
            mag = np.linalg.norm(flow, axis=2)
            flow_m.append(mag.mean()); flow_s.append(mag.std())
            gx, gy = np.meshgrid(np.arange(256, dtype=np.float32), np.arange(h, dtype=np.float32))
            warped = cv2.remap(b, gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REFLECT)
            warp.append(np.abs(warped - a)[8:-8, 8:-8].mean())
        return {"flicker_mean": mean(flick), "flicker_std": std(flick),
                "flow_mag_mean": mean(flow_m), "flow_mag_std": mean(flow_s),
                "warp_error_mean": mean(warp), "warp_error_ratio": mean(warp) / (mean(flow_m) + 0.5)}
