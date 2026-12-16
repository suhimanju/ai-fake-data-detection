"""
How predictable the text is to a small language model (GPT-2).
LLM-written text tends to have LOW perplexity and LOW variation between sentences,
because it was produced by picking likely next words (Unit 3 deck: next-word prediction).
"""
import math
import os
import re

import numpy as np

from .base import FeatureExtractor, register


@register
class TextPerplexity(FeatureExtractor):
    name = "text_perplexity"
    modalities = ("text",)
    FEATURES = {
        "txt_perplexity": ("Language-model perplexity (log)", "Language model", "Low = very predictable text, typical of LLM output"),
        "txt_ppl_sentence_std": ("Perplexity variation between sentences", "Language model", "Human writing swings between predictable and surprising sentences"),
    }

    def setup(self, settings):
        from ..compat import BLOCKED, prepare_transformers
        try:
            prepare_transformers()
            if "regex" in BLOCKED and os.environ.get("AIVD_OFFLINE_TEST") != "1":
                print("[warning] text perplexity needs the 'regex' library, which is blocked on this computer; "
                      "text detection will use writing-style features only")
                return False
            import torch
            from transformers import AutoTokenizer, GPT2Config, GPT2LMHeadModel
            self.torch = torch
            self.max_tokens = settings.text["max_tokens"]
            if os.environ.get("AIVD_OFFLINE_TEST") == "1":
                from transformers import GPT2TokenizerFast  # noqa: F401
                self.tok = None
                self.model = GPT2LMHeadModel(GPT2Config(n_layer=2, n_head=2, n_embd=64)).eval()
            else:
                name = settings.text["perplexity_model"]
                self.tok = AutoTokenizer.from_pretrained(name)
                self.model = GPT2LMHeadModel.from_pretrained(name, use_safetensors=True).eval()
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[warning] text perplexity model not available ({type(e).__name__}: {e}); skipping it")
            from .. import model_auth
            print("  -> " + model_auth.explain_error(e))
            return False

    def _ids(self, text):
        if self.tok is None:                     # offline test: bytes as token ids
            return [b % 50257 for b in text.encode()[: self.max_tokens]]
        return self.tok(text, truncation=True, max_length=self.max_tokens)["input_ids"]

    def _logppl(self, text):
        ids = self._ids(text)
        if len(ids) < 3:
            return float("nan")
        with self.torch.no_grad():
            t = self.torch.tensor([ids])
            loss = self.model(t, labels=t).loss.item()
        return loss                              # log of perplexity

    def extract(self, ctx):
        sents = [s for s in re.split(r"(?<=[.!?])\s+", ctx.text.strip()) if len(s.split()) >= 5][:25]
        per = [self._logppl(s) for s in sents]
        per = [p for p in per if not math.isnan(p)]
        return {"txt_perplexity": self._logppl(ctx.text),
                "txt_ppl_sentence_std": float(np.std(per)) if len(per) > 1 else float("nan")}
