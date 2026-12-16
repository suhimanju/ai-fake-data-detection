"""
Render the report of a prediction run into PDF, PowerPoint, Excel and CSV from the blocks that the
Word report recorded (report_blocks.json). The Word report itself is the master: every heading, paragraph,
table, figure and code excerpt it holds is in every other format too, so the formats never disagree.

Blocks: title, h (level 1-3), p (text, lead, italic), li, table (caption, header, rows), fig (path, caption), code, pb.
"""
from __future__ import annotations

import csv
import json
import math
import re
import textwrap
from pathlib import Path

VERDICT_RGB = {"Likely real": "2E7D32", "Uncertain": "B26A00", "Likely AI-generated": "C62828"}
NAVY = "1F3A5F"
_NUM = re.compile(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$|^-?\d+(\.\d+)?$")


def load_blocks(report_dir: Path):
    """(blocks, figure folder) of the Word report in report_dir, or (None, None)."""
    f = Path(report_dir) / "report_blocks.json"
    if not f.exists():
        return None, None
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("blocks", []), Path(report_dir) / "figures"
    except (OSError, ValueError):
        return None, None


def _fig(figdir: Path, name: str):
    p = Path(figdir) / name
    return p if p.exists() else None


def _num(v: str):
    if isinstance(v, str) and _NUM.match(v.strip()) and not (len(v) > 1 and v.startswith("0") and v[1].isdigit()):
        try:
            return float(v.replace(",", "")) if "." in v else int(v.replace(",", ""))
        except ValueError:
            return v
    return v


# ============================================================================ PDF
def to_pdf(blocks, figdir, out: Path, title: str, logo: Path | None = None) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=ss["BodyText"], fontName="Helvetica", fontSize=9.5, leading=13, spaceAfter=5)
    st = {"title": ParagraphStyle("t", parent=base, fontSize=24, leading=28, textColor=colors.HexColor("#" + NAVY),
                                  fontName="Helvetica-Bold", spaceAfter=8),
          1: ParagraphStyle("h1", parent=base, fontSize=16, leading=20, fontName="Helvetica-Bold", spaceBefore=14,
                            spaceAfter=6, textColor=colors.HexColor("#" + NAVY), keepWithNext=1),
          2: ParagraphStyle("h2", parent=base, fontSize=12.5, leading=16, fontName="Helvetica-Bold", spaceBefore=10,
                            spaceAfter=4, textColor=colors.HexColor("#" + NAVY), keepWithNext=1),
          3: ParagraphStyle("h3", parent=base, fontSize=10.5, leading=14, fontName="Helvetica-Bold", spaceBefore=8,
                            spaceAfter=3, textColor=colors.HexColor("#" + NAVY), keepWithNext=1),
          "cap": ParagraphStyle("cap", parent=base, fontSize=8.5, leading=11, fontName="Helvetica-Oblique",
                                textColor=colors.HexColor("#444444"), spaceAfter=6),
          "cell": ParagraphStyle("cell", parent=base, fontSize=7.6, leading=9.4, spaceAfter=0),
          "head": ParagraphStyle("head", parent=base, fontSize=7.6, leading=9.4, spaceAfter=0, fontName="Helvetica-Bold",
                                 textColor=colors.white),
          "li": ParagraphStyle("li", parent=base, leftIndent=14, bulletIndent=4, spaceAfter=3)}
    W = A4[0] - 4 * cm

    def esc(t):
        return escape(str(t)).replace("\n", "<br/>")

    story, first = [], True
    for b in blocks:
        t = b["t"]
        if t == "title":
            if first and logo and Path(logo).exists():
                try:
                    story.append(Image(str(logo), width=2.2 * cm, height=2.2 * cm, kind="proportional", hAlign="LEFT"))
                    story.append(Spacer(1, 6))
                except Exception:  # noqa: BLE001
                    pass
            story.append(Paragraph(esc(b["text"]), st["title"]))
            first = False
        elif t == "h":
            story.append(Paragraph(esc(b["text"]), st[min(max(int(b["level"]), 1), 3)]))
        elif t == "p":
            col = b.get("colour")
            txt = esc(b["text"])
            if b.get("italic"):
                txt = f"<i>{txt}</i>"
            if col:
                txt = f'<font color="#{col}">{txt}</font>'
            lead = f"<b>{esc(b['lead'])}</b>" if b.get("lead") else ""
            sty = st["cap"] if b.get("small") else base
            story.append(Paragraph(lead + txt, sty))
        elif t == "li":
            lead = f"<b>{esc(b['lead'])}</b>" if b.get("lead") else ""
            story.append(Paragraph(lead + esc(b["text"]), st["li"], bulletText="•"))
        elif t == "pb":
            story.append(PageBreak())
        elif t == "table":
            if b.get("caption"):
                story.append(Paragraph(esc(b["caption"]), st["cap"]))
            hdr = [Paragraph(esc(h), st["head"]) for h in b["header"]]
            if len(b["rows"]) > 1500:                 # huge table: plain text cells (no per-cell Paragraph), ~4x faster
                story += _plain_table(b, hdr, W, TableStyle)
                continue
            data = [hdr]
            for r in b["rows"]:
                row = []
                for c in r:
                    col = VERDICT_RGB.get(str(c))
                    row.append(Paragraph(f'<font color="#{col}"><b>{esc(c)}</b></font>' if col else esc(c), st["cell"]))
                data.append(row)
            ws = [max(float(w), 0.8) for w in (b.get("widths") or [1] * len(b["header"]))]
            if len(ws) != len(b["header"]):
                ws = [1.0] * len(b["header"])
            k = W / sum(ws)
            # a long table is laid out in pieces of 300 rows; reportlab gets very slow splitting one huge table
            style = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5F9")]),
                                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D1DB")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)])
            body = data[1:]
            for a in range(0, max(len(body), 1), 300):
                tb = Table([hdr] + body[a:a + 300], colWidths=[w * k for w in ws], repeatRows=1)
                tb.setStyle(style)
                story.append(tb)
            story.append(Spacer(1, 8))
        elif t == "fig":
            p = _fig(figdir, b["path"])
            if not p:
                continue
            try:
                from PIL import Image as PI
                w, h = PI.open(p).size
            except Exception:  # noqa: BLE001
                w, h = 4, 3
            width = min(W, float(b.get("width_cm", 16)) * cm)
            height = width * h / w
            if height > 21 * cm:
                width, height = width * 21 * cm / height, 21 * cm
            story.append(KeepTogether([Image(str(p), width=width, height=height, hAlign="CENTER"),
                                       Paragraph(esc(b["caption"]), ParagraphStyle("c2", parent=st["cap"], alignment=TA_CENTER))]))
        elif t == "code":
            lines = []
            for ln in b["text"].expandtabs(4).split("\n"):
                lines += textwrap.wrap(ln, 112, subsequent_indent="      ", drop_whitespace=False,
                                       replace_whitespace=False) or [""]
            pre = Preformatted("\n".join(lines), ParagraphStyle("code", fontName="Courier", fontSize=6.6, leading=8,
                                                                backColor=colors.HexColor("#F3F4F6"), borderPadding=4,
                                                                leftIndent=2))
            story += [pre, Spacer(1, 8)]

    def footer(c, d):
        c.saveState()
        c.setFont("Helvetica", 7.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(2 * cm, 1.1 * cm, title[:90])
        c.drawRightString(A4[0] - 2 * cm, 1.1 * cm, f"Page {d.page}")
        c.restoreState()

    out = Path(out)
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                      bottomMargin=1.8 * cm, title=title, author="AI Fake Data Detection App").build(
        story, onFirstPage=footer, onLaterPages=footer)
    return out


# ============================================================================ PowerPoint
def _plain_table(b, hdr, W, TableStyle):
    """Long tables (thousands of files): one text string per cell, cut to the column width, coloured verdicts."""
    from reportlab.lib import colors
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Spacer, Table
    ws = [max(float(w), 0.8) for w in (b.get("widths") or [1] * len(b["header"]))]
    if len(ws) != len(b["header"]):
        ws = [1.0] * len(b["header"])
    k = W / sum(ws)
    cw = [w * k for w in ws]
    fs = 7.5

    def fit(text, width):
        text = str(text)
        if stringWidth(text, "Helvetica", fs) <= width - 6:
            return text
        while text and stringWidth(text + "...", "Helvetica", fs) > width - 6:
            text = text[:-1]
        return text + "..."

    body, marks = [], []
    for ri, r in enumerate(b["rows"], 1):
        row = []
        for ci, c in enumerate(r):
            row.append(fit(c, cw[ci]))
            col = VERDICT_RGB.get(str(c))
            if col:
                marks.append((ci, ri, col))
        body.append(row)
    out = []
    for a in range(0, len(body), 300):
        part = body[a:a + 300]
        style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)),
                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5F9")]),
                 ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D1DB")),
                 ("FONTSIZE", (0, 1), (-1, -1), fs), ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        for ci, ri, col in marks:
            if a < ri <= a + len(part):
                style += [("TEXTCOLOR", (ci, ri - a), (ci, ri - a), colors.HexColor("#" + col)),
                          ("FONTNAME", (ci, ri - a), (ci, ri - a), "Helvetica-Bold")]
        tb = Table([hdr] + part, colWidths=cw, repeatRows=1)
        tb.setStyle(TableStyle(style))
        out.append(tb)
    return out + [Spacer(1, 8)]


PPTX_MAX_ROWS = 200


def to_pptx(blocks, figdir, out: Path, title: str) -> Path:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Emu, Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    SW, SH = prs.slide_width, prs.slide_height
    navy = RGBColor.from_string(NAVY)
    n_slides = [0]

    def rgb(h):
        return RGBColor.from_string(h)

    def new_slide(head, sub=""):
        s = prs.slides.add_slide(blank)
        n_slides[0] += 1
        bar = s.shapes.add_shape(1, 0, 0, SW, Inches(0.85))
        bar.fill.solid(); bar.fill.fore_color.rgb = navy; bar.line.fill.background()
        tf = bar.text_frame
        tf.margin_left = Inches(0.5)
        p = tf.paragraphs[0]
        p.text = (head[:95] + ("…" if len(head) > 95 else ""))
        p.font.size = Pt(24 if len(head) < 60 else 18); p.font.bold = True; p.font.color.rgb = RGBColor(255, 255, 255)
        ft = s.shapes.add_textbox(Inches(0.5), SH - Inches(0.4), SW - Inches(1), Inches(0.3)).text_frame
        ft.text = f"{title[:70]}   ·   {n_slides[0]}"
        ft.paragraphs[0].font.size = Pt(9); ft.paragraphs[0].font.color.rgb = rgb("777777")
        if sub:
            sb = s.shapes.add_textbox(Inches(0.5), Inches(0.92), SW - Inches(1), Inches(0.35)).text_frame
            sb.text = sub
            sb.paragraphs[0].font.size = Pt(11); sb.paragraphs[0].font.italic = True; sb.paragraphs[0].font.color.rgb = rgb("555555")
        return s

    # ---------- group the blocks into slides
    cur_h = ["", ""]          # the nearest headings, used as slide titles
    text_buf = []             # (kind, lead, text, colour, italic)

    def flush_text():
        nonlocal text_buf
        if not text_buf:
            return
        budget, i = 13, 0
        while i < len(text_buf):
            s = new_slide(cur_h[0] or title, cur_h[1] if cur_h[1] != cur_h[0] else "")
            box = s.shapes.add_textbox(Inches(0.6), Inches(1.35), SW - Inches(1.2), SH - Inches(2.0)).text_frame
            box.word_wrap = True
            used, first = 0, True
            while i < len(text_buf):
                kind, lead, text, colour, ital = text_buf[i]
                lines = max(1, math.ceil((len(lead) + len(text)) / 105))
                if used + lines > budget and not first:
                    break
                p = box.paragraphs[0] if first else box.add_paragraph()
                first = False
                if lead:
                    r = p.add_run(); r.text = lead + " "; r.font.bold = True; r.font.size = Pt(15)
                r = p.add_run(); r.text = ("• " if kind == "li" else "") + text; r.font.size = Pt(15)
                r.font.italic = ital
                if colour:
                    r.font.color.rgb = rgb(colour)
                p.space_after = Pt(7)
                used += lines + 0.4
                i += 1
        text_buf = []

    def table_slides(b):
        header, rows = b["header"], b["rows"]
        if len(rows) > PPTX_MAX_ROWS:           # a slide holds about 17 rows; 20,000 files would be 1,200 slides
            b = dict(b, caption=(b.get("caption") or "")[:90] + f" (top {PPTX_MAX_ROWS} of {len(rows)}; the full list is in the Excel, CSV and Word files)")
            rows = rows[:PPTX_MAX_ROWS]
        ncol = len(header)
        ws = b.get("widths") or [1] * ncol
        if len(ws) != ncol:
            ws = [1.0] * ncol
        total_w = SW - Inches(1.0)
        colw = [int(total_w * w / sum(ws)) for w in ws]
        fs = 11 if ncol <= 4 else 9 if ncol <= 6 else 8
        cpl = [max(6, int(Emu(c).inches * (92 / fs * 1.0))) for c in colw]       # characters per line in each column

        def row_h(r):
            return max(math.ceil(max(len(str(c)), 1) / cpl[k]) for k, c in enumerate(r))

        i = 0
        part = 0
        while i < len(rows) or (i == 0 and not rows):
            part += 1
            cap = b.get("caption") or ""
            s = new_slide(cur_h[0] or title, (cap if part == 1 else cap + "  (continued)")[:150])
            lines, chunk = 1, []
            budget = 17 if fs >= 9 else 20
            while i < len(rows):
                h = row_h(rows[i])
                if chunk and lines + h > budget:
                    break
                chunk.append(rows[i]); lines += h; i += 1
            gt = s.shapes.add_table(len(chunk) + 1, ncol, Inches(0.5), Inches(1.4), total_w, Inches(0.3)).table
            for k, w in enumerate(colw):
                gt.columns[k].width = w
            for k, h in enumerate(header):
                c = gt.cell(0, k); c.text = str(h)
                c.text_frame.paragraphs[0].font.size = Pt(fs); c.text_frame.paragraphs[0].font.bold = True
                c.fill.solid(); c.fill.fore_color.rgb = navy
                c.text_frame.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)
            for ri, r in enumerate(chunk, 1):
                for k, v in enumerate(r):
                    c = gt.cell(ri, k); c.text = str(v)
                    pf = c.text_frame.paragraphs[0]
                    pf.font.size = Pt(fs)
                    col = VERDICT_RGB.get(str(v))
                    if col:
                        pf.font.color.rgb = rgb(col); pf.font.bold = True
                    c.fill.solid(); c.fill.fore_color.rgb = rgb("FFFFFF" if ri % 2 else "F2F5F9")
            if not rows:
                break

    def fig_slide(b):
        p = _fig(figdir, b["path"])
        if not p:
            return
        s = new_slide(cur_h[0] or title)
        try:
            from PIL import Image as PI
            w, h = PI.open(p).size
        except Exception:  # noqa: BLE001
            w, h = 4, 3
        maxw, maxh = SW - Inches(1.0), SH - Inches(2.5)
        sc = min(maxw / w, maxh / h)
        pw, ph = int(w * sc), int(h * sc)
        s.shapes.add_picture(str(p), int((SW - pw) / 2), Inches(1.15), pw, ph)
        cb = s.shapes.add_textbox(Inches(0.6), Inches(1.2) + ph, SW - Inches(1.2), Inches(0.6)).text_frame
        cb.word_wrap = True
        cb.text = b["caption"]
        cb.paragraphs[0].font.size = Pt(12); cb.paragraphs[0].font.italic = True; cb.paragraphs[0].alignment = PP_ALIGN.CENTER

    def code_slides(b):
        lines = []
        for ln in b["text"].expandtabs(4).split("\n"):
            lines += textwrap.wrap(ln, 120, subsequent_indent="      ", drop_whitespace=False,
                                   replace_whitespace=False) or [""]
        for k in range(0, len(lines), 26):
            s = new_slide(cur_h[0] or title, "Program code" + (f" (part {k // 26 + 1})" if len(lines) > 26 else ""))
            bx = s.shapes.add_shape(1, Inches(0.5), Inches(1.4), SW - Inches(1.0), SH - Inches(2.0))
            bx.fill.solid(); bx.fill.fore_color.rgb = rgb("F3F4F6"); bx.line.fill.background()
            tf = bx.text_frame; tf.word_wrap = False
            tf.margin_left = Inches(0.15)
            for j, ln in enumerate(lines[k:k + 26]):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                r = p.add_run(); r.text = ln or " "
                r.font.name = "Consolas"; r.font.size = Pt(11); r.font.color.rgb = rgb("222222")
                p.alignment = PP_ALIGN.LEFT

    # title slide
    head_title = next((b["text"] for b in blocks if b["t"] == "title"), title)
    s = prs.slides.add_slide(blank)
    n_slides[0] += 1
    bg = s.shapes.add_shape(1, 0, 0, SW, SH); bg.fill.solid(); bg.fill.fore_color.rgb = navy; bg.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.9), Inches(2.3), SW - Inches(1.8), Inches(3)).text_frame
    tb.word_wrap = True
    tb.text = head_title
    tb.paragraphs[0].font.size = Pt(40); tb.paragraphs[0].font.bold = True; tb.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)
    started = False
    n_sub = 0
    for b in blocks:
        if b["t"] == "title":
            started = True
            continue
        if started and b["t"] == "p" and n_sub < 3:
            p = tb.add_paragraph(); p.text = b["text"]; p.font.size = Pt(18); p.font.color.rgb = RGBColor(220, 228, 240)
            n_sub += 1
        elif started and b["t"] == "h":
            break

    seen_title = False
    skip_cover = 0
    for b in blocks:
        t = b["t"]
        if t == "title":
            seen_title = True
            skip_cover = 3                        # the next paragraphs are on the title slide already
            continue
        if skip_cover and t == "p":
            skip_cover -= 1
            continue
        skip_cover = 0
        if t == "h":
            flush_text()
            lvl = int(b["level"])
            if lvl == 1:
                cur_h = [b["text"], b["text"]]
            elif lvl == 2:
                cur_h = [b["text"], cur_h[0] if cur_h[0] != b["text"] else ""]
            else:
                cur_h = [b["text"], cur_h[1]]
        elif t in ("p", "li"):
            text_buf.append((t, b.get("lead", ""), b["text"], b.get("colour", ""), b.get("italic", False)))
        elif t == "table":
            flush_text(); table_slides(b)
        elif t == "fig":
            flush_text(); fig_slide(b)
        elif t == "code":
            flush_text(); code_slides(b)
        elif t == "pb":
            flush_text()
    flush_text()
    out = Path(out)
    prs.save(str(out))
    return out


# ============================================================================ Excel
def to_xlsx(blocks, figdir, out: Path, title: str, predictions=None, evidence=None) -> Path:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    NCOL, CW = 8, 26
    for c in range(1, NCOL + 1):
        ws.column_dimensions[get_column_letter(c)].width = CW
    total_chars = NCOL * CW * 1.05
    r = 1
    toc = []

    def put_text(text, font=None, height_lines=None, fill=None, indent=0):
        nonlocal r
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NCOL)
        c = ws.cell(row=r, column=1, value=text)
        c.alignment = Alignment(wrap_text=True, vertical="top", indent=indent)
        if font:
            c.font = font
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        lines = height_lines or max(1, math.ceil(len(str(text)) / total_chars))
        ws.row_dimensions[r].height = min(409, 15.5 * lines)
        r += 1

    for b in blocks:
        t = b["t"]
        if t == "title":
            put_text(b["text"], Font(size=20, bold=True, color=NAVY), 2)
        elif t == "h":
            lvl = int(b["level"])
            r += 1 if lvl == 1 else 0
            toc.append((r, b["text"], lvl))
            put_text(b["text"], Font(size=[0, 15, 12.5, 11][min(lvl, 3)], bold=True, color=NAVY),
                     fill="E8EEF6" if lvl == 1 else None)
        elif t == "p":
            txt = (b.get("lead", "") + b["text"]).strip()
            f = Font(italic=b.get("italic", False), size=10 if b.get("small") else 11,
                     color=b.get("colour") or "000000", bold=bool(b.get("lead")) and not b["text"])
            put_text(txt, f)
        elif t == "li":
            put_text("•  " + (b.get("lead", "") + b["text"]).strip(), None, indent=1)
        elif t == "pb":
            r += 1
        elif t == "table":
            if b.get("caption"):
                put_text(b["caption"], Font(italic=True, size=9.5, color="444444"))
            nc = min(len(b["header"]), NCOL)
            for k, h in enumerate(b["header"][:nc], 1):
                c = ws.cell(row=r, column=k, value=h)
                c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=NAVY)
                c.alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
            for row in b["rows"]:
                lines = 1
                for k, v in enumerate(row[:nc], 1):
                    val = _num(v)
                    c = ws.cell(row=r, column=k, value=val)
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                    col = VERDICT_RGB.get(str(v))
                    if col:
                        c.font = Font(bold=True, color=col)
                    lines = max(lines, math.ceil(len(str(v)) / (CW * 1.0)))
                ws.row_dimensions[r].height = min(300, 15.5 * lines)
                r += 1
            r += 1
        elif t == "fig":
            p = _fig(figdir, b["path"])
            if not p:
                continue
            try:
                img = XImage(str(p))
                sc = min(1.0, 880 / img.width)
                img.width, img.height = int(img.width * sc), int(img.height * sc)
                ws.add_image(img, f"A{r}")
                r += math.ceil(img.height / 20) + 1
            except Exception:  # noqa: BLE001
                pass
            put_text(b["caption"], Font(italic=True, size=9.5, color="444444"))
            r += 1
        elif t == "code":
            for ln in b["text"].expandtabs(4).split("\n"):
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NCOL)
                c = ws.cell(row=r, column=1, value=ln if ln else " ")
                c.font = Font(name="Consolas", size=9)
                c.fill = PatternFill("solid", fgColor="F3F4F6")
                r += 1
            r += 1
    # contents sheet with links
    ct = wb.create_sheet("Contents", 0)
    ct.column_dimensions["A"].width = 90
    ct["A1"] = title
    ct["A1"].font = Font(size=16, bold=True, color=NAVY)
    for k, (row, text, lvl) in enumerate(toc, 3):
        c = ct.cell(row=k, column=1, value=("    " * (lvl - 1)) + text)
        c.hyperlink = f"#Report!A{row}"
        c.font = Font(color="1F4E9E", underline="single", bold=lvl == 1)
    if predictions is not None and len(predictions):
        pr = wb.create_sheet("Predictions")
        cols = [c for c in ["filename", "type", "p_fake", "verdict", "p_forensic", "p_embedding", "seen_in_training", "note"]
                if c in predictions.columns]
        for k, cname in enumerate(cols, 1):
            c = pr.cell(row=1, column=k, value=cname)
            c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=NAVY)
            pr.column_dimensions[get_column_letter(k)].width = 46 if cname in ("filename", "note") else 18
        for i, row in enumerate(predictions[cols].itertuples(index=False), 2):
            for k, v in enumerate(row, 1):
                v = None if (isinstance(v, float) and v != v) else (bool(v) if cols[k - 1] == "seen_in_training" else v)
                c = pr.cell(row=i, column=k, value=v)
                if cols[k - 1] == "verdict" and v in VERDICT_RGB:
                    c.font = Font(bold=True, color=VERDICT_RGB[v])
        pr.freeze_panes = "A2"
        pr.auto_filter.ref = pr.dimensions
    if evidence:                       # one row per evidence line of every detailed finding (section 7)
        ev = wb.create_sheet("Evidence")
        for k, (h, w) in enumerate([("filename", 36), ("type", 10), ("p_fake", 10), ("verdict", 22), ("evidence", 120)], 1):
            c = ev.cell(row=1, column=k, value=h)
            c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor=NAVY)
            ev.column_dimensions[get_column_letter(k)].width = w
        i = 2
        for e in evidence:
            for line in (e.get("lines") or ["(no evidence lines)"]):
                for k, v in enumerate([e.get("filename"), e.get("type"), e.get("p_fake"), e.get("verdict"), line], 1):
                    ev.cell(row=i, column=k, value=v)
                i += 1
        ev.freeze_panes = "A2"
        ev.auto_filter.ref = ev.dimensions
    ws.sheet_view.showGridLines = False
    out = Path(out)
    wb.save(str(out))
    return out


# ============================================================================ CSV
def to_csv(blocks, out: Path) -> Path:
    """One CSV that holds the whole report in reading order: column A says what the row is."""
    out = Path(out)
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        for b in blocks:
            t = b["t"]
            if t == "title":
                w.writerow(["TITLE", b["text"]])
            elif t == "h":
                w.writerow([])
                w.writerow(["#" * int(b["level"]), b["text"]])
            elif t == "p":
                w.writerow(["text", (b.get("lead", "") + b["text"]).strip()])
            elif t == "li":
                w.writerow(["bullet", (b.get("lead", "") + b["text"]).strip()])
            elif t == "table":
                w.writerow([])
                w.writerow(["TABLE", b.get("caption", "")])
                w.writerow(["header"] + b["header"])
                for r in b["rows"]:
                    w.writerow(["row"] + r)
                w.writerow([])
            elif t == "fig":
                w.writerow(["FIGURE", b["caption"] + "  (the picture is in the Word, PDF, PowerPoint and Excel versions)"])
            elif t == "code":
                for ln in b["text"].expandtabs(4).split("\n"):
                    w.writerow(["code", ln])
            elif t == "pb":
                w.writerow([])
    return out
