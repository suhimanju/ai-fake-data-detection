"""
Deep visual fingerprint: transfer learning by FEATURE EXTRACTION (Unit 3 lecture).
A pretrained image model turns each frame into a vector; a small classifier is trained on top.

The model is the one chosen for the run (Train page or --embedding-model). It is loaded with the class that
matches its own config.json, so the choice is honoured:
  * CLIP (model_type 'clip' / 'clip_vision_model')  -> CLIPVisionModelWithProjection, 512-number image embedding
  * any other image model (ResNet, ViT, ConvNeXt, DINOv2, EfficientNet, Swin ...) -> AutoModel, pooled output
If (almost) none of the pretrained weights load, the plug-in refuses to run instead of silently using a model with
random weights (that is what happened when a ResNet folder was forced through the CLIP loader).

The plug-in keeps its historical name ('clip_embedding') and embedding key ('clip') so trained detectors, caches,
reports and the API keep working.
"""
import json
import os
from pathlib import Path

import cv2
import numpy as np

from .base import FeatureExtractor, register

CLIP_TYPES = ("clip", "clip_vision_model")


def model_type_of(name) -> str:
    """model_type from a local folder's config.json, or from the Hugging Face config of an online id."""
    p = Path(str(name))
    cfg = p / "config.json"
    if cfg.is_file():
        try:
            c = json.loads(cfg.read_text(encoding="utf-8"))
            return str(c.get("model_type", "")).lower()
        except Exception:  # noqa: BLE001
            return ""
    if "clip" in str(name).lower():
        return "clip"
    try:
        from transformers import AutoConfig
        return str(AutoConfig.from_pretrained(str(name)).model_type).lower()
    except Exception:  # noqa: BLE001
        return ""


def _safetensors_flag(name):
    """Prefer the safe weights file; a local folder that only has pytorch_model.bin is still allowed."""
    p = Path(str(name))
    if p.is_dir():
        return True if any(p.glob("*.safetensors")) else None
    return True


def _load_checked(cls, name, **kw):
    """from_pretrained, then make sure the pretrained weights were really used (not random initialisation)."""
    try:
        model, info = cls.from_pretrained(name, output_loading_info=True, **kw)
    except TypeError:                               # very old/new transformers without output_loading_info
        return cls.from_pretrained(name, **kw), None
    n_params = len(model.state_dict())
    missing = len(info.get("missing_keys") or []) if isinstance(info, dict) else 0
    if n_params and missing / n_params > 0.5:
        raise RuntimeError(f"only {n_params - missing} of {n_params} weight tensors could be loaded from {name}: "
                           "the folder does not hold weights for this kind of model")
    return model, info


@register
class ClipEmbedding(FeatureExtractor):
    name = "clip_embedding"
    modalities = ("video", "image")
    kind = "embedding"
    embedding_key = "clip"

    last_error = None

    def setup(self, settings):
        from ..compat import POLICY_HELP, is_policy_block, prepare_transformers
        try:
            import torch
            note = prepare_transformers()
            if note:
                print(f"[info] {note}")
            self.torch = torch
            self.batch = settings.clip["batch_size"]
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            name = settings.clip["model_name"]
            mtype = model_type_of(name)
            self.model_type = mtype or "clip"
            local_real = Path(str(name)).is_dir() and any(Path(str(name)).glob("*.safetensors"))
            known_other = bool(mtype) and mtype not in CLIP_TYPES
            if os.environ.get("AIVD_OFFLINE_TEST") == "1" and not (local_real and known_other):
                # random weights, only for offline testing (a real local non-CLIP folder is still loaded for real)
                from transformers import CLIPImageProcessor, CLIPVisionConfig, CLIPVisionModelWithProjection
                self.arch = "clip"
                self.processor = CLIPImageProcessor()
                self.model = CLIPVisionModelWithProjection(CLIPVisionConfig(projection_dim=512))
            elif mtype in CLIP_TYPES or not mtype:
                from transformers import CLIPImageProcessor, CLIPVisionModelWithProjection
                self.arch = "clip"
                self.processor = CLIPImageProcessor.from_pretrained(name)
                self.model, _ = _load_checked(CLIPVisionModelWithProjection, name,
                                              use_safetensors=_safetensors_flag(name))
            else:
                from transformers import AutoImageProcessor, AutoModel
                self.arch = "generic"
                self.processor = AutoImageProcessor.from_pretrained(name)
                self.model, _ = _load_checked(AutoModel, name, use_safetensors=_safetensors_flag(name))
            self.model.eval().to(self.device)
            label = "CLIP" if self.arch == "clip" else f"{mtype or 'image'} ({Path(str(name)).name})"
            print(f"[ok] {label} model loaded on {self.device}" + ("" if self.arch == "clip" else
                  " - pretrained weights checked"))
            return True
        except Exception as e:  # noqa: BLE001
            ClipEmbedding.last_error = e
            print(f"[warning] pretrained image model not available ({type(e).__name__}: {e}). "
                  "Continuing with forensic features only.")
            if is_policy_block(e):
                print(POLICY_HELP)
            from .. import model_auth
            print("  -> " + model_auth.explain_error(e))
            return False

    def pixel_values(self, frames_bgr):
        rgb = [cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in frames_bgr]
        return self.processor(images=rgb, return_tensors="pt")["pixel_values"]

    def _forward(self, pix):
        if getattr(self, "arch", "clip") == "clip":
            return self.model(pixel_values=pix).image_embeds
        out = self.model(pixel_values=pix)
        pooled = getattr(out, "pooler_output", None)
        if pooled is None:
            h = out.last_hidden_state
            pooled = h.mean(dim=1) if h.dim() == 3 else h.mean(dim=(2, 3))
        return pooled.reshape(pooled.shape[0], -1)

    def embed_pixels(self, pix):
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(pix), self.batch):
                e = self._forward(pix[i:i + self.batch].to(self.device)).float()
                out.append((e / e.norm(dim=-1, keepdim=True).clamp_min(1e-9)).cpu().numpy())
        return np.concatenate(out, axis=0)

    def extract(self, ctx):
        frames = self.embed_pixels(self.pixel_values(ctx.frames)).astype(np.float32)
        m = frames.mean(axis=0)
        return {"frames": frames, "mean": (m / (np.linalg.norm(m) + 1e-9)).astype(np.float32)}
