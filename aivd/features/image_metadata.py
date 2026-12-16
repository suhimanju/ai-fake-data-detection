"""
Image file and provenance clues: camera EXIF data, software tags, AI-tool text, content credentials.
Cameras write EXIF (make, model, exposure); most AI images have none, and some tools write
their name or the prompt into the file. Easy to strip, so treat as supporting evidence only.
"""
from .base import FeatureExtractor, register

AI_MARKERS = [b"stable diffusion", b"midjourney", b"dall-e", b"dall\xc2\xb7e", b"firefly", b"imagen",
              b"comfyui", b"automatic1111", b"novelai", b"negative prompt", b"sampler:", b"cfg scale"]
C2PA_MARKERS = [b"c2pa", b"jumbf", b"contentauth"]


@register
class ImageMetadata(FeatureExtractor):
    name = "image_metadata"
    modalities = ("image",)
    FEATURES = {
        "img_width": ("Image width (px)", "File property", "Generators output a few fixed sizes (512, 768, 1024)"),
        "img_height": ("Image height (px)", "File property", "Generators output a few fixed sizes"),
        "img_megapixels": ("Megapixels", "File property", "Phone photos are usually 8 to 50 MP; AI images about 0.3 to 2 MP"),
        "img_size_kb": ("File size (kB)", "File property", "Follows resolution and compression"),
        "img_is_png": ("Saved as PNG", "File property", "Many generators save PNG; cameras save JPEG or HEIC"),
        "exif_present": ("Has EXIF data", "Image provenance", "Cameras write EXIF; AI images usually have none"),
        "exif_camera": ("Camera make/model present", "Image provenance", "A camera name points to a real capture"),
        "exif_software": ("Software tag present", "Image provenance", "Editing or generation software recorded in the file"),
        "ai_tool_marker": ("AI tool text in file", "Image provenance", "Prompt or tool name embedded by the generator"),
        "c2pa_marker": ("Content credentials (C2PA)", "Image provenance", "Signed provenance data; may declare AI generation"),
    }

    def extract(self, ctx):
        from PIL import Image
        raw = ctx.path.read_bytes()
        low = raw[:2_000_000].lower()
        exif_present = exif_camera = exif_software = 0
        try:
            with Image.open(ctx.path) as im:
                ex = im.getexif()
                exif_present = int(len(ex) > 0)
                exif_camera = int(bool(ex.get(271) or ex.get(272)))     # Make, Model
                exif_software = int(bool(ex.get(305)))                  # Software
                info_text = " ".join(str(v) for v in im.info.values() if isinstance(v, (str, bytes)))[:20000].lower()
        except Exception:  # noqa: BLE001
            info_text = ""
        ai = int(any(m in low for m in AI_MARKERS) or any(m.decode("latin-1") in info_text for m in AI_MARKERS))
        m = ctx.meta
        return {"img_width": m["width"], "img_height": m["height"], "img_megapixels": m["megapixels"],
                "img_size_kb": m["size_mb"] * 1000, "img_is_png": int(ctx.path.suffix.lower() == ".png"),
                "exif_present": exif_present, "exif_camera": exif_camera, "exif_software": exif_software,
                "ai_tool_marker": ai, "c2pa_marker": int(any(c in low for c in C2PA_MARKERS))}
