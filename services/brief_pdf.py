# PDF of a chosen offer, for contractors or for an energy advisor
"""
Builds the downloadable brief as a PDF (ReportLab, built-in Helvetica, which covers €, ä, ö, ü, ß).

The content comes in as plain data (see make_brief_pdf), so this file knows nothing about Streamlit.
The caller passes its texts already translated; the fixed headings here go through t(), so the PDF
is in the language chosen when it is made.
"""

import io
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from services.i18n import t

INK = colors.HexColor("#14232B")
MUTED = colors.HexColor("#5F6B72")
TEAL = colors.HexColor("#0F4C5C")
LINE = colors.HexColor("#E2DFD8")
SOFT = colors.HexColor("#F4F3EF")

Rows = Sequence[Tuple[str, str]]


def _styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["Normal"]
    s = {
        "brand": ParagraphStyle("brand", base, fontName="Helvetica-Bold", fontSize=10, textColor=TEAL),
        "title": ParagraphStyle("title", base, fontName="Helvetica-Bold", fontSize=18, leading=22,
                                textColor=INK, spaceBefore=4, spaceAfter=2),
        "sub": ParagraphStyle("sub", base, fontSize=9.5, textColor=MUTED, spaceAfter=10),
        "h": ParagraphStyle("h", base, fontName="Helvetica-Bold", fontSize=11, textColor=TEAL,
                            spaceBefore=12, spaceAfter=4),
        "body": ParagraphStyle("body", base, fontSize=9.5, leading=13, textColor=INK),
        "small": ParagraphStyle("small", base, fontSize=8, leading=11, textColor=MUTED),
        "cell": ParagraphStyle("cell", base, fontSize=9, leading=12, textColor=INK),
        "cellb": ParagraphStyle("cellb", base, fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=INK),
        "cellm": ParagraphStyle("cellm", base, fontSize=8, leading=11, textColor=MUTED),
        "cellr": ParagraphStyle("cellr", base, fontSize=9, leading=12, textColor=INK, alignment=TA_RIGHT),
        "note": ParagraphStyle("note", base, fontSize=9.5, leading=13, textColor=INK, backColor=SOFT,
                               borderPadding=(6, 8, 6, 8), spaceBefore=4, spaceAfter=6),
    }
    return s


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text)), style)


def _rows_table(rows: Rows, s: Dict[str, ParagraphStyle], width: float) -> Table:
    data = [[_p(k, s["cellm"]), _p(v, s["cell"])] for k, v in rows]
    table = Table(data, colWidths=[width * 0.32, width * 0.68])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def make_brief_pdf(
    title: str,
    subtitle: str,
    intro: str,
    sections: List[Tuple[str, Rows]],
    work: List[Dict[str, str]],
    show_prices: bool,
    totals: Rows = (),
    notes: Sequence[str] = (),
    footer: str = "",
) -> bytes:
    """
    work: one dict per item with "name", "material", "quantity", optional "legal",
    and with show_prices also "price", "labour", "grant".
    """
    s = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm, title=title, author="RenovAIte")
    width = doc.width
    story = [_p("RenovAIte", s["brand"]), _p(title, s["title"]), _p(subtitle, s["sub"])]
    if intro:
        story.append(_p(intro, s["note"]))

    for heading, rows in sections:
        rows = [(k, v) for k, v in rows if v]
        if rows:
            story += [_p(heading, s["h"]), _rows_table(rows, s, width)]

    story.append(_p(t("Work"), s["h"]))
    head = [t("Work"), t("Material"), t("Quantity")] + ([t("Estimate")] if show_prices else [])
    data = [[_p(h, s["cellm"]) for h in head]]
    for w in work:
        material = escape(w.get("material", ""))
        extra = [w.get("legal")] + ([t("Labour {amount}", amount=w["labour"]), w.get("grant")] if show_prices else [])
        extra = [escape(e) for e in extra if e]
        if extra:
            material += f'<br/><font size="8" color="#5F6B72">{"<br/>".join(extra)}</font>'
        row = [_p(w.get("name", ""), s["cellb"]), Paragraph(material, s["cell"]), _p(w.get("quantity", ""), s["cell"])]
        if show_prices:
            row.append(_p(w.get("price", ""), s["cellr"]))
        data.append(row)
    cols = [0.2, 0.42, 0.18, 0.2] if show_prices else [0.22, 0.5, 0.28]
    table = Table(data, colWidths=[width * c for c in cols], repeatRows=1)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(table)

    if totals:
        story += [Spacer(1, 6), _rows_table(list(totals), s, width)]
    if notes:
        story.append(_p(t("Funding and tax notes"), s["h"]))
        story += [_p(f"• {n}", s["body"]) for n in notes]
    if footer:
        story += [Spacer(1, 14), _p(footer, s["small"])]
    doc.build(story)
    return buf.getvalue()
