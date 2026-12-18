"""
Source fingerprints for leakage-free validation (Team Phoenix data-preparation core).

Each video (or image) gets two fingerprints taken from its middle keyframe:
  * a 64-bit perceptual hash (pHash, DCT of a 32x32 grey thumbnail) - near-identical frames differ by few bits;
  * a frozen ResNet-18 embedding (ImageNet weights, 512 numbers, unit length) - same scene / same clip.

They do NOT depend on the model chosen for training, so a broken or unusual training model can never distort the
source groups. Used by aivd/grouping.py (union-find) and aivd/data_audit.py (K-Means scene clusters).
Results are cached in models/<type>/fingerprint_cache.joblib, keyed by file path, size and modification time.
Nothing here ever stops a training run: on any problem the fingerprint is simply missing and the log says why.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import cv2
import numpy as np

from .config import PROJECT_DIR


# ---------------------------------------------------------------- pHash
def phash(bgr) -> int:
    """64-bit perceptual hash (same idea as imagehash.phash): DCT of a 32x32 grey image, 8x8 low frequencies,
    each bit = coefficient above the median."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    g = cv2.resize(g, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    d = cv2.dct(g)[:8, :8]
    bits = (d > np.median(d)).flatten()
    return int(sum(1 << i for i, b in enumerate(bits) if b))


def hamming_matrix(hashes) -> np.ndarray:
    """Pairwise Hamming distances (n x n) between 64-bit hashes; None entries get distance 64 (never linked)."""
    n = len(hashes)
    ok = np.array([h is not None for h in hashes])
    h = np.array([int(x) if x is not None else 0 for x in hashes], dtype=np.uint64)
    x = h[:, None] ^ h[None, :]
    b = x.view(np.uint8).reshape(n, n, 8)
    d = np.unpackbits(b, axis=2).sum(axis=2).astype(np.int16)
    d[~ok, :] = 64
    d[:, ~ok] = 64
    return d


# ---------------------------------------------------------------- keyframe
def middle_frame(path, modality="video"):
    path = Path(path)
    if modality == "image":
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None:
            from .media_io import read_image
            img = read_image(path)[0][0]
        return img
    cap = cv2.VideoCapture(str(path))
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frame = None
        if total > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, total // 2))
            ok, frame = cap.read()
            if not ok:
                frame = None
        if frame is None:                                   # no seeking: read from the start
            cap.release()
            cap = cv2.VideoCapture(str(path))
            frames = []
            while len(frames) < 600:
                ok, f = cap.read()
                if not ok:
                    break
                frames.append(f)
            frame = frames[len(frames) // 2] if frames else None
        return frame
    finally:
        cap.release()


# ---------------------------------------------------------------- frozen ResNet-18
class ResNetFingerprinter:
    """Frozen ImageNet ResNet-18 from a local folder (default model_store/resnet-18). Never raises."""

    def __init__(self, folder):
        self.ok, self.note, self.model = False, "", None
        p = Path(str(folder))
        if not p.is_absolute():
            p = PROJECT_DIR / p
        self.folder = p
        if not (p / "config.json").is_file():
            self.note = f"fingerprint model folder not found: {p} (pHash and file names are used)"
            return
        try:
            from .compat import prepare_transformers
            prepare_transformers()
            import torch
            from transformers import AutoImageProcessor, AutoModel
            from .features.clip_embedding import _load_checked, _safetensors_flag
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            self.torch = torch
            self.processor = AutoImageProcessor.from_pretrained(str(p))
            self.model, _ = _load_checked(AutoModel, str(p), use_safetensors=_safetensors_flag(p))
            self.model.eval()
            self.ok = True
        except Exception as e:  # noqa: BLE001
            self.note = f"fingerprint model could not be loaded ({type(e).__name__}: {e}); pHash and file names are used"

    def embed(self, frames_bgr, batch=32):
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(frames_bgr), batch):
                rgb = [cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in frames_bgr[i:i + batch]]
                pix = self.processor(images=rgb, return_tensors="pt")["pixel_values"]
                o = self.model(pixel_values=pix)
                v = getattr(o, "pooler_output", None)
                if v is None:
                    h = o.last_hidden_state
                    v = h.mean(dim=1) if h.dim() == 3 else h.mean(dim=(2, 3))
                v = v.reshape(v.shape[0], -1).float()
                out.append((v / v.norm(dim=-1, keepdim=True).clamp_min(1e-9)).numpy())
        return np.concatenate(out, axis=0) if out else np.zeros((0, 512), np.float32)


# ---------------------------------------------------------------- one call for training
def compute_fingerprints(paths, modality, settings, out_dir, log=print):
    """Returns (phashes: list[int|None], embeddings: np.ndarray|None, info: dict) aligned with `paths`."""
    import joblib
    g = settings.grouping
    info = {"phash": True, "embedding_model": None, "n_files": len(paths), "n_failed": 0, "note": "",
            "cache_hits": 0, "seconds": 0.0}
    t0 = time.time()
    cache_file = Path(out_dir) / "fingerprint_cache.joblib"
    cache = {}
    try:
        if cache_file.exists():
            cache = joblib.load(cache_file) or {}
    except Exception:  # noqa: BLE001
        cache = {}
    model_tag = str(g.get("fingerprint_model"))

    def key(p):
        st = Path(p).stat()
        return f"{p}|{st.st_size}|{int(st.st_mtime)}"

    keys, todo, key_of = [], [], {}
    for p in paths:
        try:
            k = key(p)
        except OSError:
            k = None
        keys.append(k)
        key_of[str(p)] = k
        if k is None or k not in cache or cache[k].get("model") != model_tag:
            todo.append(p)
    info["cache_hits"] = len(paths) - len(todo)
    fp = None
    if todo:
        fp = ResNetFingerprinter(g.get("fingerprint_model", "model_store/resnet-18"))
        if not fp.ok:
            info["note"] = fp.note
            log(f"  [info] {fp.note}")
        frames, owners = [], []
        for i, p in enumerate(todo):
            try:
                f = middle_frame(p, modality)
            except Exception:  # noqa: BLE001
                f = None
            k = key_of.get(str(p))
            entry = {"model": model_tag, "phash": None, "emb": None}
            if f is not None:
                entry["phash"] = phash(f)
                if fp.ok:
                    frames.append(f)
                    owners.append(k)
            if k:
                cache[k] = entry
            if len(frames) >= 64 or (i == len(todo) - 1 and frames):
                embs = fp.embed(frames)
                for kk, e in zip(owners, embs):
                    if kk:
                        cache[kk]["emb"] = e.astype(np.float32)
                frames, owners = [], []
            if (i + 1) % 200 == 0:
                log(f"  [fingerprints] {i + 1}/{len(todo)} keyframes")
        try:
            joblib.dump(cache, cache_file)
        except OSError:
            pass
    ph = [cache.get(k, {}).get("phash") if k else None for k in keys]
    em = [cache.get(k, {}).get("emb") if k else None for k in keys]
    info["n_failed"] = sum(1 for h in ph if h is None)
    E = None
    if em and all(e is not None for e in em):
        E = np.stack(em).astype(np.float32)
        info["embedding_model"] = "ResNet-18 (ImageNet, frozen): " + model_tag
    elif any(e is not None for e in em):
        info["note"] = (info["note"] + " " if info["note"] else "") + \
            "some keyframes have no ResNet fingerprint, so only pHash and file names are used for grouping"
    info["seconds"] = round(time.time() - t0, 1)
    return ph, E, info
