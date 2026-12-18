"""
Word report of a prediction run, written automatically by predict.py after predictions.csv.

It documents the training dataset, the method (mapped to the lecture topics in
configs/lecture_map.json), the validation results with their charts, every prediction,
and a detailed finding for each file with an evidence snapshot (the same panels the app shows).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .config import save_json, CONFIG_DIR, get_settings, load_json
from . import evidence as evidence_mod

NICE = {"random_forest": "Random Forest", "decision_tree": "Decision Tree", "logistic_regression": "Logistic Regression",
        "mlp": "MLP (neural network)", "gradient_boosting": "Gradient Boosting", None: "none"}


def fmt(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (int, np.integer)) or (isinstance(v, float) and float(v).is_integer() and abs(v) >= 10):
        return f"{int(v):,}"
    if isinstance(v, float):
        if np.isnan(v):
            return ""
        return f"{v:.1f}" if abs(v) >= 100 else f"{v:.3f}" if abs(v) < 1 else f"{v:.2f}"
    return str(v)


VERDICT_COLOURS = {"Likely real": "2E7D32", "Uncertain": "B26A00", "Likely AI-generated": "C62828"}
METRIC_COLS = ["AUC", "Accuracy", "Precision", "Recall (TPR)", "Specificity (TNR)", "F1", "LogLoss"]
BRANCH_NAMES = {"combined": "Combined (final)", "embedding": "CLIP fingerprint branch",
                "forensic": "Forensic branch", "forensic_no_meta": "Forensic without file properties"}


# ----------------------------------------------------------------------------- document helpers
class Doc:
    """Writes the Word report and, at the same time, records every block (heading, paragraph, table, figure, code)
    in self.blocks. The PDF, PowerPoint, Excel and CSV exports are rendered from these blocks (aivd/render.py),
    so every format contains exactly the same content as the Word report."""

    def __init__(self, fig_dir=None):
        self.d = Document()
        self.blocks = []
        self.fig_dir = Path(fig_dir) if fig_dir else None
        self.fig_no = 0
        self.tab_no = 0
        sec = self.d.sections[0]
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)          # A4
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(sec, side, Cm(2.0))
        st = self.d.styles
        st["Normal"].font.name = "Calibri"
        st["Normal"].font.size = Pt(11)
        st["Normal"].paragraph_format.space_after = Pt(6)
        for name, size, before in [("Title", 26, 0), ("Heading 1", 16, 18), ("Heading 2", 13, 12), ("Heading 3", 11.5, 10)]:
            s = st[name]
            s.font.name = "Calibri"
            s.font.size = Pt(size)
            s.font.bold = True
            s.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
            s.paragraph_format.space_before = Pt(before)
            s.paragraph_format.space_after = Pt(6)
            s.paragraph_format.keep_with_next = True
        self._page_number_footer()

    def _page_number_footer(self):
        p = self.d.sections[0].footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run()
        for tag, text in [("begin", None), (None, "PAGE"), ("end", None)]:
            if tag:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), tag)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            run._r.append(el)
        run.font.size = Pt(9)

    def title(self, text):
        self.d.add_paragraph(text, style="Title")
        self.blocks.append({"t": "title", "text": str(text)})

    def h(self, text, level=1):
        self.d.add_heading(text, level=level)
        self.blocks.append({"t": "h", "level": level, "text": str(text)})

    def p(self, text="", bold_lead=None, italic=False, size=None, colour=None):
        self.blocks.append({"t": "p", "text": str(text), "lead": bold_lead or "", "italic": bool(italic),
                            "small": bool(size and size < 10.5), "colour": colour or ""})
        par = self.d.add_paragraph()
        if bold_lead:
            r = par.add_run(bold_lead)
            r.bold = True
        r = par.add_run(text)
        r.italic = italic
        if size:
            r.font.size = Pt(size)
        if colour:
            r.font.color.rgb = RGBColor.from_string(colour)
        return par

    def bullet(self, text, bold_lead=None):
        self.blocks.append({"t": "li", "text": str(text), "lead": bold_lead or ""})
        par = self.d.add_paragraph(style="List Bullet")
        if bold_lead:
            par.add_run(bold_lead).bold = True
        par.add_run(text)

    def page_break(self):
        self.blocks.append({"t": "pb"})
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def table(self, header, rows, widths_cm, caption=None, font=9):
        self.blocks.append({"t": "table", "caption": f"Table {self.tab_no + 1}. {caption}" if caption else "",
                            "header": [str(h) for h in header], "rows": [[fmt(v) for v in r] for r in rows],
                            "widths": list(widths_cm)})
        if caption:
            self.tab_no += 1
            c = self.d.add_paragraph()
            c.add_run(f"Table {self.tab_no}. ").bold = True
            c.add_run(caption).italic = True
            c.paragraph_format.keep_with_next = True
        t = self.d.add_table(rows=1, cols=len(header))
        t.style = "Light Grid Accent 1"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        for i, htxt in enumerate(header):
            cell = t.rows[0].cells[i]
            cell.text = ""
            r = cell.paragraphs[0].add_run(str(htxt))
            r.bold = True
            r.font.size = Pt(font)
        # Rows are written as raw XML in one go. python-docx's add_row()/cells/width calls cost about 1.5 ms per
        # row, which made the "all predictions" table the slowest part of a report on a large dataset.
        from lxml import etree
        from xml.sax.saxutils import escape
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        half = int(round(font * 2))
        tw = [int(round(w * 567)) for w in widths_cm]
        parts = []
        for row in rows:
            tcs = []
            for i, v in enumerate(row):
                txt = fmt(v)
                rpr = f'<w:sz w:val="{half}"/>'
                if txt in VERDICT_COLOURS:
                    rpr = f'<w:b/><w:color w:val="{VERDICT_COLOURS[txt]}"/>' + rpr
                body = "".join(c for c in txt if c in "\t\n\r" or ord(c) >= 32)
                tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{tw[i]}" w:type="dxa"/></w:tcPr><w:p><w:r><w:rPr>{rpr}</w:rPr>'
                           f'<w:t xml:space="preserve">{escape(body)}</w:t></w:r></w:p></w:tc>')
            parts.append(f'<w:tr {ns}>' + "".join(tcs) + '</w:tr>')
        tbl = t._tbl
        for chunk in range(0, len(parts), 2000):
            frag = etree.fromstring(f'<root {ns}>' + "".join(parts[chunk:chunk + 2000]) + '</root>')
            for tr in list(frag):
                tbl.append(tr)
        for i, w in enumerate(widths_cm):
            t.columns[i].width = Cm(w)
        for i, w in enumerate(widths_cm):
            t.rows[0].cells[i].width = Cm(w)
        self.d.add_paragraph()
        return t

    def figure(self, path, caption, width_cm=16.5):
        if not Path(path).exists():
            return
        self.fig_no += 1
        saved = str(path)
        if self.fig_dir:                       # keep a copy next to the report so the exports are self-contained
            import shutil
            self.fig_dir.mkdir(parents=True, exist_ok=True)
            dst = self.fig_dir / f"{self.fig_no:03d}_{Path(path).name}"
            if Path(path).resolve() != dst.resolve():
                shutil.copy2(path, dst)
            saved = dst.name
        self.blocks.append({"t": "fig", "path": saved, "caption": f"Figure {self.fig_no}. {caption}",
                            "width_cm": width_cm})
        self.d.add_picture(str(path), width=Cm(width_cm))
        self.d.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        self.d.paragraphs[-1].paragraph_format.keep_with_next = True
        c = self.d.add_paragraph()
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        c.add_run(f"Figure {self.fig_no}. ").bold = True
        r = c.add_run(caption)
        r.italic = True
        r.font.size = Pt(9.5)

    def code(self, text, font=7.5):
        """Monospaced, shaded code box (a one-cell table so it keeps together visually)."""
        self.blocks.append({"t": "code", "text": str(text).rstrip("\n")})
        t = self.d.add_table(rows=1, cols=1)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = t.rows[0].cells[0]
        cell.width = Cm(16.8)
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "F3F4F6")
        cell._tc.get_or_add_tcPr().append(shd)
        par = cell.paragraphs[0]
        par.paragraph_format.space_after = Pt(0)
        lines = text.rstrip("\n").split("\n")
        for i, ln in enumerate(lines):
            r = par.add_run(ln.replace("\t", "    ") or " ")
            r.font.name = "Consolas"
            r._element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
            r.font.size = Pt(font)
            if i < len(lines) - 1:
                r.add_break()
        self.d.add_paragraph()

    def save(self, path):
        self.d.save(str(path))
        save_json({"created": time.strftime("%Y-%m-%d %H:%M:%S"), "docx": Path(path).name, "blocks": self.blocks},
                  Path(path).parent / "report_blocks.json")


# ----------------------------------------------------------------------------- evidence snapshots
def grounded_summary(ev: dict, thr: dict, top: int = 3) -> list[str]:
    """Plain sentences that quote only measured numbers: probability, verdict, peak frame, strongest drivers."""
    out = [f"Overall AI probability is {ev['p_fake']:.3f}, verdict: {ev['verdict']} "
           f"(below {thr['real_below']} likely real, above {thr['ai_above']} likely AI)."]
    if ev.get("peak_frame"):
        out.append(f"The most suspicious sampled frame is frame {ev['peak_frame']} of {len(ev.get('frame_scores') or [])} "
                   f"(frame score {ev['peak_p']:.3f}).")
    for sg in (ev.get("signals") or [])[:top]:
        out.append(f"{sg['label']} (value {sg['value']:.4g}) pushed the result towards "
                   f"{'AI-generated' if sg['direction'] == 'ai' else 'real'} by {sg['shap']:+.4f}.")
    return out


def source_of(module, obj, max_lines=45):
    """Live source code of a function or method from this project, with its file and line numbers."""
    import importlib
    import inspect
    import textwrap
    from .config import PROJECT_DIR
    target = importlib.import_module(module)
    for part in obj.split("."):
        target = getattr(target, part)
    lines, start = inspect.getsourcelines(target)
    src = textwrap.dedent("".join(lines))
    rel = Path(inspect.getsourcefile(target)).resolve().relative_to(PROJECT_DIR).as_posix()
    body = src.rstrip("\n").split("\n")
    end = start + len(body) - 1
    if len(body) > max_lines:
        body = body[:max_lines] + [f"    # ... continues in {rel} (lines {start}-{end})"]
    return "\n".join(body), rel, start, end


KEY_PARAMS = ["n_estimators", "max_depth", "min_samples_leaf", "max_features", "class_weight", "oob_score",
              "C", "penalty", "max_iter", "hidden_layer_sizes", "activation", "alpha", "learning_rate"]


def model_settings(pipe):
    """'Imputer > Scaler > RandomForestClassifier(n_estimators=400, ...)' from a fitted pipeline."""
    steps = [type(st).__name__ for _, st in pipe.steps]
    est = pipe.steps[-1][1]
    params = est.get_params()
    shown = [f"{k}={params[k]}" for k in KEY_PARAMS if k in params and params[k] is not None
             and str(params[k]) != "deprecated"]
    return " > ".join(steps[:-1]), f"{steps[-1]}({', '.join(shown)})"


def lib_version(pkg):
    from importlib import metadata
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return "not installed"


def predictions_chart(df, out_png):
    fig, ax = plt.subplots(figsize=(8, 3.4))
    order = ["Likely real", "Uncertain", "Likely AI-generated"]
    for v in order:
        sub = df[df["verdict"] == v]["p_fake"].astype(float)
        ax.hist(sub, bins=20, range=(0, 1), alpha=0.8, label=f"{v} ({len(sub)})", color="#" + VERDICT_COLOURS[v])
    v = get_settings().verdict
    ax.axvline(v["real_below"], color="k", ls="--", lw=0.8)
    ax.axvline(v["ai_above"], color="k", ls="--", lw=0.8)
    ax.set_xlabel("p_fake"); ax.set_ylabel("Files"); ax.legend(fontsize=8)
    ax.set_title("Distribution of predicted probabilities on the input dataset")
    fig.tight_layout(); fig.savefig(out_png, dpi=130); plt.close(fig)


# ----------------------------------------------------------------------------- report
REQUIRED_SECTIONS = ["1. Executive summary", "2. Training dataset", "3. Method and mapping", "4. How the prediction was made",
                     "4.1 The hackathon task", "4.2 Libraries used", "4.3 Algorithms and settings", "4.4 The prediction, step by step",
                     "4.5 Program code excerpts", "5. Validation results", "6. Predictions on the input dataset",
                     "7. Detailed findings", "8. Limitations and responsible use", "Appendix A", "Appendix B"]


def check_report(blocks: list) -> list:
    """Names of the required sections that are missing from the finished report (empty list = complete)."""
    heads = [b["text"] for b in blocks if b.get("t") == "h"]
    return [r for r in REQUIRED_SECTIONS if not any(h.startswith(r) for h in heads)]


def build_report(df: pd.DataFrame, items: list, engines: dict, input_dir, out_dir, progress=None, extra=None) -> Path:
    """extra: {"source_label", "overlap", "labelled_eval", "datasets"} from predict.py (all optional)."""
    s = get_settings()
    cfg = s.report
    lm = load_json(CONFIG_DIR / "lecture_map.json")
    out_dir = Path(out_dir)
    snaps = out_dir / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    by_name = {it["filename"]: it for it in items}
    types = sorted(df["type"].dropna().unique())
    print("Writing the Word report (evidence is made in parallel and re-used from a cache)...")

    extra = extra or {}
    D = Doc(fig_dir=out_dir / "figures")
    # ---- cover
    D.title(cfg.get("title", "AI Fake Data Detection App"))
    D.p("Findings and predictions report", size=14, colour="1F3A5F")
    D.p(f"{cfg.get('team', 'Team Phoenix')}  |  generated {time.strftime('%d %B %Y, %H:%M')}")
    D.p(f"Input: {extra.get('source_label') or input_dir}  |  {len(df)} files  |  types: {', '.join(types)}",
        italic=True, size=9.5)

    # ---- 1 executive summary
    D.h("1. Executive summary")
    vc = df["verdict"].value_counts()
    D.p(f"The app scored {len(df)} files. {vc.get('Likely AI-generated', 0)} were judged likely AI-generated, "
        f"{vc.get('Likely real', 0)} likely real, and {vc.get('Uncertain', 0)} uncertain (probability between "
        f"{s.verdict['real_below']} and {s.verdict['ai_above']}), which should be reviewed by a person. "
        "Every probability comes from a model trained only on the supplied training data.")
    ov = extra.get("overlap") or {}
    if ov.get("n"):
        D.p(f"{ov['n']} of the {len(df)} files were also used to train the model. Their probabilities look "
            "better than they really are and say nothing about accuracy; test on files the model has not seen.",
            bold_lead="Warning: ", colour="B26A00")
    le = extra.get("labelled_eval")
    if le:
        D.p(f"The input files carry known labels, so the predictions could be checked: accuracy "
            f"{le['Accuracy']:.1%}, AUC {le['AUC']:.3f}, F1 {le['F1']:.3f} on {le['n']} files "
            f"({'files the model had not seen' if le['used'] == 'unseen' else 'all files, including some seen in training'}). "
            "Details are in section 6.1.", bold_lead="Check against known labels: ")
    perf = []
    for m in types:
        vp = s.models_dir_for(m) / "validation.json"
        if vp.exists():
            v = json.loads(vp.read_text(encoding="utf-8"))
            c = v["results"]["combined"]
            perf.append([m, v["n_videos"], NICE.get(v["selected"]["forensic"], v["selected"]["forensic"]),
                         NICE.get(v["selected"]["embedding"], v["selected"]["embedding"]),
                         c["AUC"], c["Accuracy"], c["F1"], c["LogLoss"]])
    if perf:
        D.table(["Type", "Training files", "Forensic model", "Embedding model", "CV AUC", "CV accuracy", "CV F1",
                 "CV log loss"], perf, [1.5, 1.8, 3.2, 3.2, 1.6, 1.8, 1.4, 1.5],
                "Model performance, estimated by stratified k-fold cross-validation on the training data.")

    # ---- 2 training dataset
    D.h("2. Training dataset")
    for m in types:
        ds_p = s.models_dir_for(m) / "dataset_summary.csv"
        if not ds_p.exists():
            continue
        ds = pd.read_csv(ds_p)
        D.h(f"2.{types.index(m) + 1} {m.capitalize()} data", 2)
        vtxt = {}
        try:
            vtxt = json.loads((s.models_dir_for(m) / "validation.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        from_ds = ", ".join(vtxt.get("datasets") or [vtxt.get("data", "train")])
        sel = vtxt.get("data_selection") or {}
        part = (f" A partial set was used: {sel['max_per_class']} files per class out of "
                f"{sel['available']['real']} real and {sel['available']['fake']} AI-generated available."
                if sel.get("partial") else "")
        D.p(f"{len(ds)} labelled {m} files: {int((ds.label == 'Real').sum())} real and "
            f"{int((ds.label == 'AI').sum())} AI-generated, from the dataset(s) {from_ds}.{part} The dataset organiser "
            "recorded every file and any duplicates in data/manifests/<dataset>_manifest.json.")
        num = [c for c in ["duration_s", "fps", "width", "height", "size_mb", "bitrate_kbps", "sample_rate", "chars"]
               if c in ds.columns]
        if num:
            g = ds.groupby("label")[num].mean().round(1)
            D.table(["Class"] + num, [[idx] + [float(x) for x in r] for idx, r in g.iterrows()],
                    [2.2] + [14.3 / len(num)] * len(num), f"Average file properties by class ({m}).")
        D.figure(s.models_dir_for(m) / "embedding_map.png",
                 "Unsupervised view of the CLIP fingerprints: PCA to two dimensions and K-Means clustering "
                 f"(Unit 2 Lec 3). Purity shows how well the classes separate without labels.", 11)

    # ---- 3 method and lecture mapping
    D.h("3. Method and mapping to the lecture topics")
    D.p("The detector is a supervised binary classifier built with transfer learning. For videos it samples "
        f"{s.sampling['frames_per_video']} frames, measures explainable forensic signals with plug-ins, extracts a "
        "frozen CLIP ViT-B/32 fingerprint, compares several course algorithms with stratified cross-validation, "
        "and blends the two best branches with a weight chosen by cross-validated log loss.")
    rows = [[k, v] for k, v in lm["methods"].items()]
    for m, (det, _) in engines.items():
        rows.append([f"Forensic algorithm ({m}): {NICE.get(det.forensic_name)}", lm["algorithms"].get(det.forensic_name, "")])
        if det.uses_embedding:
            rows.append([f"CLIP algorithm ({m}): {NICE.get(det.embedding_name)}", lm["algorithms"].get(det.embedding_name, "")])
    D.table(["What the app does", "Lecture topic"], rows, [7.0, 9.5], "Methods used and the lecture each comes from.")
    used = {det.catalog.get(f, ("", ""))[1] for det, _ in engines.values() for f in det.feature_names}
    D.table(["Evidence group", "Lecture topic", "Why it indicates synthetic content"],
            [[g, v["lecture"], v["why"]] for g, v in lm["feature_groups"].items() if g in used],
            [3.4, 5.6, 7.5], "Evidence groups and their lecture links.", font=8.5)

    # ---- 4 how the prediction was made
    rc = load_json(CONFIG_DIR / "report_content.json")
    D.page_break()
    D.h("4. How the prediction was made: task, libraries, algorithms and code")
    D.p("This section documents exactly what produced the predictions in this report: the hackathon task "
        "and how each requirement is met, the software libraries and versions installed on this computer, the "
        "algorithms and settings of the trained model, and excerpts of the program code, each linked to the "
        "lecture it comes from. The code excerpts are read directly from the project files when the report is "
        "written, so they always match the code that ran.")

    D.h("4.1 The hackathon task and how each requirement is met", 2)
    D.p(rc["brief"]["summary"], bold_lead=rc["brief"]["title"] + ". ")
    D.table(["Requirement in the brief", "How the app meets it", "Lecture link"],
            [[r["requirement"], r["how"], r["lecture"]] for r in rc["brief"]["requirements"]],
            [5.0, 7.0, 4.5], "Hackathon requirements and where the app meets them.", font=8.5)

    D.h("4.2 Libraries used", 2)
    D.p(f"Python {sys.version.split()[0]} with these open-source libraries (versions as installed on this "
        "computer when the report was written):")
    D.table(["Library", "Version", "Used for", "Where in the code", "Lecture link"],
            [[l["package"], lib_version(l["package"]), l["used_for"], l["where"], l["lecture"]]
             for l in rc["libraries"]],
            [2.6, 1.8, 5.2, 3.4, 3.5], "Software libraries behind the prediction.", font=8)

    D.h("4.3 Algorithms and settings used for this prediction", 2)
    for m, (det, ext) in engines.items():
        v = {}
        vp = s.models_dir_for(m) / "validation.json"
        if vp.exists():
            v = json.loads(vp.read_text(encoding="utf-8"))
        prep, est = model_settings(det.forensic_model)
        rows = []
        if m == "video":
            rows.append(["Frame sampling", f"{s.sampling['frames_per_video']} frames per video, evenly spaced, "
                         "plus the next frame of each", "Unit 1 Lec 2: data preparation"])
        rows.append(["Feature plug-ins", ", ".join(e.name for e in ext),
                     "Unit 3 Labs 4 and 7; see the evidence table in section 3"])
        rows.append(["Forensic model", f"{NICE.get(det.forensic_name)}: {prep} > {est}",
                     lm["algorithms"].get(det.forensic_name, "")])
        if det.uses_embedding:
            eprep, eest = model_settings(det.embedding_model)
            rows.append(["Visual fingerprint", f"{s.clip['model_name']} (frozen, 512 numbers per frame, averaged)",
                         lm["methods"]["Transfer learning"]])
            rows.append(["CLIP classifier", f"{NICE.get(det.embedding_name)}: {eprep} > {eest}",
                         lm["algorithms"].get(det.embedding_name, "")])
            rows.append(["Blending", f"p_fake = {det.weight_forensic:.1f} x forensic + "
                         f"{1 - det.weight_forensic:.1f} x CLIP (weight chosen by cross-validation)",
                         lm["methods"]["Log loss"]])
        if v:
            cands = ", ".join(NICE.get(c["model"], c["model"]) for c in v.get("algorithm_comparison", [])
                              if c["branch"] == "forensic")
            sg = v.get("source_groups") or {}
            kind = "source-grouped" if str(v.get("validation_split", "")).startswith("grouped") else "stratified"
            cv_txt = (f"{v['cv_folds']}-fold {kind} cross-validation"
                      + (f" ({sg.get('n_groups')} source groups; no source on both sides of a split)" if kind == "source-grouped" else "")
                      ) if v.get("cv_folds", 0) >= 2 else "no cross-validation (too few files)"
            rows.append(["Model selection", f"{cv_txt}, lowest "
                         f"{v['selection_metric'].replace('_', ' ')} wins; candidates: {cands}",
                         lm["methods"]["Cross-validation"]])
        rows.append(["Verdict thresholds", f"likely real below {s.verdict['real_below']}, likely AI above "
                     f"{s.verdict['ai_above']}; probabilities kept within {s.verdict['prob_floor']} to "
                     f"{s.verdict['prob_ceil']}", lm["methods"]["Threshold choice"]])
        rows.append(["Explanations", "SHAP (TreeExplainer or permutation), per-frame CLIP scores, occlusion heatmap",
                     lm["methods"]["SHAP explanations"]])
        D.table(["Component", f"What was used ({m} model)", "Lecture link"], rows, [3.2, 8.8, 4.5],
                f"Algorithms and settings of the trained {m} model.", font=8.5)

    D.h("4.4 The prediction, step by step", 2)
    for i, (step, where) in enumerate([
            ("Find and sort the input files; keep original filenames", "organize.py: organize"),
            ("Read 16 frames from each video, plus the frame after each", "media_io.py: read_video"),
            ("Measure the forensic signals with every enabled plug-in", "extract.py: extract_item; features/*.py"),
            ("Turn each frame into a CLIP fingerprint and average them", "features/clip_embedding.py"),
            ("Score both branches with the trained models and blend them", "detector.py: Detector.predict"),
            ("Assign the verdict from the thresholds", "detector.py: verdict"),
            ("Write and check predictions.csv", "predict.py: run"),
            ("Explain each result and write this report", "detector.py: explain, occlusion_heatmap; report.py")], 1):
        D.bullet(f" {step}  ({where})", bold_lead=f"Step {i}.")

    D.h("4.5 Program code excerpts", 2)
    D.p("The excerpts below are the actual functions that ran, copied from the project files. Long functions "
        "are shortened; the file and line numbers show where to find the full code.")
    for n, sn in enumerate(rc["code_snippets"], 1):
        try:
            code, rel, a, b = source_of(sn["module"], sn["object"], rc.get("max_snippet_lines", 45))
        except Exception as e:  # noqa: BLE001
            code, rel, a, b = f"# could not read {sn['module']}.{sn['object']}: {e}", sn["module"], 0, 0
        D.h(f"4.5.{n} {sn['title']}", 3)
        D.p(f"{rel}, {sn['object']} (lines {a}-{b})  |  Lecture: {sn['lecture']}", italic=True, size=9)
        D.p(sn["explanation"])
        D.code(code)

    # ---- 5 validation
    D.page_break()
    D.h("5. Validation results")
    D.p("All figures in this section are out-of-fold: every training file was scored by a model that had not seen "
        "it. Metrics follow the Unit 1 Lec 5 evaluation lecture.")
    for m in types:
        vp = s.models_dir_for(m) / "validation.json"
        if not vp.exists():
            continue
        v = json.loads(vp.read_text(encoding="utf-8"))
        md = s.models_dir_for(m)
        D.h(f"5.{types.index(m) + 1} {m.capitalize()} model", 2)
        if v.get("note"):
            D.p(f"Note: {v['note']} Trained on the '{v.get('data', '?')}' data ({v['n_videos']} files).")
        D.table(["Model"] + METRIC_COLS,
                [[BRANCH_NAMES.get(k, k)] + [r[c] for c in METRIC_COLS] for k, r in v["results"].items()],
                [4.3] + [1.75] * len(METRIC_COLS), f"Cross-validated metrics ({m}).", font=8.5)
        if "forensic_no_meta" in v["results"]:
            a, b = v["results"]["forensic"]["AUC"], v["results"]["forensic_no_meta"]["AUC"]
            D.p(f"Shortcut check: the forensic branch scores AUC {a:.3f} with file properties and {b:.3f} without them. "
                + ("The small drop means the model relies on evidence in the content itself rather than easy-to-fake file properties."
                   if a - b < 0.05 else "The drop shows that file properties carry part of the signal; they are easy to "
                   "change, so this is reported as a limitation."))
        D.figure(md / "roc.png", "ROC curves for each branch (Unit 1 Lec 5, Unit 2 Lec 1).", 10)
        D.figure(md / "confusion.png", "Confusion matrix of the combined model at threshold 0.5 (Unit 1 Lec 5).", 8)
        D.figure(md / "score_histogram.png", "Separation of cross-validated scores; grey = uncertain band.", 12)
        D.figure(md / "model_comparison.png", "Algorithm comparison by cross-validated AUC; orange = selected "
                 "(Unit 1 Lec 3-4, Unit 2 Lec 1-2).", 12)
        D.figure(md / "feature_importance.png", "Most influential forensic signals by mean |SHAP| "
                 "(explainability outcome of Unit 2).", 12)
        D.table(["Threshold", "Accuracy", "Precision", "Recall", "Specificity", "F1", "FP", "FN"],
                [[r["threshold"], r["Accuracy"], r["Precision"], r["Recall (TPR)"], r["Specificity (TNR)"], r["F1"],
                  r["FP"], r["FN"]] for r in v["threshold_table"]],
                [2.0, 2.0, 2.0, 2.0, 2.2, 1.8, 1.5, 1.5], "Effect of the decision threshold (Unit 2 Lec 1).")
        rob = md / "robustness.json"
        if rob.exists():
            r = json.loads(rob.read_text(encoding="utf-8"))
            D.table(["Transformation", "Accuracy after", "Shift on real", "Shift on AI", "AI missed", "Real flagged"],
                    [[t["name"], t["accuracy"], t["mean_shift_real"], t["mean_shift_ai"], t["ai_missed_after"],
                      t["real_flagged_after"]] for t in r["transforms"]],
                    [3.6, 2.6, 2.6, 2.6, 2.4, 2.6],
                    f"Robustness check on {r['n_videos']} files (baseline accuracy {r['baseline_accuracy']:.2f}); "
                    "Unit 3 Labs 4 and 7.")

    # ---- 5 predictions
    D.page_break()
    D.h("6. Predictions on the input dataset")
    pc = out_dir / f"predictions_chart_{stamp}.png"
    predictions_chart(df, pc)
    D.figure(pc, "Predicted probabilities for the input files, coloured by verdict. Dashed lines mark the "
             "verdict thresholds.", 14)
    rows = []
    for _, r in df.sort_values("p_fake", ascending=False).iterrows():
        rows.append([r["filename"], r["type"], float(r["p_fake"]), r["verdict"],
                     "" if pd.isna(r.get("p_forensic")) else float(r["p_forensic"]),
                     "" if pd.isna(r.get("p_embedding")) else float(r["p_embedding"])])
    D.table(["File", "Type", "p_fake", "Verdict", "Forensic", "CLIP"], rows, [5.6, 1.4, 1.6, 3.6, 1.8, 1.8],
            "All predictions, highest probability first (the same values as predictions.csv).", font=8.5)
    if le:
        D.h("6.1 Check against known labels", 2)
        D.p(f"The input files came with labels (real / AI-generated), so the predictions can be scored. "
            f"{le['n']} files were used"
            + (f" ({le['n_excluded']} files that were also in the training data were left out, because the model had "
               "already seen them)." if le["used"] == "unseen" and le.get("n_excluded") else ".")
            + " This is a genuine test only when these files were not used for training.")
        D.table(["Metric", "Value"], [["Files", le["n"]], ["Accuracy", le["Accuracy"]], ["AUC", le["AUC"]],
                                       ["Precision", le["Precision"]], ["Recall", le["Recall (TPR)"]],
                                       ["F1", le["F1"]], ["True positives (AI found)", le["TP"]],
                                       ["False negatives (AI missed)", le["FN"]], ["False positives (real flagged)", le["FP"]],
                                       ["True negatives (real passed)", le["TN"]]],
                [6.0, 3.0], "Accuracy of the predictions against the known labels, at threshold 0.5.")

    # ---- 6 detailed findings
    D.page_break()
    D.h("7. Detailed findings")
    D.p("Each finding shows the evidence snapshot (sampled frames with their CLIP scores, the occlusion heatmap of "
        "the most suspicious frame, and the SHAP explanation), followed by the strongest evidence in plain English "
        "with the lecture topic it relates to.")
    limit = cfg.get("detail_items", "all")
    detail = df.sort_values("p_fake", ascending=False)
    cap = int(cfg.get("detail_items_max", 100))
    if limit != "all":
        detail = detail.head(int(limit))
    elif len(detail) > cap:
        D.p(f"The input has {len(detail)} files. To keep the report readable and quick, detailed findings are shown "
            f"for the {cap} files with the highest probability; the table in section 6 lists every file.", italic=True)
        detail = detail.head(cap)
    groups = lm["feature_groups"]
    evidence_out = []          # also saved as evidence.json for the PDF, PowerPoint and Excel exports
    # all the slow work (SHAP, heatmaps, pictures) is done first, in parallel and from a cache (aivd/evidence.py);
    # writing the document below then only reads the results
    rows = [(n, r.to_dict()) for n, (_, r) in enumerate(detail.iterrows(), 1)]
    ev_results = {e.n: e for e in evidence_mod.collect(rows, by_name, engines, snaps, evidence_mod.Options.from_config(cfg), progress)}
    for n, (_, r) in enumerate(detail.iterrows(), 1):
        it = by_name.get(r["filename"])
        ev = {"filename": r["filename"], "type": r.get("type"), "p_fake": float(r["p_fake"]),
              "verdict": r["verdict"], "snapshot": None, "lines": [], "signals": [], "summary": []}
        evidence_out.append(ev)
        D.h(f"7.{n} {r['filename']}", 2)
        vp_ = D.p(f"{r['verdict']} (p_fake {float(r['p_fake']):.2f}).", bold_lead="Verdict: ",
                  colour=VERDICT_COLOURS.get(r["verdict"]))
        vp_.paragraph_format.keep_with_next = True
        if it is None or it["modality"] not in engines:
            D.p(f"Not scored: {r.get('note', '')}", italic=True)
            continue
        det, ext = engines[it["modality"]]
        er = ev_results[n]
        sh = er.shap if er.shap is not None else det.explain(it, top_k=7)
        if er.png is not None and er.info is not None:
            png, info = er.png, er.info
            D.figure(png, f"Evidence snapshot for {r['filename']}.", 16.5)
            ev["snapshot"] = png.relative_to(out_dir).as_posix()
            for k in ("frame_scores", "peak_frame", "peak_p"):
                if k in info:
                    ev[k] = info[k]
            if info.get("heat"):
                ev["heat"] = (png.parent / info["heat"]).relative_to(out_dir).as_posix()
            if info.get("tops"):
                ev["tops"] = [{"frame": t["frame"], "p": t["p"], "image": (png.parent / t["image"]).relative_to(out_dir).as_posix()}
                              for t in info["tops"]]
        elif er.error:
            D.p(f"({er.error})", italic=True, size=9)
        if not pd.isna(r.get("p_embedding")):
            agree = (r["p_forensic"] > 0.5) == (r["p_embedding"] > 0.5)
            D.p(f"Forensic branch {r['p_forensic']:.2f}, CLIP branch {r['p_embedding']:.2f}: the two kinds of evidence "
                + ("agree." if agree else "disagree, so treat this verdict with extra care."))
        for _, e in sh.head(4).iterrows():
            lec = groups.get(e["group"], {}).get("lecture", "")
            side = "towards AI-generated" if e["shap"] > 0 else "towards real"
            D.bullet(f" = {e['value']:.3g}, pushes {side} (impact {e['shap']:+.3f}). {e['meaning']}. "
                     f"Lecture: {lec}.", bold_lead=e["label"])
            ev["lines"].append(f"{e['label']} = {e['value']:.3g}, pushes {side} (impact {e['shap']:+.3f}). "
                               f"{e['meaning']}. Lecture: {lec}.")
        for _, e in sh.iterrows():                      # every driver, structured, for the in-app inspector
            ev["signals"].append({"label": e["label"], "feature": e.get("feature", ""), "group": e["group"],
                                  "value": float(e["value"]), "shap": float(e["shap"]), "meaning": e["meaning"],
                                  "direction": "ai" if e["shap"] > 0 else "real"})
        ev["p_forensic"] = None if pd.isna(r.get("p_forensic")) else float(r["p_forensic"])
        ev["p_embedding"] = None if pd.isna(r.get("p_embedding")) else float(r["p_embedding"])
        ev["summary"] = grounded_summary(ev, s.verdict)

    # ---- 7 limitations
    D.h("8. Limitations and responsible use")
    for t in ["The training set is small and covers few generators; unseen generators may not leave the same traces.",
              "File properties can separate the classes in this dataset but are easy to fake (see the shortcut check).",
              "Re-compression, resizing, screen recording or added noise weaken several signals (Unit 3 Lab 7).",
              "Videos are judged from sampled frames; audio in video files is not analysed.",
              "SHAP and heatmaps explain what the model relied on, not proof of manipulation.",
              "The app is a triage tool: uncertain cases go to a person; provenance (C2PA) and call-back checks remain "
              "stronger controls."]:
        D.bullet(t)

    # ---- appendix
    D.h("Appendix A. Evidence glossary")
    rows = []
    for m, (det, _) in engines.items():
        for f in det.feature_names:
            lab, grp, mean = det.catalog.get(f, (f, "", ""))
            rows.append([m, lab, grp, mean])
    D.table(["Type", "Measurement", "Group", "What it tells us"], rows, [1.5, 4.2, 3.0, 7.8],
            "Every measurement used by the trained models.", font=8)
    D.h("Appendix B. Files behind this report")
    for t in ["outputs/predictions.csv (submission), outputs/predictions_detailed.csv, outputs/predictions_report.json",
              "models/<type>/validation.json, model_card.json, results_summary.md, charts (*.png)",
              "data/manifests/*_manifest.json (dataset organiser), configs/*.json (settings, dataset rules, lecture map, report content)"]:
        D.bullet(t)

    path = out_dir / f"AI_Fake_Data_Detection_Report_{stamp}.docx"
    D.save(path)
    missing = check_report(D.blocks)
    print("[ok] report check: all sections present (1-8, Appendix A and B)" if not missing
          else f"[warning] report check: missing sections {missing}")
    save_json({"created": time.strftime("%Y-%m-%d %H:%M:%S"), "predictions_chart": pc.name if pc.exists() else None,
               "files": evidence_out}, out_dir / "evidence.json")
    return path
