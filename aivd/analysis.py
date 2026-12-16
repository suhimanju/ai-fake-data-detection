"""
Analyse ONE file and explain the result: used by the REST API (POST /api/v1/analyses).

Returns a plain dictionary (JSON-ready) with the probability, the verdict, the evidence sentences,
the strongest measurements (SHAP) and the evidence pictures, which are saved as PNG files in
outputs/analyses/<analysis_id>/ so a client can download them.
"""
from __future__ import annotations

import math
import time
import uuid
from pathlib import Path

import numpy as np

from .config import get_settings, save_json
from .detector import occlusion_heatmap, overlay_heat
from .extract import extract_item
from .media_io import modality_of


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, 4)


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _shap_chart(sh, path):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(7, 3.4))
    shp = sh.iloc[::-1]
    ax.barh(shp["label"], shp["shap"], color=["#c0392b" if x > 0 else "#27ae60" for x in shp["shap"]])
    ax.axvline(0, color="k", lw=0.8)
    ax.set_xlabel("SHAP impact (red = towards AI, green = towards real)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _frames_grid(frames, scores, path):
    plt = _plt()
    n = len(frames)
    cols = min(8, n)
    rows = int(math.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 1.6, rows * 1.45))
    axes = np.atleast_1d(axes).ravel()
    for ax in axes:
        ax.axis("off")
    for i, (f, sc) in enumerate(zip(frames, scores)):
        axes[i].imshow(f[..., ::-1])
        axes[i].set_title(f"{i + 1}: {sc:.2f}", fontsize=8, color="#c0392b" if sc > 0.5 else "#1e8449")
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def _audio_chart(wave, sr, path):
    from scipy.signal import stft
    plt = _plt()
    f_, t_, z = stft(wave, fs=sr, nperseg=1024, noverlap=768)
    fig, ax = plt.subplots(1, 2, figsize=(11, 3))
    ax[0].plot(np.arange(len(wave)) / sr, wave, lw=0.4)
    ax[0].set_xlabel("seconds")
    ax[0].set_title("Waveform")
    ax[1].pcolormesh(t_, f_ / 1000, 20 * np.log10(np.abs(z) + 1e-6), shading="auto", cmap="magma")
    ax[1].set_ylabel("kHz")
    ax[1].set_title("Spectrogram")
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def analyse_file(path: Path, engines: dict, data_type: str = "auto", out_root: Path | None = None,
                 heatmap: bool = True, original_name: str | None = None) -> dict:
    """engines: {data_type: (Detector, extractors)} as returned by tools.predict.load_engines."""
    s = get_settings()
    path = Path(path)
    detected = modality_of(path)
    m = detected if data_type in (None, "", "auto") else data_type
    if detected is None:
        raise ValueError(f"'{path.suffix}' files are not supported. Supported: {', '.join(sorted(s.ext_to_modality))}")
    if m != detected:
        raise ValueError(f"you chose '{m}' but this is a {detected} file ({path.suffix})")
    if m not in engines:
        raise LookupError(f"no trained {m} model yet - train one first (Train page or POST /api/v1/training)")
    det, ext = engines[m]
    aid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    out = (out_root or s.output_dir / "analyses") / aid
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    item = extract_item(path, ext, keep_frames=True, modality=m)
    r = det.predict([item]).iloc[0]
    sh = det.explain(item)
    images = {}
    _shap_chart(sh, out / "shap.png")
    images["shap"] = "shap.png"

    frame_scores, top_frames = [], []
    emb_ext = next((e for e in ext if e.kind == "embedding"), None)
    if det.uses_embedding and emb_ext is not None and det.embedding_key in item["embeddings"]:
        frame_scores = [float(x) for x in det.frame_scores(item["embeddings"][det.embedding_key]["frames"])]
    if m == "video" and frame_scores and item.get("frames"):
        _frames_grid(item["frames"], frame_scores, out / "frames.png")
        images["frames"] = "frames.png"
    if m in ("video", "image") and heatmap and frame_scores and emb_ext is not None and item.get("frames") \
            and hasattr(emb_ext, "pixel_values"):
        import cv2
        k = int(np.argmax(frame_scores))
        img, heat = occlusion_heatmap(emb_ext, item["frames"][k], det.frame_scores)
        cv2.imwrite(str(out / "heatmap_input.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        cv2.imwrite(str(out / "heatmap.png"), cv2.cvtColor(overlay_heat(img, heat), cv2.COLOR_RGB2BGR))
        images["heatmap_input"] = "heatmap_input.png"
        images["heatmap"] = "heatmap.png"
        # the three most suspicious frames, each with its own heatmap (shown in the app's inspector)
        order = [int(i) for i in np.argsort(frame_scores)[::-1][:3]]
        for rank, fi in enumerate(order, 1):
            if fi == k:
                cv2.imwrite(str(out / f"top{rank}.png"), cv2.cvtColor(overlay_heat(img, heat), cv2.COLOR_RGB2BGR))
            else:
                im2, ht2 = occlusion_heatmap(emb_ext, item["frames"][fi], det.frame_scores)
                cv2.imwrite(str(out / f"top{rank}.png"), cv2.cvtColor(overlay_heat(im2, ht2), cv2.COLOR_RGB2BGR))
            images[f"top{rank}"] = f"top{rank}.png"
            top_frames.append({"rank": rank, "frame": fi + 1, "p_frame": round(frame_scores[fi], 4), "image": f"top{rank}.png"})
    if m == "audio" and item.get("wave") is not None:
        _audio_chart(item["wave"], item["sr"], out / "audio.png")
        images["audio"] = "audio.png"

    signals, evidence = [], []
    for _, row in sh.iterrows():
        direction = "ai" if row["shap"] > 0 else "real"
        signals.append({"feature": row["feature"], "label": row["label"], "group": row["group"],
                        "meaning": row["meaning"], "value": _num(row["value"]), "shap": _num(row["shap"]),
                        "direction": direction})
    for sg in signals[:4]:
        side = "AI-generated" if sg["direction"] == "ai" else "real"
        evidence.append(f"{sg['label']} = {sg['value']:.3g} pushes towards {side} (impact {sg['shap']:+.3f}). "
                        f"{sg['meaning']}" if sg["value"] is not None else f"{sg['label']}: {sg['meaning']}")

    result = {
        "analysis_id": aid, "filename": original_name or path.name, "data_type": m,
        "p_fake": _num(r["p_fake"]), "p_forensic": _num(r.get("p_forensic")), "p_embedding": _num(r.get("p_embedding")),
        "verdict": r["verdict"],
        "thresholds": {"likely_real_below": s.verdict["real_below"], "likely_ai_above": s.verdict["ai_above"]},
        "model": {"forensic": det.forensic_name, "embedding": det.embedding_name if det.uses_embedding else None,
                  "weight_forensic": _num(det.weight_forensic)},
        "evidence": evidence, "signals": signals, "top_frames": top_frames,
        "peak_frame": (int(np.argmax(frame_scores)) + 1) if frame_scores else None,
        "peak_p": round(max(frame_scores), 4) if frame_scores else None, "frame_scores": [round(x, 4) for x in frame_scores],
        "warnings": list(item.get("errors", [])),
        "metadata": {k: (_num(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in item["meta"].items()},
        "images": images, "seconds": round(time.time() - t0, 2),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    from .report import grounded_summary
    result["summary"] = grounded_summary({"p_fake": result["p_fake"], "verdict": result["verdict"], "peak_frame": result["peak_frame"],
                                          "peak_p": result["peak_p"], "frame_scores": frame_scores, "signals": signals},
                                         {"real_below": s.verdict["real_below"], "ai_above": s.verdict["ai_above"]})
    save_json(result, out / "result.json")
    return result
