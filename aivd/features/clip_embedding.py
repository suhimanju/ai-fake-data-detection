"""
Deep visual fingerprint: transfer learning by FEATURE EXTRACTION (Unit 3 lecture).
A pretrained CLIP Vision Transformer turns each frame into a 512-number vector;
a small classifier is trained on top. Same model family as the course's Lab 5.
"""
import os

import cv2
import numpy as np

from .base import FeatureExtractor, register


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
            # use_safetensors: download/load only the safe weights file (no pickle code, one 600 MB copy)
            from transformers import CLIPImageProcessor, CLIPVisionModelWithProjection
            self.torch = torch
            self.batch = settings.clip["batch_size"]
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            if os.environ.get("AIVD_OFFLINE_TEST") == "1":      # random weights, only for offline testing
                from transformers import CLIPVisionConfig
                self.processor = CLIPImageProcessor()
                self.model = CLIPVisionModelWithProjection(CLIPVisionConfig(projection_dim=512))
            else:
                name = settings.clip["model_name"]
                self.processor = CLIPImageProcessor.from_pretrained(name)
                self.model = CLIPVisionModelWithProjection.from_pretrained(name, use_safetensors=True)
            self.model.eval().to(self.device)
            print(f"[ok] CLIP model loaded on {self.device}")
            return True
        except Exception as e:  # noqa: BLE001
            ClipEmbedding.last_error = e
            print(f"[warning] CLIP model not available ({type(e).__name__}: {e}). "
                  "Continuing with forensic features only.")
            if is_policy_block(e):
                print(POLICY_HELP)
            from .. import model_auth
            print("  -> " + model_auth.explain_error(e))
            return False

    def pixel_values(self, frames_bgr):
        rgb = [cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in frames_bgr]
        return self.processor(images=rgb, return_tensors="pt")["pixel_values"]

    def embed_pixels(self, pix):
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(pix), self.batch):
                e = self.model(pixel_values=pix[i:i + self.batch].to(self.device)).image_embeds
                out.append((e / e.norm(dim=-1, keepdim=True)).cpu().numpy())
        return np.concatenate(out, axis=0)

    def extract(self, ctx):
        frames = self.embed_pixels(self.pixel_values(ctx.frames)).astype(np.float32)
        m = frames.mean(axis=0)
        return {"frames": frames, "mean": (m / (np.linalg.norm(m) + 1e-9)).astype(np.float32)}
