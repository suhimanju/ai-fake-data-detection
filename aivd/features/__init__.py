"""Loads every feature plug-in in this folder (files not starting with _)."""
import importlib
import pkgutil
from pathlib import Path

from .base import REGISTRY, FeatureExtractor, VideoContext, register  # noqa: F401

for _m in pkgutil.iter_modules([str(Path(__file__).parent)]):
    if not _m.name.startswith("_") and _m.name != "base":
        importlib.import_module(f"{__name__}.{_m.name}")


def load_extractors(settings, modality="video", include_embeddings=True, verbose=True):
    """Instantiate the extractors switched on in settings.json that support `modality`."""
    out = []
    for name, on in settings.features["enabled"].items():
        if not on:
            continue
        if name in REGISTRY and modality not in REGISTRY[name].modalities:
            continue
        if name not in REGISTRY:
            print(f"[warning] feature '{name}' is enabled in settings.json but no plug-in has that name")
            continue
        cls = REGISTRY[name]
        if cls.kind == "embedding" and not include_embeddings:
            continue
        ext = cls()
        if ext.setup(settings) is not False:
            out.append(ext)
    if verbose:
        print(f"[ok] Feature plug-ins for {modality}: " + ", ".join(e.name for e in out))
    return out


def feature_catalog(extractors):
    """column -> (label, group, meaning) for every scalar feature that will be produced."""
    cat = {}
    for e in extractors:
        if e.kind == "scalar":
            cat.update(e.FEATURES)
    return cat
