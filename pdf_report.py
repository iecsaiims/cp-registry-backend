import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import pymupdf as fitz
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import dictionary as dd

ACCENT = colors.HexColor("#1d4f7a")
IST = ZoneInfo("Asia/Kolkata")


def ist(iso):
    try:
        return datetime.fromisoformat(iso).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")
    except (TypeError, ValueError):
        return "-"

_SUBS = {"≥": ">=", "≤": "<=", "•": "*", "–": "-", "—": "-", "’": "'", "“": '"', "”": '"', "×": "x"}

_ss = getSampleStyleSheet()
ST = {
    "title": ParagraphStyle("t", parent=_ss["Title"], fontSize=16, textColor=ACCENT, alignment=0, spaceAfter=4),
    "form": ParagraphStyle("f", parent=_ss["Heading2"], fontSize=12.5, textColor=colors.white, backColor=ACCENT, borderPadding=(4, 4, 4, 4), spaceBefore=10, spaceAfter=6),
    "section": ParagraphStyle("s", parent=_ss["Heading3"], fontSize=10.5, textColor=ACCENT, spaceBefore=6, spaceAfter=3),
    "label": ParagraphStyle("l", parent=_ss["BodyText"], fontSize=8.5, leading=10.5, textColor=colors.HexColor("#334155")),
    "value": ParagraphStyle("v", parent=_ss["BodyText"], fontSize=9, leading=11, fontName="Helvetica-Bold"),
    "small": ParagraphStyle("sm", parent=_ss["BodyText"], fontSize=8, leading=10, textColor=colors.HexColor("#475569")),
}


def _t(s):
    s = str(s)
    for a, b in _SUBS.items():
        s = s.replace(a, b)
    return escape(s.encode("latin-1", "replace").decode("latin-1"))


def fmt_value(f, v):
    if v is None or v == "" or v == []:
        return "-"
    if f["type"] == "checkbox":
        labels = {c["code"]: c["label"] for c in f["choices"]}
        return "; ".join(labels.get(c, c) for c in v)
    if f["choices"]:
        return next((c["label"] for c in f["choices"] if c["code"] == str(v)), str(v))
    if f["validation"] == "datetime_ymd":
        return str(v).replace("T", " ")
    return str(v)


def _kv_table(rows):
    data = [[Paragraph(_t(lbl), ST["label"]), Paragraph(_t(val), ST["value"])] for lbl, val in rows]
    tbl = Table(data, colWidths=[78 * mm, 102 * mm])
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d5dbe3")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    return tbl


def _form_block(fields, values, visible):
    out, rows = [], []

    def flush():
        if rows:
            out.append(_kv_table(list(rows)))
            rows.clear()
    for f in fields:
        if "@INTERNAL" in f["annotation"] or (f["type"] == "calc" and "@HIDDEN" in f["annotation"]):
            continue
        if f["section_header"] and f["name"] in visible and not f["section_header"].startswith("Section "):
            flush()
            out.append(Paragraph(_t(f["section_header"]), ST["section"]))
        if f["name"] in visible:
            rows.append((f["label"], fmt_value(f, values.get(f["name"]))))
    flush()
    return out


def _image_flowables(att):
    """Return flowables showing an attachment (images and the pages of PDFs)."""
    imgs = []
    try:
        if att["content_type"] == "application/pdf":
            doc = fitz.open(stream=att["data"], filetype="pdf")
            for page in list(doc)[:4]:
                imgs.append(page.get_pixmap(dpi=110).tobytes("png"))
        else:
            im = PILImage.open(io.BytesIO(att["data"]))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "PNG")
            imgs.append(buf.getvalue())
    except Exception:
        return [Paragraph("Preview not available for this file type; see the registry for the original.", ST["small"])]
    out = []
    for b in imgs:
        w, h = PILImage.open(io.BytesIO(b)).size
        width = 180 * mm
        height = width * h / w
        if height > 200 * mm:
            height, width = 200 * mm, 200 * mm * w / h
        out.append(Image(io.BytesIO(b), width=width, height=height))
    return out


def build_record_pdf(forms, fields, rec, followups, attachments, generated_by, serial_fields=()):
    patient_fields = [f for f in fields if f["form"] != dd.FOLLOWUP_FORM]
    fu_fields = [f for f in fields if f["form"] == dd.FOLLOWUP_FORM]
    values = {f["name"]: rec.get(f["name"]) for f in patient_fields}
    values, visible = dd.apply_logic(values, patient_fields)
    by_form = {}
    for f in fields:
        by_form.setdefault(f["form"], []).append(f)
    gen = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")

    story = [
        Paragraph("ED Chest Pain Registry - Patient Record", ST["title"]),
        _kv_table([
            ("Registry ID", rec["registry_id"]), ("Patient name", rec.get("patient_name") or "-"),
            ("UHID / MRN", rec.get("uhid_mrn") or "-"), ("Status", (rec.get("record_status") or "").title()),
            ("Created", f"{rec.get('created_by')} - {ist(rec.get('created_at'))}"),
            ("Last edited", f"{rec.get('updated_by')} - {ist(rec.get('updated_at'))}"),
        ]),
        Spacer(1, 3),
        Paragraph(_t(f"Confidential health data (DPDP Act 2023). Generated {gen} by {generated_by}."), ST["small"]),
    ]
    for fm in forms:
        story.append(Paragraph(_t(f"{fm['number']}. {fm['label']}"), ST["form"]))
        if fm["repeating"]:
            if not followups:
                story.append(Paragraph("No follow-up records.", ST["small"]))
            for i, fu in enumerate(followups, 1):
                fvals, fvis = dd.apply_logic({f["name"]: fu.get(f["name"]) for f in fu_fields}, fu_fields, parent=values)
                story.append(Paragraph(_t(f"Follow-up {i}"), ST["section"]))
                story.append(_kv_table([(f["label"], fmt_value(f, fvals.get(f["name"]))) for f in fu_fields if f["name"] in fvis]))
            continue
        story += _form_block(by_form[fm["name"]], values, visible)
        if fm["name"] == "ecg_serial":
            for e in rec.get("serial_ecgs") or []:
                svals, svis = dd.apply_logic({f["name"]: e.get(f["name"]) for f in serial_fields}, list(serial_fields), parent=values)
                story.append(Paragraph(_t(f"Serial ECG {e.get('ecg_no')}"), ST["section"]))
                story.append(_kv_table([(f["label"], fmt_value(f, svals.get(f["name"]))) for f in serial_fields
                                        if f["name"] in svis and svals.get(f["name"]) not in (None, "", []) and "@HIDDEN" not in f["annotation"]]))
    if attachments:
        story.append(PageBreak())
        story.append(Paragraph("Attachments", ST["form"]))
        att_sorted = sorted(attachments, key=lambda a: (a.get("category", "ecg") != "ecg", a["uploaded_at"]))
        for att in att_sorted:
            head = Paragraph(_t(f"{att['category_label']}: {att.get('label') or att['original_filename']} "
                                f"(uploaded by {att['uploaded_by']}, {ist(att['uploaded_at'])})"), ST["section"])
            flows = _image_flowables(att)
            story.append(KeepTogether([head, flows[0]]))
            story += flows[1:]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(15 * mm, 10 * mm, f"{rec['registry_id']} - Confidential")
        canvas.drawRightString(195 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"{rec['registry_id']} patient record")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
