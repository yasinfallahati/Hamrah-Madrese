"""Printable Word (.docx) report card, right-to-left with Persian digits."""
from io import BytesIO

from django.utils import timezone
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .utils import jalali, score_text

FONT = "Tahoma"
BRAND = RGBColor(0x0F, 0x76, 0x6E)
MUTED = RGBColor(0x64, 0x74, 0x8B)
HEADER_FILL = "D9F2EF"
_FA_NUMBER = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# Elements that must come after the one we insert, per the OOXML schema order.
_AFTER_BIDI = (
    "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
    "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
    "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)
_AFTER_BIDI_VISUAL = (
    "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing",
    "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
)
_AFTER_SHD = ("w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark")


def fa_number(value):
    """Persian digits; a '.' between digits becomes the Persian decimal separator."""
    text = str(value)
    if text.replace(".", "", 1).isdigit():
        return text.translate(_FA_NUMBER)
    return text.translate(_FA_DIGITS)


def _rtl_paragraph(paragraph):
    p_pr = paragraph._p.get_or_add_pPr()
    if p_pr.find(qn("w:bidi")) is None:
        p_pr.insert_element_before(OxmlElement("w:bidi"), *_AFTER_BIDI)


def _run(paragraph, text, size=11, bold=False, color=None):
    run = paragraph.add_run(text)
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.rtl = True
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_pr.rFonts.set(qn("w:cs"), FONT)
    # Persian text uses the complex-script size/bold flags, not the plain ones.
    sz_cs = OxmlElement("w:szCs")
    sz_cs.set(qn("w:val"), str(size * 2))
    r_pr.insert_element_before(sz_cs, "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang")
    if bold:
        r_pr.insert_element_before(OxmlElement("w:bCs"), "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs")
    return run


def _paragraph(container, text="", size=11, bold=False, color=None, center=False, space_after=4):
    paragraph = container.add_paragraph()
    _rtl_paragraph(paragraph)
    if center:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(space_after)
    if text:
        _run(paragraph, text, size, bold, color)
    return paragraph


def _cell_text(cell, text, size=11, bold=False, center=False):
    paragraph = cell.paragraphs[0]
    _rtl_paragraph(paragraph)
    if center:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(4)
    _run(paragraph, text, size, bold)


def _shade(cell, fill):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().insert_element_before(shd, *_AFTER_SHD)


def _rtl_table(table, widths_cm):
    table._tbl.tblPr.insert_element_before(OxmlElement("w:bidiVisual"), *_AFTER_BIDI_VISUAL)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for column, width in zip(table.columns, widths_cm):
        column.width = Cm(width)
    for row in table.rows:
        for cell, width in zip(row.cells, widths_cm):
            cell.width = Cm(width)


def report_card_docx(report_card):
    grade_count, rows = report_card.grade_table()
    landscape = grade_count > 8
    page_width = 29.7 if landscape else 21
    usable = page_width - 4

    document = Document()
    section = document.sections[0]
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(page_width), Cm(21 if landscape else 29.7)
    section.top_margin = section.bottom_margin = Cm(1.8)
    section.left_margin = section.right_margin = Cm(2)
    document.core_properties.title = report_card.title
    # python-docx's template leaves w:zoom without the schema-required percent attribute.
    zoom = document.settings.element.find(qn("w:zoom"))
    if zoom is not None:
        zoom.set(qn("w:percent"), "100")

    student = report_card.student
    _paragraph(document, report_card.school.name, size=18, bold=True, color=BRAND, center=True, space_after=2)
    _paragraph(document, fa_number(report_card.title), size=13, bold=True, center=True, space_after=12)

    info = document.add_table(rows=1, cols=3)
    info.style = "Table Grid"
    _rtl_table(info, (usable / 3,) * 3)
    period_title = "ماه کارنامه" if report_card.period == report_card.MONTHLY else "کارنامه"
    for cell, text in zip(info.rows[0].cells, (
        f"نام دانش‌آموز: {student.full_name}",
        f"{period_title}: {fa_number(report_card.period_label or report_card.title)}",
        f"کلاس: {student.school_class.name}",
    )):
        _shade(cell, HEADER_FILL)
        _cell_text(cell, text, bold=True, center=True)
    _paragraph(document, space_after=8)

    subject_width, average_width = 4.5, 2.5
    grade_width = (usable - subject_width - average_width) / grade_count if grade_count else 0
    table = document.add_table(rows=len(rows) + 2, cols=grade_count + 2)
    table.style = "Table Grid"
    _rtl_table(table, (subject_width, *([grade_width] * grade_count), average_width))
    headers = ("درس", *(f"نمرهٔ {fa_number(n)}" for n in range(1, grade_count + 1)), "میانگین")
    for col, title in enumerate(headers):
        _shade(table.cell(0, col), HEADER_FILL)
        _cell_text(table.cell(0, col), title, bold=True, center=True)
    for index, (item, grades) in enumerate(rows, 1):
        _cell_text(table.cell(index, 0), item.subject, bold=True)
        for col, grade in enumerate(grades, 1):
            _cell_text(table.cell(index, col), fa_number(grade) if grade else "—", center=True)
        _cell_text(table.cell(index, grade_count + 1), fa_number(score_text(item.score)), bold=True, center=True)
    total = table.rows[-1].cells
    label_cell = total[0].merge(total[grade_count]) if grade_count else total[0]
    label_cell.width = Cm(subject_width + grade_width * grade_count)
    _shade(label_cell, HEADER_FILL)
    _shade(total[-1], HEADER_FILL)
    _cell_text(label_cell, "معدل کل", size=12, bold=True, center=True)
    _cell_text(total[-1], fa_number(score_text(report_card.overall_average)), size=12, bold=True, center=True)

    issued = timezone.localtime(report_card.created_at)
    issued_line = _paragraph(document, f"تاریخ صدور: {fa_number(jalali(issued.date()))}", size=9, color=MUTED, space_after=36)
    issued_line.paragraph_format.space_before = Pt(6)
    signatures = document.add_table(rows=1, cols=2)
    _rtl_table(signatures, (usable / 2, usable / 2))
    _cell_text(signatures.cell(0, 0), "مهر و امضای مدیر مدرسه", bold=True, center=True)
    _cell_text(signatures.cell(0, 1), "امضای ولی دانش‌آموز", bold=True, center=True)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
