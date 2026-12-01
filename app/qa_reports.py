"""Combined QA reports: a cover page followed by Image QA reports and uploaded Other QA files."""
import io
import os
from xml.sax.saxutils import escape

# Logo shown on every report page. None = pylinac's own logo on analysis pages, no logo on cover pages.
LOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "core", "static", "assets", "img", "brand", "montefiore_logo_new.png")
if not os.path.isfile(LOGO):
    LOGO = None

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}


def _now_text():
    """Now in the site's time zone (settings.TIME_ZONE), not the PC's clock zone."""
    from django.utils import timezone

    return timezone.localtime().strftime("%Y-%m-%d %H:%M")


def _styles():
    from reportlab.lib.styles import getSampleStyleSheet

    styles = getSampleStyleSheet()
    return styles, styles["BodyText"].clone("small", fontSize=8.5, leading=10.5)


def _logo_flowable():
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image

    w, h = ImageReader(LOGO).getSize()
    logo = Image(LOGO, width=5 * cm, height=5 * cm * h / w)
    logo.hAlign = "LEFT"
    return logo


def _result_summary(rows):
    """'4 documents: 3 Pass, 1 Warning' from the contents rows (date, type, document, result, pages)."""
    counts = {}
    for row in rows:
        result = str(row[3] or "").strip() or "No result"
        counts[result] = counts.get(result, 0) + 1
    order = ["Pass", "Review", "Warning", "Fail", "Error"]
    parts = [f"{counts[r]} {r}" for r in sorted(counts, key=lambda r: (order.index(r) if r in order else 99, r))]
    return f"{len(rows)} document{'s' if len(rows) != 1 else ''}: " + ", ".join(parts)


NOT_APPROVED = "Not yet approved"


def cover_page(title, details, rows, comments="", created=None, approved_by="", approved_on=""):
    """
    PDF bytes for the summary page: title, a details table (with the approval lines), the results summary,
    the comments, and a contents table (rows: date, type, document, result, pages).
    created: the "Report created" time (now if not given, so a re-stamped page keeps the original time).
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles, small = _styles()
    body = styles["BodyText"]
    story = [_logo_flowable(), Spacer(1, 0.3 * cm)] if LOGO else []
    story += [Paragraph(escape(title), styles["Title"]), Spacer(1, 0.3 * cm)]

    details = list(details) + [("Results", _result_summary(rows)),
                               ("Report created", created or _now_text()),
                               ("Approved by", approved_by or NOT_APPROVED),
                               ("Approve Date", approved_on or "-")]
    info = Table([[Paragraph(f"<b>{escape(k)}</b>", body), Paragraph(escape(str(v)), body)] for k, v in details],
                 colWidths=[4 * cm, 13 * cm])
    info.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
    story += [info, Spacer(1, 0.5 * cm)]

    # The physicist's comments, in a light box; line breaks kept.
    text = "<br/>".join(escape(line) for line in (comments or "").strip().splitlines()) or "None."
    box = Table([[Paragraph("<b>Comments</b>", body)], [Paragraph(text, body)]], colWidths=[17 * cm])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, colors.grey),
                             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f6f9fc")),
                             ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [box, Spacer(1, 0.6 * cm), Paragraph("<b>Contents</b>", body), Spacer(1, 0.2 * cm)]

    header = ["Date", "Type", "Document", "Result", "Pages"]
    data = [[Paragraph(f"<b>{h}</b>", small) for h in header]]
    data += [[Paragraph(escape(str(c)), small) for c in row] for row in rows]
    table = Table(data, colWidths=[2.3 * cm, 2.2 * cm, 9.0 * cm, 2.0 * cm, 1.5 * cm], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f6f9fc")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(table)

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                      topMargin=1.8 * cm, bottomMargin=1.8 * cm, title=title).build(story)
    return buf.getvalue()


def image_to_pdf(path, heading):
    """PDF bytes: one A4 page with a heading and the image scaled to fit."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer

    styles, _ = _styles()
    page_w, page_h = A4
    max_w, max_h = page_w - 4 * cm, page_h - 7 * cm
    w, h = ImageReader(path).getSize()
    scale = min(max_w / w, max_h / h)  # fit the page, keeping proportions
    story = [_logo_flowable(), Spacer(1, 0.3 * cm)] if LOGO else []
    story += [Paragraph(escape(heading), styles["Heading2"]), Spacer(1, 0.3 * cm), Image(path, w * scale, h * scale)]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                      topMargin=1.8 * cm, bottomMargin=1.8 * cm).build(story)
    return buf.getvalue()


def note_page(text):
    """PDF bytes: one page with a short message (used when a document cannot be added)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    styles, _ = _styles()
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm).build(
        [Paragraph(escape(text), styles["Heading2"])])
    return buf.getvalue()


def build_combined_report(title, details, parts, comments=""):
    """
    parts: list of dicts with keys date, kind, name, result, path, heading.
    Returns PDF bytes: summary page (with the comments), then each part (PDFs appended, images placed on a page).
    """
    from pypdf import PdfReader, PdfWriter

    pdfs, rows = [], []
    for part in parts:
        path = part["path"]
        try:
            if not path or not os.path.isfile(path):
                raise FileNotFoundError("file not found")
            if os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS:
                data = image_to_pdf(path, part["heading"])
            else:
                with open(path, "rb") as fh:
                    data = fh.read()
            pages = len(PdfReader(io.BytesIO(data)).pages)
        except Exception as exc:
            data = note_page(f"{part['heading']}: could not be added ({exc}).")
            pages = 1
            part = dict(part, result=(part["result"] + " (missing)").strip())
        pdfs.append(data)
        rows.append([part["date"], part["kind"], part["name"], part["result"], pages])

    # Everything needed to draw the summary page again later (when the report is approved or unapproved).
    cover = {"title": title, "details": [list(d) for d in details], "rows": rows, "comments": comments,
             "created": _now_text()}
    first = cover_page(title, details, rows, comments, created=cover["created"])
    cover["pages"] = len(PdfReader(io.BytesIO(first)).pages)

    writer = PdfWriter()
    try:
        for data in [first] + pdfs:
            writer.append(io.BytesIO(data))
        out = io.BytesIO()
        writer.write(out)
    finally:
        writer.close()
    return out.getvalue(), cover


def restamp_cover(pdf_path, cover, approved_by="", approved_on=""):
    """
    PDF bytes: the report at pdf_path with its summary page redrawn with the given approval lines.
    cover is the dict build_combined_report returned; only the summary page(s) change.
    Returns (pdf bytes, cover pages count).
    """
    from pypdf import PdfReader, PdfWriter

    first = cover_page(cover["title"], cover["details"], cover["rows"], cover.get("comments", ""),
                       created=cover.get("created"), approved_by=approved_by, approved_on=approved_on)
    old_pages = int(cover.get("pages") or 1)
    with open(pdf_path, "rb") as fh:
        reader = PdfReader(io.BytesIO(fh.read()))
    if len(reader.pages) <= old_pages:
        raise ValueError("the report has no pages after its summary page")
    writer = PdfWriter()
    try:
        writer.append(io.BytesIO(first))
        writer.append(reader, pages=(old_pages, len(reader.pages)))
        out = io.BytesIO()
        writer.write(out)
    finally:
        writer.close()
    return out.getvalue(), len(PdfReader(io.BytesIO(first)).pages)
