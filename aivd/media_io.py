"""Finding supported files and loading video, image, audio and text data."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .config import get_settings


def modality_of(p) -> str | None:
    """'video', 'image', 'audio' or 'text' from the file extension (None if unsupported)."""
    return get_settings().ext_to_modality.get(Path(p).suffix.lower())


def is_supported(p: Path, modality: str | None = None) -> bool:
    p = Path(p)
    if not p.is_file() or p.name.startswith((".", "._")):
        return False
    m = modality_of(p)
    return m is not None and (modality is None or m == modality)


def is_video(p: Path) -> bool:
    return is_supported(p, "video")


def list_files(folder, modality: str | None = None) -> list[Path]:
    folder = Path(folder)
    if not folder.exists():
        return []
    return sorted(p for p in folder.iterdir() if is_supported(p, modality))


def list_files_deep(folder, modality: str | None = None) -> list[Path]:
    """Files directly in the folder; if there are none, every supported file in its subfolders
    (so a sorted folder such as data/sample/video, with real and fake subfolders, can be scored)."""
    top = list_files(folder, modality)
    if top or not Path(folder).exists():
        return top
    return sorted((p for p in Path(folder).rglob("*") if p.is_file() and is_supported(p, modality)
                   and not any(part.startswith(("_", ".")) for part in p.relative_to(folder).parts)),
                  key=lambda p: (p.name.lower(), str(p)))


def list_videos(folder) -> list[Path]:
    return list_files(folder, "video")


def shrink(frame: np.ndarray, max_side: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return frame
    return cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def read_video(path, n_frames: int | None = None, transform=None):
    """Return (frames, next_frames, meta).

    frames      - n frames sampled evenly through the video (BGR, original resolution)
    next_frames - the frame straight after each sampled frame, used to measure motion
    meta        - file properties (resolution, fps, duration, size, bitrate)
    transform   - optional function applied to every frame (used by robustness_check.py)
    """
    s = get_settings()
    n_frames = n_frames or s.sampling["frames_per_video"]
    path = Path(path)
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise IOError(f"Could not open video: {path.name}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    frames, nexts = [], []
    if total >= 4:
        start = int(total * s.sampling["skip_start_fraction"])
        end = max(int(total * (1 - s.sampling["skip_end_fraction"])) - 2, 1)
        for i in np.unique(np.linspace(start, end, n_frames).astype(int)):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
            ok1, f1 = cap.read()
            ok2, f2 = cap.read()
            if ok1 and f1 is not None:
                frames.append(f1)
                nexts.append(f2 if ok2 and f2 is not None else f1)
    cap.release()

    if len(frames) < max(2, n_frames // 2):          # file does not support seeking
        cap = cv2.VideoCapture(str(path))
        allf = []
        while len(allf) < 3000:
            ok, f = cap.read()
            if not ok:
                break
            allf.append(shrink(f, 1080))
        cap.release()
        if not allf:
            raise IOError(f"No frames could be read from: {path.name}")
        total = total or len(allf)
        idxs = np.unique(np.linspace(0, max(len(allf) - 2, 0), n_frames).astype(int))
        frames = [allf[i] for i in idxs]
        nexts = [allf[min(i + 1, len(allf) - 1)] for i in idxs]

    if transform is not None:
        frames = [transform(f) for f in frames]
        nexts = [transform(f) for f in nexts]

    if not width or not height:
        height, width = frames[0].shape[:2]
    duration = total / fps if fps > 0 else 0.0
    size_mb = path.stat().st_size / 1e6
    meta = {
        "width": width, "height": height,
        "aspect": width / height if height else 0.0,
        "fps": fps, "duration_s": duration, "n_frames_total": total,
        "size_mb": size_mb,
        "bitrate_kbps": (size_mb * 8000 / duration) if duration > 0 else 0.0,
    }
    return frames, nexts, meta


def read_image(path, transform=None):
    """An image is treated as a one-frame video, so the visual plug-ins work unchanged."""
    path = Path(path)
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise IOError(f"Could not read image: {path.name}")
    if transform is not None:
        img = transform(img)
    h, w = img.shape[:2]
    size_mb = path.stat().st_size / 1e6
    meta = {"width": w, "height": h, "aspect": w / h if h else 0.0, "fps": 0.0, "duration_s": 0.0,
            "n_frames_total": 1, "size_mb": size_mb, "bitrate_kbps": 0.0, "megapixels": w * h / 1e6}
    return [img], [img], meta


def read_audio(path, max_seconds=60):
    """Mono float32 waveform and sample rate (first `max_seconds` only)."""
    import soundfile as sf
    path = Path(path)
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    data = data[: int(sr * max_seconds)].mean(axis=1)
    meta = {"sample_rate": sr, "duration_s": len(data) / sr if sr else 0.0, "size_mb": path.stat().st_size / 1e6,
            "channels": int(sf.info(str(path)).channels)}
    return data, sr, meta


def read_text(path):
    path = Path(path)
    raw = path.read_bytes()
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    meta = {"chars": len(text), "size_mb": len(raw) / 1e6}
    return text, meta
