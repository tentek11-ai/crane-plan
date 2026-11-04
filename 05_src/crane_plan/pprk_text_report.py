"""A4 front matter and explanatory-note renderer for a composed PPRk bundle.

This module is deliberately limited to document layout.  It consumes the
immutable bundle produced by :mod:`pprk_composer` and never derives or
recalculates engineering values.
"""

from __future__ import annotations

import io
from html import escape
from pathlib import Path
from typing import Iterable, Mapping

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from .pprk_composer import PPRKBundle, PPRKSheet


_SERVICE_ORDER = (
    "service.title",
    "service.approvals",
    "service.familiarization",
    "service.contents",
)
_PLACEHOLDER_PREFIX = "⟦НЕ ЗАПОЛНЕНО:"


class _SectionHeading(Paragraph):
    def __init__(self, section_id: str, text: str, style: ParagraphStyle):
        super().__init__(text, style)
        self.section_id = section_id


class _TrackingDocTemplate(SimpleDocTemplate):
    """Record actual PDF start pages for section headings after wrapping."""

    def __init__(self, *args, page_offset: int = 0, **kwargs):
        super().__init__(*args, **kwargs)
        self.page_offset = page_offset
        self.section_pages: dict[str, int] = {}

    def afterFlowable(self, flowable) -> None:  # noqa: N802 - ReportLab API
        if isinstance(flowable, _SectionHeading):
            self.section_pages.setdefault(flowable.section_id, self.page + self.page_offset)


def _font() -> str:
    for path in (
        Path("C:/Windows/Fonts/isocpeur.ttf"),
        Path("C:/Windows/Fonts/ARIALN.TTF"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ):
        if path.exists():
            if "CranePlanGOST" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("CranePlanGOST", str(path)))
            return "CranePlanGOST"
    return "Helvetica"


def _frame(canvas: Canvas, page_number: int, total_pages: int | None = None) -> None:
    width, height = A4
    canvas.saveState()
    canvas.setStrokeColor(colors.black)
    canvas.setLineWidth(0.55)
    canvas.rect(20 * mm, 5 * mm, width - 25 * mm, height - 10 * mm)
    canvas.line(20 * mm, 14 * mm, width - 5 * mm, 14 * mm)
    canvas.setFont(_font(), 7)
    canvas.drawString(22 * mm, 8 * mm, "ППРк")
    label = f"Лист {page_number}"
    if total_pages:
        label += f" из {total_pages}"
    canvas.drawRightString(width - 8 * mm, 8 * mm, label)
    canvas.restoreState()


def _field_text(value: object) -> tuple[str, bool]:
    text = "" if value is None else str(value).strip()
    if text.startswith(_PLACEHOLDER_PREFIX):
        text = text.removeprefix("⟦").removesuffix("⟧")
        return text, True
    return text or "____________________________", False


def _draw_wrapped(
    canvas: Canvas,
    text: str,
    x: float,
    y: float,
    width: float,
    *,
    font_size: float = 9,
    leading: float = 11,
    alignment: int = TA_LEFT,
    placeholder: bool = False,
) -> float:
    style = ParagraphStyle(
        "CanvasText",
        fontName=_font(),
        fontSize=font_size,
        leading=leading,
        alignment=alignment,
        textColor=colors.HexColor("#C00000") if placeholder else colors.black,
    )
    paragraph = Paragraph(escape(text).replace("\n", "<br/>"), style)
    _, height = paragraph.wrap(width, 70 * mm)
    paragraph.drawOn(canvas, x, y - height)
    return y - height


def draw_title_page(
    canvas: Canvas,
    sheet: PPRKSheet,
    *,
    page_number: int = 1,
    total_pages: int | None = None,
) -> None:
    """Draw the fixed A4 title sheet from bundle fields."""

    fields = dict(sheet.fields)
    width, height = A4
    _frame(canvas, page_number, total_pages)
    canvas.setFont(_font(), 9)
    canvas.drawCentredString(width / 2, height - 25 * mm, fields.get("organization") or "________________")
    canvas.setFont(_font(), 10)
    canvas.drawString(24 * mm, height - 42 * mm, "УТВЕРЖДАЮ")
    canvas.drawRightString(width - 24 * mm, height - 42 * mm, "СОГЛАСОВАНО")
    canvas.setFont(_font(), 15)
    canvas.drawCentredString(width / 2, height - 75 * mm, "ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ")
    canvas.setFont(_font(), 11)
    title, title_missing = _field_text(fields.get("title"))
    _draw_wrapped(
        canvas,
        title,
        30 * mm,
        height - 86 * mm,
        width - 60 * mm,
        font_size=11,
        leading=14,
        alignment=TA_CENTER,
        placeholder=title_missing,
    )
    rows = (
        ("Вид подъемного сооружения", "lifting_equipment_type"),
        ("Марка крана", "crane_model"),
        ("Конфигурация", "crane_configurations"),
        ("Объект", "object_name"),
        ("Адрес", "object_address"),
        ("Шифр проекта", "project_code"),
        ("Разработчик", "developer_position"),
        ("Ф.И.О. разработчика", "developer_name"),
        ("Руководитель", "manager_position"),
        ("Ф.И.О. руководителя", "manager_name"),
    )
    y = height - 112 * mm
    canvas.setLineWidth(0.35)
    for label, key in rows:
        canvas.rect(27 * mm, y - 8 * mm, 55 * mm, 8 * mm)
        canvas.rect(82 * mm, y - 8 * mm, width - 109 * mm, 8 * mm)
        canvas.setFont(_font(), 7.5)
        canvas.drawString(29 * mm, y - 5.3 * mm, label)
        value, missing = _field_text(fields.get(key))
        canvas.setFillColor(colors.HexColor("#C00000") if missing else colors.black)
        canvas.drawString(84 * mm, y - 5.3 * mm, value[:74])
        canvas.setFillColor(colors.black)
        y -= 8 * mm
    city, city_missing = _field_text(fields.get("issue_city"))
    year, year_missing = _field_text(fields.get("issue_year"))
    canvas.setFillColor(colors.HexColor("#C00000") if city_missing or year_missing else colors.black)
    canvas.setFont(_font(), 9)
    canvas.drawCentredString(width / 2, 23 * mm, f"{city}, {year}")
    canvas.setFillColor(colors.black)
    canvas.showPage()


def draw_approval_page(
    canvas: Canvas,
    sheet: PPRKSheet,
    *,
    page_number: int = 2,
    total_pages: int | None = None,
) -> None:
    """Draw exactly eight approval cells, padding or truncating defensively."""

    width, height = A4
    _frame(canvas, page_number, total_pages)
    canvas.setFont(_font(), 14)
    canvas.drawCentredString(width / 2, height - 20 * mm, "ЛИСТ СОГЛАСОВАНИЙ")
    slots = list(sheet.approval_slots[:8])
    slots.extend(("", "", "", "", "") for _ in range(8 - len(slots)))
    left = 24 * mm
    top = height - 32 * mm
    cell_w = (width - 52 * mm) / 2
    cell_h = 58 * mm
    labels = ("Организация", "Должность", "Ф.И.О.", "Подпись", "Дата")
    for index, values in enumerate(slots):
        column = index % 2
        row = index // 2
        x = left + column * (cell_w + 4 * mm)
        y = top - (row + 1) * cell_h
        canvas.rect(x, y, cell_w, cell_h - 3 * mm)
        canvas.setFont(_font(), 8.5)
        canvas.drawCentredString(x + cell_w / 2, y + cell_h - 10 * mm, "СОГЛАСОВАНО")
        for field_index, (label, raw_value) in enumerate(zip(labels, values)):
            field_y = y + cell_h - (18 + field_index * 7.4) * mm
            value, missing = _field_text(raw_value)
            canvas.setFont(_font(), 6.5)
            canvas.setFillColor(colors.black)
            canvas.drawString(x + 3 * mm, field_y, label)
            canvas.setFillColor(colors.HexColor("#C00000") if missing else colors.black)
            canvas.drawString(x + 28 * mm, field_y, value[:32])
    canvas.setFillColor(colors.black)
    canvas.showPage()


def draw_familiarization_page(
    canvas: Canvas,
    sheet: PPRKSheet | None = None,
    *,
    page_number: int = 3,
    total_pages: int | None = None,
) -> None:
    """Draw the mandatory personnel familiarization register."""

    width, height = A4
    _frame(canvas, page_number, total_pages)
    canvas.setFont(_font(), 13)
    canvas.drawCentredString(width / 2, height - 20 * mm, "ЛИСТ РЕГИСТРАЦИИ ОЗНАКОМЛЕНИЯ")
    columns = (18 * mm, 63 * mm, 48 * mm, 31 * mm)
    headers = ("Дата", "Фамилия и инициалы", "Должность", "Подпись")
    x0 = 24 * mm
    y_top = height - 34 * mm
    row_h = 12 * mm
    canvas.setFont(_font(), 7)
    x = x0
    for header, column_width in zip(headers, columns):
        canvas.rect(x, y_top - row_h, column_width, row_h)
        canvas.drawCentredString(x + column_width / 2, y_top - 7.5 * mm, header)
        x += column_width
    for row in range(18):
        x = x0
        y = y_top - (row + 2) * row_h
        for column_width in columns:
            canvas.rect(x, y, column_width, row_h)
            x += column_width
    canvas.showPage()


def _draw_contents_page(
    canvas: Canvas,
    bundle: PPRKBundle,
    *,
    page_number: int = 4,
    total_pages: int | None = None,
    page_overrides: Mapping[str, int] | None = None,
) -> None:
    width, height = A4
    _frame(canvas, page_number, total_pages)
    canvas.setFont(_font(), 14)
    canvas.drawCentredString(width / 2, height - 20 * mm, "СОСТАВ ПРОЕКТА")
    x0 = 24 * mm
    y = height - 34 * mm
    widths = (12 * mm, 117 * mm, 31 * mm)
    headers = ("№", "Наименование", "Лист")
    canvas.setFont(_font(), 7)
    x = x0
    for header, column_width in zip(headers, widths):
        canvas.rect(x, y - 10 * mm, column_width, 10 * mm)
        canvas.drawCentredString(x + column_width / 2, y - 6.5 * mm, header)
        x += column_width
    y -= 10 * mm
    available_height = y - 18 * mm
    row_count = max(1, len(bundle.contents))
    row_h = min(9 * mm, available_height / row_count)
    if row_h < 4.2 * mm:
        raise ValueError("Состав проекта не помещается на обязательном листе A4")
    canvas.setFont(_font(), max(5.0, min(7.0, row_h / mm - 0.7)))
    for index, entry in enumerate(bundle.contents, start=1):
        x = x0
        number = (page_overrides or {}).get(entry.target_id, entry.number)
        values = (str(index), entry.title, number)
        for value, column_width in zip(values, widths):
            canvas.rect(x, y - row_h, column_width, row_h)
            canvas.drawString(x + 1.4 * mm, y - row_h * 0.68, str(value)[:92])
            x += column_width
        y -= row_h
    canvas.showPage()


def _paragraph_markup(text: str) -> str:
    escaped = escape(text)
    if text.strip().startswith(_PLACEHOLDER_PREFIX):
        cleaned = escaped.replace("⟦", "").replace("⟧", "")
        return f'<font color="#C00000">{cleaned}</font>'
    return escaped


def build_explanatory_note_story(
    bundle: PPRKBundle,
    *,
    font_name: str | None = None,
) -> list[object]:
    """Build Platypus flowables for every included explanatory-note part."""

    font = font_name or _font()
    title_style = ParagraphStyle(
        "PPRKNoteTitle",
        fontName=font,
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        spaceAfter=8 * mm,
    )
    heading_style = ParagraphStyle(
        "PPRKNoteHeading",
        fontName=font,
        fontSize=11,
        leading=14,
        spaceBefore=2 * mm,
        spaceAfter=3 * mm,
    )
    body_style = ParagraphStyle(
        "PPRKNoteBody",
        fontName=font,
        fontSize=8.5,
        leading=11.5,
        alignment=TA_JUSTIFY,
        spaceAfter=2.2 * mm,
    )
    story: list[object] = [Paragraph("ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", title_style)]
    note_parts = [part for part in bundle.parts if part.kind == "note"]
    for index, part in enumerate(note_parts):
        if index:
            story.append(PageBreak())
        story.append(_SectionHeading(part.part_id, escape(part.title), heading_style))
        paragraphs = [item.strip() for item in part.rendered_text.split("\n\n") if item.strip()]
        if not paragraphs:
            paragraphs = ["⟦НЕ ЗАПОЛНЕНО: section_text⟧"]
        for paragraph in paragraphs:
            story.append(Paragraph(_paragraph_markup(paragraph), body_style))
        story.append(Spacer(1, 2 * mm))
    return story


def _merge_pages(dest: Path, sources: Iterable[Path]) -> None:
    writer = PdfWriter()
    for source in sources:
        for page in PdfReader(str(source)).pages:
            writer.add_page(page)
    with dest.open("wb") as stream:
        writer.write(stream)


def render_pprk_text_report(
    path: str | Path,
    bundle: PPRKBundle,
    *,
    author: str = "",
) -> Path:
    """Render service sheets and the full bundle-driven explanatory note."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    service_ids = tuple(part.part_id for part in bundle.parts[:4])
    if service_ids != _SERVICE_ORDER:
        raise ValueError("Первые четыре части ППРк имеют неверный состав или порядок")

    front_path = path.with_suffix(".front.tmp.pdf")
    note_path = path.with_suffix(".note.tmp.pdf")

    def note_frame(canvas: Canvas, document) -> None:
        _frame(canvas, document.page + 4)

    document = _TrackingDocTemplate(
        str(note_path),
        pagesize=A4,
        leftMargin=25 * mm,
        rightMargin=12 * mm,
        topMargin=18 * mm,
        bottomMargin=20 * mm,
        title="ППРк — пояснительная записка",
        author=author or "",
        page_offset=4,
    )
    document.build(
        build_explanatory_note_story(bundle),
        onFirstPage=note_frame,
        onLaterPages=note_frame,
    )
    service_sheets = [bundle.part(part_id).sheets[0] for part_id in _SERVICE_ORDER]
    front_buffer = io.BytesIO()
    front = Canvas(front_buffer, pagesize=A4)
    draw_title_page(front, service_sheets[0], page_number=1)
    draw_approval_page(front, service_sheets[1], page_number=2)
    draw_familiarization_page(front, service_sheets[2], page_number=3)
    _draw_contents_page(
        front,
        bundle,
        page_number=4,
        page_overrides=document.section_pages,
    )
    front.save()
    front_buffer.seek(0)
    front_path.write_bytes(front_buffer.getvalue())
    try:
        _merge_pages(path, (front_path, note_path))
    finally:
        front_path.unlink(missing_ok=True)
        note_path.unlink(missing_ok=True)
    return path

