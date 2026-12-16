"""
Evidence for the files in a report: the SHAP explanation, the frame scores, the occlusion heatmaps and the
"evidence snapshot" picture of each file. This is the slow part of a report, so it lives in its own module:

  1. SHAP is computed for ALL files in one call (not once per file).
  2. Files whose evidence was already made (same file, same model, same settings) are taken from a cache: a
     re-run, "Regenerate report" or the next export costs almost nothing.
  3. The rest are drawn by a small pool of worker threads (video decoding, drawing and PNG writing overlap). The
     heavy neural-network step (heatmaps) runs one file at a time, so the CPU is not over-subscribed, and the
     heatmaps of a file's top frames go through the model together.
  4. Pictures are drawn with matplotlib's Figure object (no global state), so threads cannot disturb each other.

The Word/PDF/PowerPoint/Excel/CSV writers only READ the result (see aivd/report.py and aivd/exporters.py).
Settings (configs/settings.json -> report): evidence_workers, heatmaps, heatmap_frames, heatmap_grid, snapshot_dpi,
evidence_cache, evidence_cache_max.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .config import get_settings
from .detector import occlusion_heatmaps, overlay_heat

SCHEMA = 3            # change when the pictures or the stored evidence change, so old cache entries are not reused
VERDICT_COLOURS = {"Likely real": "2CA02C", "Uncertain": "E0A800", "Likely AI-generated": "D62728"}
_HEAT_LOCK = threading.Lock()          # one neural-network pass at a time (it already uses every core)


@dataclass
class Options:
    workers: int = 2
    heatmaps: bool = True
    heatmap_frames: int = 3
    grid: int = 7
    grid2: int = 5          # the 2nd and 3rd most suspicious frames use a coarser grid (about half the work)
    dpi: int = 110
    cache: bool = True
    cache_max: int = 3000
    heatmap_files: int = 20     # only the most suspicious files get heatmaps; the rest keep SHAP and frame scores

    @staticmethod
    def from_config(cfg: dict | None = None) -> "Options":
        cfg = cfg if cfg is not None else get_settings().report
        w = cfg.get("evidence_workers", "auto")
        if w in ("auto", None, ""):
            w = max(1, min(4, (os.cpu_count() or 2) // 2))
        return Options(workers=max(1, int(w)), heatmaps=bool(cfg.get("heatmaps", True)),
                       heatmap_frames=max(1, int(cfg.get("heatmap_frames", 3))), grid=max(3, int(cfg.get("heatmap_grid", 7))), grid2=max(3, int(cfg.get("heatmap_grid_others", 5))),
                       dpi=max(60, int(cfg.get("snapshot_dpi", 110))), cache=bool(cfg.get("evidence_cache", True)),
                       cache_max=int(cfg.get("evidence_cache_max", 3000)),
                       heatmap_files=max(0, int(cfg.get("heatmap_files", 20))))

    def signature(self) -> str:
        return f"{SCHEMA}|{self.heatmaps}|{self.heatmap_files}|{self.heatmap_frames}|{self.grid}|{self.grid2}|{self.dpi}"


@dataclass
class Evidence:
    n: int
    filename: str
    png: Path | None = None
    info: dict | None = None
    shap: pd.DataFrame | None = None
    error: str | None = None
    cached: bool = False


# --------------------------------------------------------------------------- pictures
def _shap_axis(ax, sh):
    shp = sh.iloc[::-1]
    ax.barh(shp["label"], shp["shap"], color=["#d62728" if x > 0 else "#2ca02c" for x in shp["shap"]])
    ax.axvline(0, color="k", lw=0.8)
    ax.tick_params(axis="y", labelsize=8)
    ax.tick_params(axis="x", labelsize=7)
    ax.set_title("SHAP: red pushes towards AI, green towards real", fontsize=9)


def draw_snapshot(item, row, det, ext, sh, out_png: Path, opts: Options, info: dict):
    """Draw the evidence panel of one file (like the app's Analyse tab). Fills `info` with the frame scores and heatmaps."""
    import cv2
    import textwrap
    from .extract import load_context
    m = item["modality"]
    title = f"{item['filename']}   |   {row['verdict']}   |   p_fake = {row['p_fake']:.2f}"
    colour = "#" + VERDICT_COLOURS.get(row["verdict"], "333333")
    fig = Figure(figsize=(11, 6.4))
    FigureCanvasAgg(fig)
    if m in ("video", "image"):
        ctx = load_context(item["path"], m)
        frames = ctx.frames
        scores = None
        clip_ext = next((e for e in ext if e.kind == "embedding"), None)
        if det.uses_embedding and det.embedding_key in item["embeddings"]:
            scores = det.frame_scores(item["embeddings"][det.embedding_key]["frames"])
        pick = np.unique(np.linspace(0, len(frames) - 1, min(6, len(frames))).astype(int))
        gs = fig.add_gridspec(2, 6, height_ratios=[1, 1.45], hspace=0.35, wspace=0.15)
        for j, k in enumerate(pick):
            ax = fig.add_subplot(gs[0, j])
            ax.imshow(frames[k][..., ::-1])
            ax.axis("off")
            ax.set_title(f"frame {k + 1}" + (f": {scores[k]:.2f}" if scores is not None else ""), fontsize=8)
        if scores is not None:
            info["frame_scores"] = [round(float(x), 4) for x in scores]
            info["peak_frame"] = int(np.argmax(scores)) + 1
            info["peak_p"] = round(float(np.max(scores)), 4)
        if opts.heatmaps and clip_ext is not None and scores is not None:
            order = [int(i) for i in np.argsort(scores)[::-1][:opts.heatmap_frames]]
            with _HEAT_LOCK:                                     # the top frames go through the model together
                maps = occlusion_heatmaps(clip_ext, [frames[order[0]]], det.frame_scores, opts.grid)
                if len(order) > 1:
                    maps += occlusion_heatmaps(clip_ext, [frames[i] for i in order[1:]], det.frame_scores, opts.grid2)
            k = order[0]
            img, heat = maps[0]
            stem = out_png.stem
            hp = out_png.with_name(stem + "_heat.png")
            cv2.imwrite(str(hp), cv2.cvtColor(overlay_heat(img, heat), cv2.COLOR_RGB2BGR))
            info["heat"] = hp.name
            info["tops"] = [{"frame": k + 1, "p": round(float(scores[k]), 4), "image": hp.name}]
            for fi, (im2, ht2) in zip(order[1:], maps[1:]):
                tp = out_png.with_name(f"{stem}_top{len(info['tops']) + 1}.png")
                cv2.imwrite(str(tp), cv2.cvtColor(overlay_heat(im2, ht2), cv2.COLOR_RGB2BGR))
                info["tops"].append({"frame": fi + 1, "p": round(float(scores[fi]), 4), "image": tp.name})
            ax = fig.add_subplot(gs[1, 0:2])
            ax.imshow(overlay_heat(img, heat))
            ax.axis("off")
            ax.set_title(f"Heatmap, frame {k + 1} (red = towards AI)", fontsize=9)
            ax2 = fig.add_subplot(gs[1, 2:6])
        else:
            ax2 = fig.add_subplot(gs[1, :])
        _shap_axis(ax2, sh)
    elif m == "audio":
        ctx = load_context(item["path"], m)
        gs = fig.add_gridspec(2, 2, hspace=0.45, wspace=0.35)
        ax = fig.add_subplot(gs[0, 0])
        ax.plot(np.arange(len(ctx.wave)) / ctx.sr, ctx.wave, lw=0.4)
        ax.set_title("Waveform", fontsize=9)
        ax.set_xlabel("seconds", fontsize=8)
        ax = fig.add_subplot(gs[0, 1])
        f, t, mag = ctx.spectrogram
        ax.pcolormesh(t, f / 1000, 20 * np.log10(mag + 1e-6), shading="auto", cmap="magma")
        ax.set_title("Spectrogram", fontsize=9)
        ax.set_ylabel("kHz", fontsize=8)
        _shap_axis(fig.add_subplot(gs[1, :]), sh)
    else:
        ctx = load_context(item["path"], m)
        gs = fig.add_gridspec(2, 1, height_ratios=[1, 1.3], hspace=0.35)
        ax = fig.add_subplot(gs[0])
        ax.axis("off")
        excerpt = " ".join(ctx.text.split())[:600]
        ax.text(0, 1, "\n".join(textwrap.wrap(excerpt, 105)[:8]), va="top", fontsize=10, family="serif")
        ax.set_title("Text excerpt", fontsize=9, loc="left")
        _shap_axis(fig.add_subplot(gs[1]), sh)
    fig.suptitle(title, fontsize=11, color=colour, fontweight="bold")
    fig.savefig(out_png, dpi=opts.dpi, bbox_inches="tight")
    fig.clear()


# --------------------------------------------------------------------------- cache
def cache_dir() -> Path:
    return get_settings().raw_dir.parent / "evidence_cache"


def _file_stamp(path) -> str:
    try:
        st = os.stat(path)
        return f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return "missing"


def _model_stamp(modality: str) -> str:
    from .detector import Detector
    return _file_stamp(Detector.path_for(modality))


def cache_key(item, row, opts: Options, model_stamp: str) -> str:
    raw = "|".join([opts.signature(), item["filename"], str(item["path"]), _file_stamp(item["path"]), model_stamp,
                    f"{float(row['p_fake']):.5f}", str(row["verdict"])])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _cache_store(key: str, png: Path, info: dict, sh: pd.DataFrame):
    d = cache_dir() / key[:2] / key
    tmp = d.with_name(key + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    names = {"png": png.name}
    shutil.copy2(png, tmp / png.name)
    for n in [info.get("heat")] + [t["image"] for t in info.get("tops", [])]:
        if n and (png.parent / n).exists() and not (tmp / n).exists():
            shutil.copy2(png.parent / n, tmp / n)
    (tmp / "meta.json").write_text(json.dumps({"names": names, "info": info, "shap": sh.to_dict("records")}), encoding="utf-8")
    shutil.rmtree(d, ignore_errors=True)
    os.replace(tmp, d)


def _cache_load(key: str, snaps: Path, new_png: Path):
    """Copy a cached entry into the report folder under this report's file numbering; None when missing or damaged."""
    d = cache_dir() / key[:2] / key
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        old_stem = Path(meta["names"]["png"]).stem
        info = json.loads(json.dumps(meta["info"]))
        shutil.copy2(d / meta["names"]["png"], new_png)

        def rename(n):
            nn = n.replace(old_stem, new_png.stem, 1)
            shutil.copy2(d / n, snaps / nn)
            return nn
        if info.get("heat"):
            info["heat"] = rename(info["heat"])
        for t in info.get("tops", []):
            t["image"] = rename(t["image"])
        try:
            os.utime(d / "meta.json")                       # recently used: pruned last
        except OSError:
            pass
        return info, pd.DataFrame(meta["shap"])
    except (OSError, ValueError, KeyError):
        return None


def prune_cache(max_entries: int):
    root = cache_dir()
    if not root.exists():
        return
    entries = [(p.stat().st_mtime, p) for p in root.glob("*/*") if p.is_dir() and not p.name.endswith(".tmp")]
    for _, p in sorted(entries)[:max(0, len(entries) - max_entries)]:
        shutil.rmtree(p, ignore_errors=True)


# --------------------------------------------------------------------------- the collector
def collect(rows, by_name: dict, engines: dict, snaps: Path, opts: Options | None = None, progress=None, log=print) -> list[Evidence]:
    """rows: list of (n, row_dict) in report order. Returns one Evidence per row (same order).
    Files that cannot be scored (no item / no model) come back with error set."""
    opts = opts or Options.from_config()
    snaps.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    results = {n: Evidence(n, r["filename"]) for n, r in rows}
    stamps = {m: _model_stamp(m) for m in engines}
    todo, hits = [], 0
    for n, r in rows:
        it = by_name.get(r["filename"])
        if it is None or it["modality"] not in engines:
            results[n].error = f"Not scored: {r.get('note', '')}"
            continue
        png = snaps / f"{n:03d}_{Path(r['filename']).stem[:40]}.png"
        eo = opts if n <= opts.heatmap_files else replace(opts, heatmaps=False)
        key = cache_key(it, r, eo, stamps[it["modality"]]) if opts.cache else None
        got = _cache_load(key, snaps, png) if key else None
        if got:
            results[n].png, results[n].info, results[n].shap, results[n].cached = png, got[0], got[1], True
            hits += 1
        else:
            todo.append((n, r, it, png, key, eo))
    done = [hits]

    def tick(label):
        done[0] += 1
        if progress:
            progress(done[0] / max(1, len(rows)), f"report: {label}")
    # 1. SHAP for every file that still needs it, one call per data type
    by_mod = {}
    for t in todo:
        by_mod.setdefault(t[2]["modality"], []).append(t)
    for m, group in by_mod.items():
        det = engines[m][0]
        try:
            shs = det.explain_many([t[2] for t in group], top_k=7)
        except Exception as e:  # noqa: BLE001
            for t in group:
                results[t[0]].error = f"explanation failed: {e}"
            continue
        for t, sh in zip(group, shs):
            results[t[0]].shap = sh

    # 2. pictures, a few files at a time
    def work(t):
        n, r, it, png, key, eo = t
        det, ext = engines[it["modality"]]
        info = {}
        draw_snapshot(it, r, det, ext, results[n].shap, png, eo, info)
        if key:
            try:
                _cache_store(key, png, info, results[n].shap)
            except OSError:
                pass
        return n, png, info

    jobs = [t for t in todo if results[t[0]].shap is not None]
    if jobs:
        with ThreadPoolExecutor(max_workers=min(opts.workers, len(jobs))) as ex:
            futs = {ex.submit(work, t): t for t in jobs}
            for f in as_completed(futs):
                t = futs[f]
                try:
                    n, png, info = f.result()
                    results[n].png, results[n].info = png, info
                except Exception as e:  # noqa: BLE001  - one bad file never stops the report
                    results[t[0]].error = f"snapshot unavailable: {type(e).__name__}: {e}"
                tick(t[1]["filename"])
    if opts.cache:
        prune_cache(opts.cache_max)
    log(f"  evidence: {len(rows)} files in {time.time() - t0:.1f} s ({hits} from the cache, {len(jobs)} drawn with {min(opts.workers, max(1, len(jobs)))} workers)")
    return [results[n] for n, _ in rows]
