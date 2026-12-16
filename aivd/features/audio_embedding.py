"""
Deep audio fingerprint: transfer learning by FEATURE EXTRACTION, the audio twin of the CLIP plug-in.
A pretrained wav2vec 2.0 speech model turns each one-second window of the recording into a
768-number vector; a small classifier is trained on top (Unit 3: transfer learning; Lab 6: sequences).
"""
import os

import numpy as np

from .base import FeatureExtractor, register

TARGET_SR = 16000


@register
class AudioEmbedding(FeatureExtractor):
    name = "audio_embedding"
    modalities = ("audio",)
    kind = "embedding"
    embedding_key = "wav2vec"
    max_windows = 16

    last_error = None

    def setup(self, settings):
        from ..compat import prepare_transformers
        try:
            import torch
            prepare_transformers()
            from transformers import AutoFeatureExtractor, Wav2Vec2Config, Wav2Vec2Model
            self.torch = torch
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            if os.environ.get("AIVD_OFFLINE_TEST") == "1":      # random small weights, only for offline testing
                from transformers import Wav2Vec2FeatureExtractor
                self.processor = Wav2Vec2FeatureExtractor()
                self.model = Wav2Vec2Model(Wav2Vec2Config(hidden_size=64, num_hidden_layers=2, num_attention_heads=2,
                                                          intermediate_size=64))
            else:
                name = settings.audio.get("embedding_model", "facebook/wav2vec2-base")
                self.processor = AutoFeatureExtractor.from_pretrained(name)
                self.model = Wav2Vec2Model.from_pretrained(name, use_safetensors=True)
            self.model.eval().to(self.device)
            print(f"[ok] wav2vec 2.0 audio model loaded on {self.device}")
            return True
        except Exception as e:  # noqa: BLE001
            AudioEmbedding.last_error = e
            print(f"[warning] audio model not available ({type(e).__name__}: {e}). "
                  "Continuing with the audio spectrum measurements only.")
            from .. import model_auth
            print("  -> " + model_auth.explain_error(e))
            return False

    def windows(self, wave, sr):
        from scipy.signal import resample_poly
        if sr != TARGET_SR:
            g = np.gcd(int(sr), TARGET_SR)
            wave = resample_poly(wave, TARGET_SR // g, int(sr) // g).astype(np.float32)
        n = max(1, min(self.max_windows, len(wave) // TARGET_SR))
        if len(wave) < TARGET_SR:
            wave = np.pad(wave, (0, TARGET_SR - len(wave)))
        starts = np.linspace(0, len(wave) - TARGET_SR, n).astype(int)
        return [wave[s:s + TARGET_SR] for s in starts]

    def extract(self, ctx):
        wins = self.windows(ctx.wave, ctx.sr)
        inp = self.processor(wins, sampling_rate=TARGET_SR, return_tensors="pt", padding=True)
        with self.torch.no_grad():
            h = self.model(inp["input_values"].to(self.device)).last_hidden_state.mean(dim=1)
            h = h / h.norm(dim=-1, keepdim=True)
        frames = h.cpu().numpy().astype(np.float32)
        m = frames.mean(axis=0)
        return {"frames": frames, "mean": (m / (np.linalg.norm(m) + 1e-9)).astype(np.float32)}
