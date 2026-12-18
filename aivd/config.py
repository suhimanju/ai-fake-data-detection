"""Loads the JSON settings in configs/ so every script uses the same values."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_DIR / "configs"


def _strip_notes(obj):
    """Drop keys that start with '_' (they are human notes in the JSON files)."""
    if isinstance(obj, dict):
        return {k: _strip_notes(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_notes(v) for v in obj]
    return obj


def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return _strip_notes(json.load(f))


def save_json(data, path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=_to_builtin)


def _to_builtin(o):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:
        pass
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"Not JSON serialisable: {type(o)}")


GROUPING_DEFAULTS = {"fingerprint_model": "model_store/resnet-18", "phash_max_distance": 10, "cosine_threshold": 0.90,
                     "max_group_share": 0.25, "min_groups_per_class": 5, "kmeans_max_clusters": 20,
                     "sensitivity_phash": [6, 8, 10, 12], "sensitivity_cosine": [0.85, 0.90, 0.95]}
COST_DEFAULTS = {"false_negative": 5.0, "false_positive": 1.0}
CALIBRATION_DEFAULTS = {"methods": ["none", "platt", "isotonic"], "bins": 10}


class Settings:
    """Dot-access wrapper around configs/settings.json plus resolved folder paths."""

    def __init__(self, raw: dict, rules: dict):
        self.raw = raw
        self.rules = rules
        p = raw["paths"]
        self.raw_dir = PROJECT_DIR / p["raw_dir"]
        self.train_dir = PROJECT_DIR / p["train_dir"]
        self.test_dir = PROJECT_DIR / p["test_dir"]
        self.sample_dir = PROJECT_DIR / p["sample_dir"]
        self.manifest_dir = PROJECT_DIR / p["manifest_dir"]
        self.models_dir = PROJECT_DIR / p["models_dir"]
        self.output_dir = PROJECT_DIR / p["output_dir"]
        self.sampling = raw["sampling"]
        self.features = raw["features"]
        self.clip = raw["clip"]
        self.models = raw["models"]
        self.verdict = raw["verdict"]
        self.evaluation = raw["evaluation"]
        self.robustness = raw.get("robustness", {})
        self.audio = raw.get("audio", {"max_seconds": 60})
        self.text = raw.get("text", {"perplexity_model": "gpt2", "max_tokens": 512})
        self.report = raw.get("report", {"enabled": False})
        self.grouping = {**GROUPING_DEFAULTS, **raw.get("grouping", {})}
        self.costs = {**COST_DEFAULTS, **raw.get("costs", {})}
        self.calibration = {**CALIBRATION_DEFAULTS, **raw.get("calibration", {})}
        self.enabled_modalities = raw.get("modalities", {}).get("enabled", ["video"])
        self.default_modality = raw.get("modalities", {}).get("default", "video")
        self.modality_specs = {k: v for k, v in rules["modalities"].items() if k in self.enabled_modalities}
        self.ext_to_modality = {e.lower(): m for m, spec in self.modality_specs.items() for e in spec["extensions"]}
        self.real_aliases = {a.lower() for a in rules["real_aliases"]}
        self.fake_aliases = {a.lower() for a in rules["fake_aliases"]}

    def label_folders(self, modality):
        spec = self.modality_specs[modality]
        return spec["real_folder"], spec["fake_folder"]

    def models_dir_for(self, modality):
        return self.models_dir / modality


_SAMPLING_OVERRIDE: dict = {}


def set_sampling_override(values: dict | None):
    """Make every later get_settings() in this process read frames the way the loaded detector was trained
    (set by tools/predict.py from the model card). None or {} clears it."""
    _SAMPLING_OVERRIDE.clear()
    if values:
        _SAMPLING_OVERRIDE.update({k: v for k, v in values.items()
                                   if k in ("frames_per_video", "skip_start_fraction", "skip_end_fraction")})
    get_settings().sampling.update(_SAMPLING_OVERRIDE)    # the cached settings object is shared: update it in place


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    raw = load_json(CONFIG_DIR / "settings.json")
    if _SAMPLING_OVERRIDE:
        raw = {**raw, "sampling": {**raw.get("sampling", {}), **_SAMPLING_OVERRIDE}}
    return Settings(raw, load_json(CONFIG_DIR / "dataset_rules.json"))


TRAINING_DEFAULTS = {"recommended_files_per_class": 50, "min_files_per_class_warn": 20, "imbalance_ratio_warn": 3,
                     "large_dataset_files": 400, "large_dataset_gb": 5, "partial_default_per_class": 100,
                     "folder_auto_partial": False, "folder_partial_per_class": 100, "zip_prompt_mb": 500,
                     "seconds_per_file": {"video": 4, "image": 0.6, "audio": 2, "text": 0.3}}


def training_guidance() -> dict:
    """Thresholds for the training advice (configs/server.json -> training), with safe defaults."""
    try:
        raw = load_json(CONFIG_DIR / "server.json").get("training", {})
    except (OSError, ValueError):
        raw = {}
    return {**TRAINING_DEFAULTS, **raw, "seconds_per_file": {**TRAINING_DEFAULTS["seconds_per_file"],
                                                              **(raw.get("seconds_per_file") or {})}}
