"""Runs every enabled feature plug-in on one file (video, image, audio or text)."""
from __future__ import annotations

import math
from pathlib import Path

from .config import get_settings
from .features import VideoContext
from .features.base import AudioContext, TextContext
from .media_io import modality_of, read_audio, read_image, read_text, read_video


def load_context(path, modality, transform=None):
    s = get_settings()
    path = Path(path)
    if modality == "video":
        frames, nexts, meta = read_video(path, transform=transform)
        return VideoContext(path, frames, nexts, meta, s, "video")
    if modality == "image":
        frames, nexts, meta = read_image(path, transform=transform)
        return VideoContext(path, frames, nexts, meta, s, "image")
    if modality == "audio":
        wave, sr, meta = read_audio(path, s.audio["max_seconds"])
        return AudioContext(path, wave, sr, meta, s)
    if modality == "text":
        text, meta = read_text(path)
        return TextContext(path, text, meta, s)
    raise ValueError(f"Unsupported file type: {path.name}")


def extract_parts(path, extractors, keep_frames=False, transform=None, modality=None, defer=None):
    """Like extract_item, but the extractor `defer` (the CLIP model) is not run: its input is prepared and returned
    (`pix`), so many files can go through the model in ONE batch (much faster on a CPU, same numbers)."""
    modality = modality or modality_of(path)
    ctx = load_context(path, modality, transform)
    item = {"filename": Path(path).name, "path": str(path), "modality": modality, "meta": ctx.meta,
            "features": {}, "embeddings": {}, "errors": []}
    pix = None
    for ext in extractors:
        try:
            if ext is defer:
                pix = ext.pixel_values(ctx.frames)
                continue
            out = ext.extract(ctx)
            if ext.kind == "embedding":
                item["embeddings"][ext.embedding_key] = out
            else:
                item["features"].update(out)
        except Exception as e:  # noqa: BLE001  - one broken plug-in must not stop the run
            item["errors"].append(f"{ext.name}: {type(e).__name__}: {e}")
            if ext.kind == "scalar":
                item["features"].update({k: math.nan for k in ext.FEATURES})
    if keep_frames and modality in ("video", "image"):
        item["frames"] = ctx.frames
    if keep_frames and modality == "audio":
        item["wave"], item["sr"] = ctx.wave, ctx.sr
    if keep_frames and modality == "text":
        item["text"] = ctx.text
    return item, pix


def extract_item(path, extractors, keep_frames=False, transform=None, modality=None) -> dict:
    return extract_parts(path, extractors, keep_frames, transform, modality)[0]


extract_video = extract_item      # backwards-compatible name
