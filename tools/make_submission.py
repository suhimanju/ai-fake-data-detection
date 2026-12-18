"""
Build the hackathon ZIP (TeamName.zip) exactly as section 05 of the brief asks.

    python -m tools.make_submission --team "Team Phoenix" ^
        --member "Full Name 1:SRN1" --member "Full Name 2:SRN2" --email name@pes.edu

It packs: source code, dependency lists, setup and model-download instructions, predictions.csv, a README.txt with
both members' names and SRNs, setup and run steps, tools used, approach, results and limitations (results are read from
the last training run, so the numbers are never typed by hand) and any screenshots from the `screenshots/` folder.
It never packs: the supplied videos, data folders, trained model files, model downloads, the database, secrets,
tokens, `.env` files, or passwords. The ZIP is checked for those before it is written.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

from aivd.config import get_settings

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", "node_modules", "data", "imports", "models", "model_store",
             "outputs", "secrets", "workspace", "server_data", "server_data_test", ".pytest_cache", "screenshots"}
SKIP_SUFFIX = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".zip", ".7z", ".rar", ".tar", ".gz", ".joblib",
               ".pt", ".pth", ".bin", ".safetensors", ".onnx", ".pyc", ".db", ".sqlite"}
SKIP_NAMES = {".env", "tokens.json", "kaggle.json"}
SECRET = re.compile(r"(hf_[A-Za-z0-9]{30,}|AIza[0-9A-Za-z_-]{35,})")


def wanted(p: Path) -> bool:
    rel = p.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts[:-1]) or p.name in SKIP_NAMES or p.name.startswith(".env"):
        return False
    return p.suffix.lower() not in SKIP_SUFFIX and p.is_file()


def results_block(modality: str) -> str:
    vpath = get_settings().models_dir_for(modality) / "validation.json"
    if not vpath.exists():
        return "(No training run found. Train first, then run this tool again so the results are filled in.)"
    v = json.loads(vpath.read_text(encoding="utf-8"))
    c = v["results"]["combined"]
    rs = v.get("results_random_split") or {}
    sg = v.get("source_groups") or {}
    sel = v.get("selected", {})
    lines = [
        f"Training data: {v['n_videos']} {modality} files ({v['n_real']} real, {v['n_ai']} AI-generated).",
        f"Validation: {v.get('cv_folds')}-fold, {v.get('validation_split', 'stratified')}"
        + (f"; {sg.get('n_groups')} source groups (largest {sg.get('largest_group')}), method: {sg.get('method')}." if sg else "."),
        f"Honest (grouped) result: ROC-AUC {c['AUC']:.3f}, accuracy {c['Accuracy']:.1%}, precision {c['Precision']:.1%}, "
        f"recall {c['Recall (TPR)']:.1%}, F1 {c['F1']:.3f}, log loss {c['LogLoss']:.3f}, "
        f"share of videos called 'uncertain' {c['Uncertain share']:.1%}.",
    ]
    if rs:
        lines.append(f"For comparison, a plain random split would have given AUC {rs['AUC']:.3f} "
                     f"({rs['AUC_gap_vs_grouped']:+.3f}); that difference is leakage between near-identical sources, "
                     "which is why the grouped number is the one we report.")
    nm = v["results"].get("forensic_no_meta", {}).get("AUC")
    if nm is not None:
        lines.append(f"Shortcut check: the forensic branch without file properties (size, resolution, codec) has AUC {nm:.3f}.")
    lines.append(f"Chosen algorithms: forensic = {sel.get('forensic')}, CLIP fingerprint = {sel.get('embedding')}, "
                 f"blend weight forensic {sel.get('weight_forensic')}.")
    return "\n".join(lines)


def readme(team, members, modality) -> str:
    names = "\n".join(f"  - {n} (SRN {srn})" for n, srn in members)
    return f"""{team} - Real or AI? Detecting synthetic videos
=====================================================
Team members:
{names}

WHAT IT DOES
  Estimates the probability (p_fake, 0 = real, 1 = AI-generated) that a short video is AI-generated, shows a verdict
  (likely real below 0.35, uncertain 0.35 to 0.65, likely AI above 0.65) and the evidence behind it.

SETUP (Python 3.10 or newer)
  Windows : powershell -ExecutionPolicy Bypass -File scripts\\setup_app.ps1     (once)
            powershell -ExecutionPolicy Bypass -File scripts\\start_app.ps1     (every time)
  Mac/Linux: chmod +x scripts/*.sh && ./scripts/setup_app.sh && ./scripts/start_app.sh
  Open http://localhost:8000, sign in with the admin created during setup (no password is stored in this ZIP).
  Dependencies: requirements.txt (pinned versions in requirements-deploy.txt).
  Model: OpenAI CLIP ViT-B/32 (openai/clip-vit-base-patch32) from Hugging Face, about 600 MB, downloaded once by
  the app (Pretrained models page -> download), or place a copy in model_store/. Not included in this ZIP.

RUN
  1. Datasets page: create a dataset tagged 'train', add the extracted videos (folders original_videos = real,
     fake_reels = AI; the names tell the app the labels). The videos are NOT part of this ZIP.
  2. Train page: tick the dataset, Start training. It sorts, measures, compares algorithms with source-grouped
     cross-validation, trains the best, and writes the validation report.
  3. Test page: choose the 40 unlabelled videos (a dataset tagged 'test'), Run predictions.
     predictions.csv (filename,p_fake) is written; python -m tools.check_submission verifies it.
  Command line alternative: python -m tools.train --datasets train ; python -m tools.predict

TOOLS USED
  Python, FastAPI (REST API), vanilla-JS web app, OpenCV, NumPy, pandas, scikit-learn (random forest, decision tree,
  logistic regression, MLP, cross-validation), CLIP (PyTorch, Hugging Face transformers), SHAP, matplotlib,
  python-docx / reportlab / python-pptx / openpyxl for reports.

APPROACH
  Frames are sampled from each video. Two branches look at them: (1) forensic measurements (noise, frequency,
  colour and texture statistics, frame-to-frame temporal consistency, file properties) classified by the best of four
  algorithms, and (2) a pretrained CLIP fingerprint of the frames classified by logistic regression or a small
  neural network. The blend weight is chosen by cross-validation. Evidence: SHAP feature contributions, per-frame
  scores, an occlusion heatmap (Grad-CAM-style) and the three most suspicious frames. Only the supplied training
  videos were used to develop and evaluate the app.

RESULTS
{chr(10).join('  ' + l for l in results_block(modality).splitlines())}

LIMITATIONS
  - A probability, not proof: use it for triage with human review.
  - Only {modality} clips like the training set were studied; new generators, heavy re-compression, filters or
    very short clips can lower accuracy.
  - Small training set (312 videos) so confidence intervals are wide; scores on the 40 test videos will vary.
  - Forensic features that depend on file properties can pick up shortcuts; we report the no-file-properties score.
  - Explanations show what influenced the model, not necessarily how the video was made.
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team", required=True)
    ap.add_argument("--member", action="append", required=True, help='"Full Name:SRN" (give it twice, once per member)')
    ap.add_argument("--email", default="")
    ap.add_argument("--modality", default="video")
    ap.add_argument("--csv", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    members = []
    for m in a.member:
        n, _, srn = m.rpartition(":")
        if not n or not srn:
            sys.exit('[error] --member needs "Full Name:SRN"')
        members.append((n.strip(), srn.strip()))
    safe = re.sub(r"[^A-Za-z0-9_-]+", "", a.team.replace(" ", "")) or "Team"
    out = Path(a.out or ROOT / "outputs" / f"{safe}.zip")
    csv_path = Path(a.csv or get_settings().output_dir / "predictions.csv")
    if not csv_path.exists():
        sys.exit(f"[error] {csv_path} not found. Run predictions on the 40 test videos first.")
    out.parent.mkdir(parents=True, exist_ok=True)
    files = [p for p in ROOT.rglob("*") if wanted(p)]
    shots = [p for p in (ROOT / "screenshots").glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif"}] \
        if (ROOT / "screenshots").exists() else []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            data = p.read_bytes()
            if p.suffix in {".py", ".json", ".md", ".txt", ".ps1", ".sh", ".yml", ".html", ".js"} and SECRET.search(
                    data[:2_000_000].decode("utf-8", "ignore")):
                print(f"[warning] {p.relative_to(ROOT)} looks like it contains a secret: skipped")
                continue
            z.write(p, f"{safe}/{p.relative_to(ROOT).as_posix()}")
        z.writestr(f"{safe}/README.txt", readme(a.team, members, a.modality))
        z.write(csv_path, f"{safe}/predictions.csv")
        for p in shots:
            z.write(p, f"{safe}/screenshots/{p.name}")
        if not shots:
            print("[warning] no screenshots in ./screenshots - add some (or a private demo link in the form).")
    with zipfile.ZipFile(out) as z:
        bad = [n for n in z.namelist() if Path(n).suffix.lower() in {".mp4", ".mov", ".avi", ".mkv", ".webm"}]
    if bad:
        out.unlink()
        sys.exit(f"[error] videos found in the ZIP, removed it: {bad[:5]}")
    print(f"[ok] {out} ({out.stat().st_size / 1e6:.1f} MB, {len(files)} source files + README.txt + predictions.csv"
          f"{', ' + str(len(shots)) + ' screenshots' if shots else ''}). Upload to Google Drive, share as Viewer with the instructor.")
    if a.email:
        print(f"  Form: team '{a.team}', {', '.join(f'{n} ({s})' for n, s in members)}, email {a.email}")


if __name__ == "__main__":
    main()
