"""
Writing-style (stylometry) evidence for AI-generated text.
LLM text tends to have even sentence lengths (low 'burstiness'), common words,
fewer typos and a recognisable set of stock phrases.
"""
import re
from collections import Counter

import numpy as np

from .base import FeatureExtractor, mean, register, std

STOCK = ["delve", "furthermore", "moreover", "in conclusion", "it is important to note", "overall,",
         "additionally", "tapestry", "navigate", "landscape", "crucial", "foster", "in today's",
         "plays a vital role", "a testament to", "seamless", "robust", "leverage"]
STOP = set("the a an and or but if of to in on for with at by from as is are was were be been it this that these "
           "those i you he she we they my your our their not no so do does did have has had".split())


@register
class TextStyle(FeatureExtractor):
    name = "text_style"
    modalities = ("text",)
    FEATURES = {
        "txt_words": ("Number of words", "Writing style", "Length of the text analysed"),
        "txt_sent_len_mean": ("Average sentence length", "Writing style", "Words per sentence"),
        "txt_burstiness": ("Sentence-length variation", "Writing style", "Humans mix short and long sentences; LLM text is more even"),
        "txt_word_len_mean": ("Average word length", "Writing style", "Vocabulary complexity"),
        "txt_type_token": ("Vocabulary richness", "Writing style", "Share of distinct words (first 300 words)"),
        "txt_stopword_ratio": ("Function-word share", "Writing style", "Share of very common words"),
        "txt_punct_rate": ("Punctuation per word", "Writing style", "Commas, dashes, brackets and so on"),
        "txt_repeat_trigram": ("Repeated 3-word phrases", "Writing style", "Templated or repetitive phrasing"),
        "txt_stock_phrases": ("Stock LLM phrases per 100 words", "Writing style", "Words like 'delve', 'moreover', 'tapestry'"),
        "txt_typo_signals": ("Informal or typo signals per 100 words", "Writing style", "Lower-case 'i', doubled spaces, '!!', 'lol'; rare in LLM text"),
    }

    def extract(self, ctx):
        text = ctx.text
        words = re.findall(r"[A-Za-z']+", text)
        lw = [w.lower() for w in words]
        sents = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
        slen = [len(re.findall(r"[A-Za-z']+", s)) for s in sents] or [0]
        n = max(len(words), 1)
        tri = Counter(zip(lw, lw[1:], lw[2:]))
        low = text.lower()
        typo = len(re.findall(r"(?<![A-Za-z])i(?![A-Za-z'])", text)) + text.count("  ") + text.count("!!") \
            + len(re.findall(r"\b(lol|gonna|wanna|tbh|idk)\b", low))
        return {"txt_words": len(words), "txt_sent_len_mean": mean(slen),
                "txt_burstiness": std(slen) / (mean(slen) + 1e-6),
                "txt_word_len_mean": float(np.mean([len(w) for w in words])) if words else 0.0,
                "txt_type_token": len(set(lw[:300])) / max(len(lw[:300]), 1),
                "txt_stopword_ratio": sum(w in STOP for w in lw) / n,
                "txt_punct_rate": len(re.findall(r"[,;:\-—()\"]", text)) / n,
                "txt_repeat_trigram": sum(c - 1 for c in tri.values() if c > 1) / n,
                "txt_stock_phrases": 100 * sum(low.count(p) for p in STOCK) / n,
                "txt_typo_signals": 100 * typo / n}
