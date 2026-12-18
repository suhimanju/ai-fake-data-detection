"""v3.6 data-preparation core and evaluation additions: pHash, source groups, data audit, calibration, error costs,
model families and the model-aware image loader."""
import json
from pathlib import Path

import numpy as np
import pytest

from aivd import calibration, data_audit, model_registry
from aivd.grouping import sensitivity, source_groups
from aivd.source_fingerprint import hamming_matrix, phash

STORE = Path(__file__).resolve().parent.parent / "model_store"


def _img(seed, noise=0.0):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (24, 32, 3), dtype=np.uint8)
    import cv2
    img = cv2.resize(base, (320, 240), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    if noise:
        img = img + np.random.default_rng(seed + 99).normal(0, noise, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def test_phash_matches_near_duplicates_only():
    a, a2, b = phash(_img(1)), phash(_img(1, noise=3)), phash(_img(2))
    d = hamming_matrix([a, a2, b, None])
    assert d[0, 0] == 0 and d[0, 1] <= 6 and d[0, 2] > 16
    assert d[3, 0] == 64 and d[0, 3] == 64                       # a missing hash is never linked


def test_phash_groups_twins_and_never_merges_everything():
    names = [f"clip{i:03d}.mp4" for i in range(40)]             # 20 sources, each a clip and its re-encode
    y = np.array([(i // 2) % 2 for i in range(40)])
    hashes = [phash(_img(i // 2, noise=3 if i % 2 else 0)) for i in range(40)]
    g, info = source_groups(names, None, y, phashes=hashes, phash_max=10)
    assert info["n_groups"] == 20 and info["largest_group"] == 2 and info["phash_pairs"] >= 20
    same = [7] * 40                                              # every keyframe identical: must not become one blob
    g2, info2 = source_groups(names, None, y, phashes=same, phash_max=10)
    assert info2["largest_group"] <= 10


def test_sensitivity_rows():
    rng = np.random.default_rng(0)
    E = rng.normal(size=(30, 16))
    y = np.array([i % 2 for i in range(30)])
    rows = sensitivity([f"f{i}.mp4" for i in range(30)], E, y, [phash(_img(i)) for i in range(30)], [6, 10], [0.9, 0.95])
    assert len(rows) == 4 and all("n_groups" in r and "groups" in r for r in rows)


def test_calibration_fixes_overconfident_scores():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 600)
    raw = np.clip(0.5 + (y - 0.5) * 0.9 + rng.normal(0, 0.35, 600), 0.001, 0.999)   # overconfident and noisy
    cal, rep, q = calibration.calibrate(y, raw, 5, 0)
    assert rep["chosen"] in ("platt", "isotonic")
    assert rep["methods"][rep["chosen"]]["brier"] < rep["methods"]["none"]["brier"]
    assert len(q) == 600 and np.all((cal(raw) >= 0) & (cal(raw) <= 1))
    rel = calibration.reliability(y, raw)
    assert 0 <= rel["ece"] <= 1 and rel["bins"]


def test_cost_policy_prefers_catching_fakes():
    y = np.array([0] * 50 + [1] * 50)
    p = np.concatenate([np.linspace(0.0, 0.6, 50), np.linspace(0.3, 1.0, 50)])
    pol = calibration.cost_policy(y, p, cost_fn=5, cost_fp=1)
    assert pol["bayes_threshold"] == pytest.approx(1 / 6, abs=1e-3)
    assert pol["best_threshold"] <= 0.5
    assert pol["three_tier"]["sent_to_review"] > 0


def test_data_audit_flags_a_shortcut():
    items = [{"meta": {"fps": 30.0 if i < 10 else 24.0, "width": 720, "height": 1280}, "features": {}} for i in range(20)]
    y = np.array([0] * 10 + [1] * 10)
    a = data_audit.audit(items, y, [f"f{i}" for i in range(20)])
    fps = next(r for r in a["confounders"] if r["property"] == "fps")
    assert fps["flag"] == "shortcut risk" and any("Frames per second" in w for w in a["warnings"])
    width = next(r for r in a["confounders"] if r["property"] == "width")
    assert width["flag"] == "ok"


def test_model_families_and_type_detection():
    fams = model_registry.families()
    assert fams["resnet"]["plugin"] == "clip_embedding" and fams["gpt2"]["plugin"] == "text_perplexity"
    assert model_registry.family_for_type("resnet") == "resnet"
    assert model_registry.family_for_type("clip_vision_model") == "clip"
    assert model_registry.family_for_type("swinv2") == "swin"
    assert model_registry.family_for_type("unknown_thing") is None
    assert model_registry.FAMILY_PLUGIN.get("resnet") == "clip_embedding"
    with pytest.raises(ValueError):
        model_registry.remove_family("clip")


@pytest.mark.skipif(not (STORE / "resnet-18" / "model.safetensors").is_file(), reason="no local resnet-18 copy")
def test_resnet_loads_as_resnet_and_clip_loader_refuses_it():
    from transformers import CLIPVisionModelWithProjection

    from aivd.features.clip_embedding import ClipEmbedding, _load_checked, model_type_of

    folder = str(STORE / "resnet-18")
    assert model_type_of(folder) == "resnet"
    with pytest.raises(Exception):                               # the old bug: CLIP class on ResNet weights
        _load_checked(CLIPVisionModelWithProjection, folder, use_safetensors=True)

    class S:
        clip = {"model_name": folder, "batch_size": 4}
    ext = ClipEmbedding()
    assert ext.setup(S()) is True and ext.arch == "generic"
    v = ext.embed_pixels(ext.pixel_values([_img(3), _img(4)]))
    assert v.shape == (2, 512) and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-4)
