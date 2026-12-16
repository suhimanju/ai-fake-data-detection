"""File and container properties. Fast, but easy for an attacker to change (shortcut risk)."""
from .base import FeatureExtractor, register


@register
class Metadata(FeatureExtractor):
    name = "metadata"
    modalities = ("video",)
    FEATURES = {
        "meta_width": ("Frame width (px)", "File property", "Generators output a few fixed sizes"),
        "meta_height": ("Frame height (px)", "File property", "Generators output a few fixed sizes"),
        "meta_aspect": ("Aspect ratio", "File property", "Portrait reels vs other formats"),
        "meta_fps": ("Frames per second", "File property", "Many generators use 24 or 16 fps; phones use 30 or 60"),
        "meta_duration_s": ("Duration (s)", "File property", "AI clips are often short (4 to 10 s)"),
        "meta_bitrate_kbps": ("Bitrate (kbit/s)", "File property", "How much data per second was spent encoding"),
        "meta_size_mb": ("File size (MB)", "File property", "Follows duration and bitrate"),
    }

    def extract(self, ctx):
        m = ctx.meta
        return {"meta_width": m["width"], "meta_height": m["height"], "meta_aspect": m["aspect"],
                "meta_fps": m["fps"], "meta_duration_s": m["duration_s"],
                "meta_bitrate_kbps": m["bitrate_kbps"], "meta_size_mb": m["size_mb"]}
