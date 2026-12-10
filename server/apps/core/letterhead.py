"""The business's own heading on every file it downloads: its logo, its name and how to reach it, so a printed or
forwarded PDF, Excel sheet or CSV always shows which business it belongs to. One place, so every file looks the same."""
import re
from io import BytesIO

INK, MUTED, RULE = "#10213d", "#5b6b82", "#d6e1f0"


def contact_parts(organization):
    """Phone, email and address (on one line), whichever the business has filled in."""
    address = " ".join((organization.address or "").split())
    return [part for part in (organization.phone, organization.email, address) if part]


def contact_line(organization):
    return " · ".join(contact_parts(organization))


def file_name(organization, name):
    """The download's name starting with the business's own, e.g. linmart-to-buy-2026-12-10.pdf."""
    prefix = re.sub(r"[^a-z0-9]+", "-", (organization.slug or organization.name or "").lower()).strip("-")
    return f"{prefix}-{name}" if prefix else name


def logo_bytes(organization):
    """The light-surface logo as PNG bytes, or None when there is none or it cannot be read."""
    if not organization.logo:
        return None
    try:
        with organization.logo.open("rb") as stored:
            return stored.read()
    except (FileNotFoundError, OSError, ValueError):
        return None


def pdf_heading(organization, title, subtitle="", width=None):
    """ReportLab flowables for the top of a PDF: logo and business name with contacts, a rule, then the document's
    title and an optional line under it (date made, month covered...)."""
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    styles = getSampleStyleSheet()
    name_style = styles["Heading1"].clone("businessName", fontSize=16, leading=19, spaceBefore=0, spaceAfter=1,
                                          textColor=colors.HexColor(INK))
    contact_style = styles["BodyText"].clone("businessContact", fontSize=8.5, leading=11, textColor=colors.HexColor(MUTED))
    title_style = styles["Title"].clone("documentTitle", alignment=0, fontSize=17, leading=21, spaceBefore=0, spaceAfter=1)
    subtitle_style = styles["BodyText"].clone("documentSubtitle", fontSize=9, leading=12, textColor=colors.HexColor(MUTED))

    who = [Paragraph(escape(organization.name), name_style)]
    contacts = contact_line(organization)
    if contacts:
        who.append(Paragraph(escape(contacts), contact_style))
    logo = None
    raw = logo_bytes(organization)
    if raw:
        try:
            pixels_wide, pixels_high = ImageReader(BytesIO(raw)).getSize()
            box_w, box_h = 42 * mm, 18 * mm
            scale = min(box_w / pixels_wide, box_h / pixels_high)
            logo = Image(BytesIO(raw), width=pixels_wide * scale, height=pixels_high * scale)
        except Exception:  # a damaged logo never stops the file from downloading
            logo = None
    if logo:
        head = Table([[logo, who]], colWidths=[logo.drawWidth + 5 * mm, None], hAlign="LEFT")
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        top = [head]
    else:
        top = who
    rule = Table([[""]], colWidths=[width] if width else None, rowHeights=[1])
    rule.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.2, colors.HexColor(INK))]))
    story = top + [Spacer(0, 2.5 * mm), rule, Spacer(0, 4 * mm), Paragraph(escape(title), title_style)]
    if subtitle:
        story.append(Paragraph(escape(subtitle), subtitle_style))
    return story + [Spacer(0, 5 * mm)]


def xlsx_brand(book, organization, title, heading_sheet=None):
    """Marks a workbook as the business's: its name in the file's properties and in the printed header of every
    sheet, and the logo, name and contacts at the top of heading_sheet (whose rows are moved down to make room).
    Sheets read back by an import keep row 1 untouched: pass only a sheet that is for reading."""
    book.properties.creator = organization.name
    book.properties.title = f"{title} — {organization.name}"
    for sheet in book.worksheets:
        sheet.oddHeader.left.text = organization.name
        sheet.oddHeader.right.text = title
        sheet.evenHeader.left.text = organization.name
        sheet.evenHeader.right.text = title
    if heading_sheet is None:
        return
    from openpyxl.styles import Font
    rows = 5
    heading_sheet.insert_rows(1, rows)
    raw = logo_bytes(organization)
    text_column = "A"
    if raw:
        try:
            from openpyxl.drawing.image import Image
            image = Image(BytesIO(raw))
            scale = min(150 / image.width, 60 / image.height)
            image.width, image.height = image.width * scale, image.height * scale
            heading_sheet.add_image(image, "A1")
            text_column = "B"
        except Exception:
            pass
    heading_sheet[f"{text_column}1"] = organization.name
    heading_sheet[f"{text_column}1"].font = Font(bold=True, size=16, color=INK.lstrip("#"))
    contacts = contact_line(organization)
    if contacts:
        heading_sheet[f"{text_column}2"] = contacts
        heading_sheet[f"{text_column}2"].font = Font(size=10, color=MUTED.lstrip("#"))
    heading_sheet[f"{text_column}3"] = title
    heading_sheet[f"{text_column}3"].font = Font(size=10, italic=True, color=MUTED.lstrip("#"))
    for row in (1, 2, 3):
        heading_sheet.row_dimensions[row].height = 20


def csv_heading(organization, title, made=None):
    """Rows for the top of a CSV: business name, contacts, what the file is and when it was made, then a blank row."""
    rows = [[organization.name]]
    contacts = contact_line(organization)
    if contacts:
        rows.append([contacts])
    rows.append([title + (f" · made {made:%d %b %Y %H:%M}" if made else "")])
    rows.append([])
    return rows
