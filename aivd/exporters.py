"""
Report exports of a prediction run in the formats a user asks for:

  pdf   - printable report (ReportLab): summary, validation, predictions, evidence, method, lectures
  docx  - the full Word report (aivd/report.py, written by the prediction run itself)
  pptx  - a slide deck for the presentation (python-pptx), with native charts
  xlsx  - a workbook (openpyxl): Summary, Predictions, Evidence, Validation, Lecture map, native chart
  csv   - report.csv (every column, verdict and evidence); predictions.csv stays with the run

All exporters read the same collected data (collect()), so the numbers match across formats.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pandas as pd

from .config import CONFIG_DIR, get_settings, load_json

FORMATS = ("pdf", "docx", "pptx", "xlsx", "csv")
VERDICTS = ["Likely AI-generated", "Uncertain", "Likely real"]
COLOURS = {"Likely AI-generated": "C0392B", "Uncertain": "D68910", "Likely real": "1E8449"}


def _read(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def collect(run_dir: Path, title: str, project: dict | None = None) -> dict:
    """Everything a report needs, from the files of one prediction run."""
    s = get_settings()
    run_dir = Path(run_dir)
    det = pd.read_csv(run_dir / "predictions_detailed.csv")
    rep = _read(run_dir / "predictions_report.json", {}) or {}
    ev = _read(run_dir / "report" / "evidence.json", {}) or {}
    evidence = {e["filename"]: e for e in ev.get("files", [])}
    types = sorted(det["type"].dropna().unique()) if "type" in det else []
    validation = {}
    for m in types:
        v = _read(s.models_dir_for(m) / "validation.json")
        card = _read(s.models_dir_for(m) / "model_card.json", {}) or {}
        if v:
            c = v["results"]["combined"]
            validation[m] = {"n_files": v["n_videos"], "trained_at": v["trained_at"], "dataset": v["data"],
                             "cv_folds": v["cv_folds"], "note": v.get("note", ""), "AUC": c["AUC"],
                             "Accuracy": c["Accuracy"], "Precision": c["Precision"], "Recall": c["Recall (TPR)"],
                             "F1": c["F1"], "LogLoss": c["LogLoss"], "forensic": v["selected"]["forensic"],
                             "embedding": v["selected"]["embedding"], "weight": v["selected"]["weight_forensic"],
                             "pretrained": (card.get("pretrained_model") or {}).get("id"),
                             "roc_png": str(s.models_dir_for(m) / "roc.png")}
    counts = {k: int(v) for k, v in det["verdict"].value_counts().items()}
    rc = load_json(CONFIG_DIR / "report_content.json")
    lm = load_json(CONFIG_DIR / "lecture_map.json")
    return {"title": title, "project": project or {}, "created": time.strftime("%Y-%m-%d %H:%M"),
            "run_id": run_dir.name, "n_files": len(det), "types": types, "counts": counts,
            "checks": rep.get("checks", {}), "all_checks_passed": rep.get("all_checks_passed"),
            "rows": det.sort_values("p_fake", ascending=False).to_dict(orient="records"),
            "evidence": evidence, "evidence_dir": str(run_dir / "report"), "validation": validation,
            "verdict": s.verdict, "brief": rc.get("brief", {}), "lecture_map": lm,
            "methods": lm.get("methods", {}), "algorithms": lm.get("algorithms", {}),
            "submission_csv": str(run_dir / "predictions.csv"), "docx": sorted((run_dir / "report").glob("*.docx"))}


def _logo() -> Path | None:
    """Report logo from configs/server.json -> branding.report_logo (a placeholder until replaced)."""
    try:
        from .config import PROJECT_DIR
        p = PROJECT_DIR / load_json(CONFIG_DIR / "server.json").get("branding", {}).get("report_logo",
                                                                                    "webui/branding/logo.png")
        return p if p.exists() and p.suffix.lower() in (".png", ".jpg", ".jpeg") else None
    except (OSError, ValueError):
        return None


def _fmt(x, nd=3):
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return "-" if x is None or (isinstance(x, float) and pd.isna(x)) else str(x)


def _verdict_chart(data: dict, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 2.6))
    vals = [data["counts"].get(v, 0) for v in VERDICTS]
    ax.barh(VERDICTS[::-1], vals[::-1], color=["#" + COLOURS[v] for v in VERDICTS[::-1]])
    for i, v in enumerate(vals[::-1]):
        ax.text(v + 0.1, i, str(v), va="center")
    ax.set_xlabel("files")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def _summary_lines(d: dict) -> list[str]:
    c = d["counts"]
    out = [f"{d['n_files']} files checked ({', '.join(d['types']) or '-'}): "
           f"{c.get('Likely AI-generated', 0)} likely AI-generated, {c.get('Uncertain', 0)} uncertain, "
           f"{c.get('Likely real', 0)} likely real.",
           f"Verdict rule: below {d['verdict']['real_below']} likely real, above {d['verdict']['ai_above']} "
           "likely AI-generated, otherwise uncertain (sent to a person)."]
    if d["all_checks_passed"] is not None:
        out.append("predictions.csv passed every submission check." if d["all_checks_passed"]
                   else "predictions.csv FAILED a submission check - see the checks table.")
    for m, v in d["validation"].items():
        out.append(f"{m.capitalize()} detector: cross-validated AUC {_fmt(v['AUC'])}, accuracy "
                   f"{float(v['Accuracy']):.1%} on {v['n_files']} training files"
                   + (f" ({v['note']})" if v["note"] else "") + ".")
    return out


# ---------------------------------------------------------------- CSV
def to_csv(d: dict, out: Path) -> list[Path]:
    rows = []
    for r in d["rows"]:
        e = d["evidence"].get(r["filename"], {})
        rows.append({**{k: r.get(k) for k in ("filename", "type", "p_fake", "p_forensic", "p_embedding", "verdict",
                                              "note")},
                     "evidence": " | ".join(e.get("lines", []))})
    p1 = out / "report.csv"
    pd.DataFrame(rows).to_csv(p1, index=False, lineterminator="\n")
    return [p1]


# ---------------------------------------------------------------- Excel
def to_xlsx(d: dict, out: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="2E4057")

    def table(ws, headers, rows, widths=None):
        ws.append(headers)
        for c in ws[ws.max_row]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append(r)
        ws.freeze_panes = ws.cell(row=ws.max_row - len(rows) + 1, column=1)
        for i, w in enumerate(widths or [], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.auto_filter.ref = f"A{ws.max_row - len(rows)}:{get_column_letter(len(headers))}{ws.max_row}"

    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = d["title"]
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Created {d['created']} | run {d['run_id']}" + (f" | project {d['project'].get('name')}"
                                                                if d["project"] else "")
    for i, line in enumerate(_summary_lines(d), 4):
        ws.cell(row=i, column=1, value=line)
    start = 6 + len(_summary_lines(d))
    ws.cell(row=start, column=1, value="Verdict").font = Font(bold=True)
    ws.cell(row=start, column=2, value="Files").font = Font(bold=True)
    for i, v in enumerate(VERDICTS, 1):
        ws.cell(row=start + i, column=1, value=v)
        ws.cell(row=start + i, column=2, value=d["counts"].get(v, 0))
    ch = BarChart()
    ch.type, ch.title, ch.legend = "bar", "Verdicts", None
    ch.add_data(Reference(ws, min_col=2, min_row=start, max_row=start + 3), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=start + 3))
    ch.height, ch.width = 6, 14
    ws.add_chart(ch, f"D{start}")
    ws.column_dimensions["A"].width = 110

    ws = wb.create_sheet("Predictions")
    rows = [[r["filename"], r.get("type"), r.get("p_fake"), r.get("verdict"), r.get("p_forensic"),
             r.get("p_embedding"), r.get("note")] for r in d["rows"]]
    rows = [[None if (isinstance(x, float) and pd.isna(x)) else x for x in r] for r in rows]
    table(ws, ["filename", "type", "p_fake", "verdict", "p_forensic", "p_embedding", "note"], rows,
          [42, 8, 10, 22, 11, 12, 40])
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        v = row[3].value
        if v in COLOURS:
            row[3].font = Font(bold=True, color=COLOURS[v])
        row[2].number_format = "0.000"

    ws = wb.create_sheet("Evidence")
    erows = []
    for r in d["rows"]:
        for line in d["evidence"].get(r["filename"], {}).get("lines", []):
            erows.append([r["filename"], r.get("verdict"), line])
    table(ws, ["filename", "verdict", "evidence (strongest measurements, SHAP)"], erows, [40, 20, 140])
    for row in ws.iter_rows(min_row=2):
        row[2].alignment = Alignment(wrap_text=True, vertical="top")

    ws = wb.create_sheet("Validation")
    table(ws, ["data type", "training files", "dataset", "CV folds", "AUC", "accuracy", "precision", "recall", "F1",
               "log loss", "forensic algorithm", "embedding algorithm", "pretrained model", "note"],
          [[m, v["n_files"], v["dataset"], v["cv_folds"], v["AUC"], v["Accuracy"], v["Precision"], v["Recall"], v["F1"],
            v["LogLoss"], v["forensic"], v["embedding"], v["pretrained"], v["note"]] for m, v in d["validation"].items()],
          [10, 14, 10, 9, 8, 9, 9, 8, 8, 9, 22, 22, 24, 50])
    ws = wb.create_sheet("Submission checks")
    table(ws, ["check", "passed"], [[k, "yes" if ok else "NO"] for k, ok in d["checks"].items()], [50, 10])
    ws = wb.create_sheet("Lecture map")
    lm = d["lecture_map"]
    table(ws, ["kind", "item", "lecture", "why"],
          [["measurement group", k, v.get("lecture", ""), v.get("why", "")] for k, v in lm.get("feature_groups", {}).items()]
          + [["algorithm", k, v if isinstance(v, str) else v.get("lecture", ""), ""] for k, v in lm.get("algorithms", {}).items()]
          + [["method", k, v, ""] for k, v in lm.get("methods", {}).items()], [18, 30, 60, 80])
    p = out / "report.xlsx"
    wb.save(p)
    return p


# ---------------------------------------------------------------- PDF
def to_pdf(d: dict, out: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10)
    h1, h2 = ss["Heading1"], ss["Heading2"]
    story = []

    def p(text, st=body):
        story.append(Paragraph(escape(str(text)), st))

    def tbl(data, widths, font=8):
        t = Table([[Paragraph(escape(str(c)), ParagraphStyle("c", parent=small, fontSize=font)) for c in r] for r in data],
                  colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2E4057")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6F8")]),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
        story.append(Spacer(1, 6))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.grey)
        canvas.drawString(2 * cm, 1.2 * cm, f"{d['title']} - {d['created']}")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"page {doc.page}")
        canvas.restoreState()

    if _logo():
        story.append(Image(str(_logo()), width=2.2 * cm, height=2.2 * cm, hAlign="LEFT"))
    story.append(Paragraph(escape(d["title"]), ss["Title"]))
    p(f"Created {d['created']} | prediction run {d['run_id']}"
      + (f" | project: {d['project'].get('name')}" if d["project"] else ""), small)
    story.append(Spacer(1, 10))
    story.append(Paragraph("1. Summary", h1))
    for line in _summary_lines(d):
        p("• " + line)
    chart = _verdict_chart(d, out / "_verdicts.png")
    story.append(Image(str(chart), width=14 * cm, height=6 * cm))
    if d["checks"]:
        story.append(Paragraph("Submission checks (predictions.csv)", h2))
        tbl([["check", "passed"]] + [[k, "yes" if ok else "NO"] for k, ok in d["checks"].items()], [12 * cm, 3 * cm])

    if d["validation"]:
        story.append(Paragraph("2. How good is the detector? (validation)", h1))
        p("Out-of-fold results: every training file was scored by a model that had not seen it "
          "(Unit 1 Lec 5 evaluation metrics, Unit 1 Lec 9 k-fold cross-validation).")
        tbl([["type", "files", "AUC", "accuracy", "precision", "recall", "F1", "algorithms", "pretrained model"]] +
            [[m, v["n_files"], _fmt(v["AUC"]), f"{float(v['Accuracy']):.1%}", _fmt(v["Precision"]), _fmt(v["Recall"]),
              _fmt(v["F1"]), f"{v['forensic']} + {v['embedding'] or 'none'} (w={v['weight']})", v["pretrained"] or "none"]
             for m, v in d["validation"].items()],
            [1.4 * cm, 1.2 * cm, 1.2 * cm, 1.6 * cm, 1.6 * cm, 1.4 * cm, 1.2 * cm, 4.6 * cm, 3.2 * cm])
        for m, v in d["validation"].items():
            if v["note"]:
                p(f"Note ({m}): {v['note']}", small)
            if Path(v["roc_png"]).exists():
                story.append(KeepTogether([Paragraph(f"ROC curve - {m}", small),
                                           Image(v["roc_png"], width=11 * cm, height=7.5 * cm)]))

    story.append(PageBreak())
    story.append(Paragraph("3. Predictions", h1))
    tbl([["file", "type", "p_fake", "verdict", "forensic", "embedding"]] +
        [[r["filename"], r.get("type"), _fmt(r.get("p_fake")), r.get("verdict"), _fmt(r.get("p_forensic")),
          _fmt(r.get("p_embedding"))] for r in d["rows"]],
        [6.4 * cm, 1.4 * cm, 1.5 * cm, 3.6 * cm, 1.8 * cm, 2 * cm])

    if d["evidence"]:
        story.append(PageBreak())
        story.append(Paragraph("4. Evidence for each file", h1))
        p("Strongest measurements behind each score (SHAP), with the lecture topic they relate to. The pictures show "
          "the sampled frames with their CLIP scores and the occlusion heatmap of the most suspicious frame.")
        for r in d["rows"]:
            e = d["evidence"].get(r["filename"])
            if not e:
                continue
            block = [Paragraph(escape(f"{r['filename']} - {r['verdict']} (p_fake {_fmt(r['p_fake'], 2)})"), h2)]
            snap = Path(d["evidence_dir"]) / e["snapshot"] if e.get("snapshot") else None
            if snap and snap.exists():
                from reportlab.lib.utils import ImageReader
                iw, ih = ImageReader(str(snap)).getSize()
                w = 17 * cm
                block.append(Image(str(snap), width=w, height=w * ih / iw))
            block += [Paragraph(escape("• " + line), small) for line in e.get("lines", [])]
            story.append(KeepTogether(block[:2]))
            story.extend(block[2:])
            story.append(Spacer(1, 6))

    story.append(PageBreak())
    story.append(Paragraph("5. Method and lecture mapping", h1))
    b = d["brief"]
    if b:
        p(b.get("summary", ""))
        tbl([["requirement", "how the app meets it", "lecture"]] +
            [[r["requirement"], r["how"], r["lecture"]] for r in b.get("requirements", [])],
            [5 * cm, 8 * cm, 4 * cm])
    lm = d["lecture_map"]
    tbl([["evidence group", "lecture", "why it helps"]] +
        [[k, v.get("lecture", ""), v.get("why", "")] for k, v in lm.get("feature_groups", {}).items()],
        [3.5 * cm, 6 * cm, 7.5 * cm])
    story.append(Paragraph("6. Limitations and responsible use", h1))
    for t in ["A small training set covers few generators; unseen generators may not leave the same traces.",
              "Re-compression, resizing or screen recording weaken several signals.",
              "SHAP and heatmaps explain what the model relied on; they are not proof of manipulation.",
              "Use it for triage: uncertain cases go to a person; provenance (C2PA) checks remain stronger controls."]:
        p("• " + t)
    path = out / "report.pdf"
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                      bottomMargin=1.8 * cm, title=d["title"], author="Team Phoenix").build(
        story, onFirstPage=footer, onLaterPages=footer)
    (out / "_verdicts.png").unlink(missing_ok=True)
    return path


# ---------------------------------------------------------------- PowerPoint
def to_pptx(d: dict, out: Path, max_evidence_slides: int = 8) -> Path:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Emu, Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    dark = RGBColor(0x2E, 0x40, 0x57)

    def slide(title):
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = title
        tf = s.shapes.title.text_frame
        tf.paragraphs[0].font.size = Pt(30)
        tf.paragraphs[0].font.bold = True
        tf.paragraphs[0].font.color.rgb = dark
        return s

    def bullets(s, lines, left=0.6, top=1.6, width=12.0, height=5.4, size=18):
        tb = s.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
        tb.word_wrap = True
        for i, line in enumerate(lines):
            para = tb.paragraphs[0] if i == 0 else tb.add_paragraph()
            para.text = "• " + line
            para.font.size = Pt(size)
            para.space_after = Pt(8)

    def table(s, headers, rows, top=1.6, widths=None, size=12):
        n = min(len(rows), 14)
        shape = s.shapes.add_table(n + 1, len(headers), Inches(0.5), Inches(top), Inches(12.3), Inches(0.4 * (n + 1)))
        t = shape.table
        for j, h in enumerate(headers):
            t.cell(0, j).text = h
        for i, r in enumerate(rows[:n], 1):
            for j, v in enumerate(r):
                t.cell(i, j).text = str(v)
        for row in t.rows:
            for c in row.cells:
                for para in c.text_frame.paragraphs:
                    para.font.size = Pt(size)
        if widths:
            for j, w in enumerate(widths):
                t.columns[j].width = Inches(w)

    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = d["title"]
    s.placeholders[1].text = (f"{d['project'].get('name', '')}  |  " if d["project"] else "") + \
        f"{d['n_files']} files  |  {d['created']}  |  Team Phoenix"
    if _logo():
        s.shapes.add_picture(str(_logo()), Inches(0.5), Inches(0.4), height=Inches(1.1))

    s = slide("Summary")
    bullets(s, _summary_lines(d), width=6.6, size=16)
    cd = CategoryChartData()
    cd.categories = VERDICTS
    cd.add_series("files", [d["counts"].get(v, 0) for v in VERDICTS])
    ch = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(7.4), Inches(1.6), Inches(5.5), Inches(4.5), cd).chart
    ch.has_legend = False
    for i, v in enumerate(VERDICTS):
        pt = ch.plots[0].series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = RGBColor.from_string(COLOURS[v])

    if d["validation"]:
        s = slide("How good is the detector?")
        table(s, ["type", "training files", "AUC", "accuracy", "F1", "algorithms", "pretrained model"],
              [[m, v["n_files"], _fmt(v["AUC"]), f"{float(v['Accuracy']):.1%}", _fmt(v["F1"]),
                f"{v['forensic']} + {v['embedding'] or 'none'}", v["pretrained"] or "none"]
               for m, v in d["validation"].items()], widths=[1.3, 1.6, 1.0, 1.3, 1.0, 3.8, 2.3])
        m0, v0 = next(iter(d["validation"].items()))
        if Path(v0["roc_png"]).exists():
            s.shapes.add_picture(v0["roc_png"], Inches(4.2), Inches(3.2), height=Inches(4.0))

    s = slide("Most suspicious files")
    table(s, ["file", "type", "p_fake", "verdict"],
          [[r["filename"], r.get("type"), _fmt(r.get("p_fake")), r.get("verdict")] for r in d["rows"]],
          widths=[6.3, 1.4, 1.4, 3.2], size=12)

    shown = 0
    for r in d["rows"]:
        e = d["evidence"].get(r["filename"])
        if not e or shown >= max_evidence_slides:
            continue
        s = slide(f"{r['filename']}: {r['verdict']} ({_fmt(r['p_fake'], 2)})")
        snap = Path(d["evidence_dir"]) / e["snapshot"] if e.get("snapshot") else None
        if snap and snap.exists():
            pic = s.shapes.add_picture(str(snap), Inches(0.4), Inches(1.4), width=Inches(7.6))
            if pic.height > Inches(5.9):
                ratio = Inches(5.9) / pic.height
                pic.height, pic.width = Emu(int(pic.height * ratio)), Emu(int(pic.width * ratio))
            bullets(s, e.get("lines", [])[:4], left=8.2, top=1.4, width=4.8, size=12)
        else:
            bullets(s, e.get("lines", [])[:5], size=14)
        shown += 1

    s = slide("How it works (lecture mapping)")
    lm = d["lecture_map"]
    table(s, ["evidence", "lecture"], [[k, v.get("lecture", "")] for k, v in lm.get("feature_groups", {}).items()],
          widths=[3.5, 8.8], size=12)
    s = slide("Limitations and responsible use")
    bullets(s, ["Small training set: unseen generators may not leave the same traces.",
                "Re-compression, resizing or screen recording weaken several signals.",
                "SHAP and heatmaps explain the model's reasons; they are not proof.",
                "A triage tool: uncertain cases go to a person; provenance (C2PA) is a stronger control."])
    path = out / "report.pptx"
    prs.save(path)
    return path


def export(run_dir: Path, out_dir: Path, formats, title: str, project: dict | None = None) -> list[Path]:
    """Write the requested formats into out_dir. Returns the files written.

    When the run has a Word report (report/report_blocks.json), every format is rendered from the same blocks, so
    PDF, PowerPoint, Excel and CSV contain everything the Word report does. Runs made without it fall back to the
    shorter summaries built from the prediction files."""
    from . import render
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(run_dir)
    stamp = time.strftime("%Y%m%d_%H%M")
    stem = f"AI_Fake_Data_Detection_Report_{stamp}"
    blocks, figdir = render.load_blocks(run_dir / "report")
    d = None if blocks else collect(run_dir, title, project)
    if blocks and project and project.get("name"):          # say which project the report belongs to
        blocks = _with_project(blocks, project)
    det = pd.read_csv(run_dir / "predictions_detailed.csv")
    files = []
    for f in formats:
        if f not in FORMATS:
            raise ValueError(f"unknown format '{f}'. Use: {', '.join(FORMATS)}")
        print(f"  writing {f} ...", flush=True)
        if f == "docx":
            docs = sorted((run_dir / "report").glob("*.docx"))
            if not docs:
                print("[warning] no Word report in this run (it was started without the Word report)")
                continue
            dst = out_dir / f"{stem}.docx"
            shutil.copy2(docs[-1], dst)
            files.append(dst)
        elif blocks:
            if f == "pdf":
                files.append(render.to_pdf(blocks, figdir, out_dir / f"{stem}.pdf", title, _logo()))
            elif f == "pptx":
                files.append(render.to_pptx(blocks, figdir, out_dir / f"{stem}.pptx", title))
            elif f == "xlsx":
                files.append(render.to_xlsx(blocks, figdir, out_dir / f"{stem}.xlsx", title, det,
                                            (_read(run_dir / "report" / "evidence.json", {}) or {}).get("files")))
            elif f == "csv":
                files.append(render.to_csv(blocks, out_dir / f"{stem}.csv"))
        else:
            if f == "csv":
                files += to_csv(d, out_dir)
            elif f == "xlsx":
                files.append(to_xlsx(d, out_dir))
            elif f == "pdf":
                files.append(to_pdf(d, out_dir))
            elif f == "pptx":
                files.append(to_pptx(d, out_dir))
    return files                          # the submission file predictions.csv stays with the run (Test and Results pages)


def _with_project(blocks, project):
    out = list(blocks)
    for i, b in enumerate(out):
        if b["t"] == "p" and b.get("text", "").startswith("Input:"):
            out.insert(i + 1, {"t": "p", "text": f"Project: {project['name']}", "lead": "", "italic": True, "small": True,
                               "colour": ""})
            break
    return out
