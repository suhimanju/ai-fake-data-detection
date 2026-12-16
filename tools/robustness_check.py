"""
Robustness check (course Lab 4 adversarial noise and Lab 7 deepfake-detector evasion).

Re-scores a sample of training videos after transformations an attacker or a social
platform could apply (JPEG compression, resizing, noise) and reports how much p_fake
moves and how accuracy changes. Results: models/robustness.json (shown in the app).

    python tools/robustness_check.py            # uses settings.json -> robustness
    python tools/robustness_check.py --n 12     # quicker
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root, so 'aivd' imports work

import argparse
import time

try:
    import cv2
    import numpy as np

    from aivd.config import get_settings, save_json
    from aivd.detector import Detector
    from aivd.extract import extract_item
    from aivd.features import load_extractors
    from aivd.organize import manifest_files
except ImportError as _e:  # e.g. Windows Smart App Control blocked a library file
    from aivd.compat import explain_import_error
    explain_import_error(_e, "the robustness check")


def make_transform(t):
    if t["type"] == "jpeg":
        q = int(t["quality"])
        return lambda f: cv2.imdecode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, q])[1], cv2.IMREAD_COLOR)
    if t["type"] == "resize":
        sc = float(t["scale"])
        return lambda f: cv2.resize(f, (max(16, int(f.shape[1] * sc)), max(16, int(f.shape[0] * sc))),
                                    interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
    if t["type"] == "noise":
        sg = float(t["sigma"])
        rng = np.random.default_rng(0)
        return lambda f: np.clip(f.astype(np.float32) + rng.normal(0, sg, f.shape), 0, 255).astype(np.uint8)
    raise ValueError(f"unknown transform type {t['type']}")


def main():
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=s.robustness.get("n_videos", 30))
    ap.add_argument("--modality", default="video", choices=["video", "image"])
    a = ap.parse_args()
    det = Detector.load(a.modality)
    from tools.predict import apply_trained_model_choice
    apply_trained_model_choice(s, a.modality)            # same pretrained model as the training
    ext = load_extractors(s, a.modality, include_embeddings=det.uses_embedding)
    if det.uses_embedding and not any(e.kind == "embedding" for e in ext):
        det.disable_embedding()
    rng = np.random.default_rng(0)
    rf, ff = s.label_folders(a.modality)
    real = manifest_files("train", a.modality, "real")      # only files taken from data/raw/train
    fake = manifest_files("train", a.modality, "fake")
    k = max(1, a.n // 2)
    pick = [(p, 0) for p in rng.permutation(real)[:k]] + [(p, 1) for p in rng.permutation(fake)[:k]]
    y = np.array([lab for _, lab in pick])
    print(f"Robustness check on {len(pick)} training {a.modality} files (note: these were seen in training)")
    base = np.array([det.predict([extract_item(p, ext, modality=a.modality)]).p_fake[0] for p, _ in pick])
    out = {"created": time.strftime("%Y-%m-%d %H:%M"), "n_videos": len(pick),
           "baseline_accuracy": float(((base > 0.5) == y).mean()), "transforms": []}
    for t in s.robustness["transforms"]:
        fn = make_transform(t)
        ps = np.array([det.predict([extract_item(p, ext, transform=fn, modality=a.modality)]).p_fake[0] for p, _ in pick])
        res = {"name": t["name"], "accuracy": float(((ps > 0.5) == y).mean()),
               "mean_shift_real": float((ps - base)[y == 0].mean()),
               "mean_shift_ai": float((ps - base)[y == 1].mean()),
               "ai_missed_after": int(((ps <= 0.5) & (y == 1)).sum()),
               "real_flagged_after": int(((ps > 0.5) & (y == 0)).sum())}
        out["transforms"].append(res)
        print(f"  {t['name']:16s} accuracy {res['accuracy']:.2f} (baseline {out['baseline_accuracy']:.2f})  "
              f"shift real {res['mean_shift_real']:+.3f}  shift AI {res['mean_shift_ai']:+.3f}")
    save_json(out, s.models_dir_for(a.modality) / "robustness.json")
    print(f"[done] saved {s.models_dir_for(a.modality) / 'robustness.json'}")


if __name__ == "__main__":
    try:
        main()
    except ImportError as _e:      # a library file blocked by Windows while loading the model
        from aivd.compat import explain_import_error
        explain_import_error(_e, "the robustness check")
