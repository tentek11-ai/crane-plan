"""Compact calculation sheets for the accepted Stage 1 crane arrangement."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A1, A2, A3, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from .calculation_models import RankedVariant
from .engine.service import ENGINE_VERSION
from .engine.verification import VerificationCheck
from .models import ProjectInput, SOZRRestrictionClass
from .report import (
    NAVY,
    RED,
    _draw_polygon,
    _font,
    _joint_work_schedule_page,
    _plan_page,
    _section_page,
)


def _search_status(variant: RankedVariant) -> str:
    tokens = [
        variant.candidate.status,
        *variant.candidate.reasons,
        *variant.candidate.warnings,
        *variant.candidate.selection_audit,
    ]
    for status in ("TIME_LIMITED", "CANCELLED", "NO_FEASIBLE"):
        if any(status in str(token) for token in tokens):
            return status
    return "COMPLETE"


def _metadata_lines(variant: RankedVariant, protocol: Sequence[VerificationCheck]) -> tuple[str, ...]:
    configurations = ", ".join(placement.crane_id for placement in variant.candidate.placements)
    passport_sources = []
    for check in protocol:
        for source in check.sources:
            if getattr(source.kind, "value", source.kind) == "PASSPORT" and source.sha256:
                identity = f"{source.document_id}; SHA-256 {source.sha256}"
                if identity not in passport_sources:
                    passport_sources.append(identity)
    sozr_versions = sorted({
        placement.sozr_plan.algorithm_version
        for placement in variant.candidate.placements
        if placement.sozr_plan is not None
    })
    algorithms = f"CranePlan Stage 1 / Engine {ENGINE_VERSION}"
    if sozr_versions:
        algorithms += " / " + ", ".join(sozr_versions)
    passed = sum(check.passed for check in protocol)
    passport_lines = tuple(
        f"Паспорт {index}: {identity}"
        for index, identity in enumerate(passport_sources, 1)
    ) or ("Паспорт каталога: идентификаторы конфигураций в протоколе",)
    return (
        f"Вариант: {variant.candidate_id}; ранг {variant.rank}",
        f"Конфигурации каталога: {configurations}",
        *passport_lines,
        f"Алгоритм: {algorithms}",
        f"Статус поиска: {_search_status(variant)}; Пройдено {passed} из {len(protocol)} проверок",
    )


def _draw_metadata(
    canvas: Canvas,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    *,
    section_position: bool = False,
    schedule_position: bool = False,
) -> None:
    font = _font()
    width, height = canvas._pagesize
    lines = _metadata_lines(variant, protocol)
    box_w, box_h = 154 * mm, (4.2 + 3.8 * len(lines)) * mm
    if schedule_position:
        x, y = 22 * mm, 20 * mm
    elif section_position:
        # The established section primitive reserves the upper-right corner
        # for its tie schedule and the lower-right corner for the title block.
        # This central blank band is measured clear of both.
        x, y = width - box_w - 25 * mm, height / 2 - box_h / 2
    else:
        x, y = width - box_w - 7 * mm, height - box_h - 5 * mm
    canvas.saveState()
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(colors.HexColor("#7F8C8D"))
    canvas.setLineWidth(0.35)
    canvas.rect(x, y, box_w, box_h, stroke=1, fill=1)
    canvas.setFillColor(colors.black)
    canvas.setFont(font, 5.0)
    for index, line in enumerate(lines):
        canvas.drawString(x + 2 * mm, y + box_h - (3.8 + index * 3.8) * mm, line)
    canvas.restoreState()


def _route_color(slot: int):
    return (colors.HexColor("#0070C0"), colors.HexColor("#C05000"))[(slot - 1) % 2]


def _route_slot(variant: RankedVariant, operation_id: str) -> int:
    explicit = variant.candidate.operation_assignment_slots.get(operation_id)
    if explicit in (1, 2):
        return explicit
    for slot in (1, 2):
        if operation_id.upper().endswith(f"K{slot}"):
            return slot
    return 1


def _plan_overlay(variant: RankedVariant, protocol: Sequence[VerificationCheck]):
    def draw(canvas: Canvas, transform, viewport) -> None:
        font = _font()
        width, height = canvas._pagesize
        canvas.saveState()

        # Verified operation routes are projected in the same world transform
        # as the crane axes and delivery points.
        for route in variant.candidate.routes:
            coordinates = [transform(waypoint.point) for waypoint in route.waypoints]
            if len(coordinates) < 2:
                continue
            color = _route_color(_route_slot(variant, route.operation_id))
            canvas.setStrokeColor(color)
            canvas.setLineWidth(1.8)
            for start, end in zip(coordinates, coordinates[1:]):
                canvas.line(*start, *end)
            middle = coordinates[len(coordinates) // 2]
            canvas.setFillColor(color)
            canvas.setFont(font, 5.8)
            canvas.drawString(middle[0] + 2 * mm, middle[1] + 2 * mm, f"Маршрут {route.operation_id}")

        # The restriction contours are painted over the full working-radius
        # circle, making the graphic subtraction visible rather than merely
        # describing it in prose.
        all_points = []
        for slot, placement in enumerate(variant.candidate.placements, 1):
            x, y = transform((placement.x, placement.y))
            canvas.setStrokeColor(_route_color(slot))
            canvas.setLineWidth(0.6)
            canvas.line(x - 3 * mm, y, x + 3 * mm, y)
            canvas.line(x, y - 3 * mm, x, y + 3 * mm)
            canvas.setFillColor(_route_color(slot))
            canvas.setFont(font, 6)
            canvas.drawString(x + 3 * mm, y - 4 * mm, f"Ось К{slot}")
            plan = placement.sozr_plan
            if plan is None:
                continue
            for contour in (*plan.permanent_contours, *plan.conditional_contours):
                fill = colors.HexColor("#F4CCCC") if contour.restriction_class is SOZRRestrictionClass.PERMANENT else colors.HexColor("#FCE5CD")
                stroke = RED if contour.restriction_class is SOZRRestrictionClass.PERMANENT else colors.HexColor("#E67E00")
                _draw_polygon(canvas, contour.points, transform, stroke, fill, 1.1)
            for point in plan.points:
                px, py = transform((point.x, point.y))
                canvas.setFillColor(colors.white)
                canvas.setStrokeColor(colors.black)
                canvas.circle(px, py, 1.8 * mm, stroke=1, fill=1)
                canvas.setFillColor(colors.black)
                canvas.setFont(font, 5.8)
                canvas.drawString(px + 2 * mm, py + 1 * mm, point.label)
                all_points.append(point)

        # Dedicated white side panel prevents the restriction table from
        # obscuring the plan geometry.
        panel_x, panel_y = width - 165 * mm, 62 * mm
        panel_w, panel_h = 158 * mm, height - 102 * mm
        canvas.setFillColor(colors.white)
        canvas.setStrokeColor(colors.black)
        canvas.rect(panel_x, panel_y, panel_w, panel_h, stroke=1, fill=1)
        canvas.setFillColor(NAVY)
        canvas.setFont(font, 8)
        canvas.drawString(panel_x + 3 * mm, panel_y + panel_h - 7 * mm, "ТОЧКИ ОГРАНИЧЕНИЯ СОЗР")
        rows = [["Точка", "X, м", "Y, м", "R, м", "H, м", "Условие"]]
        rows.extend([
            [point.label, f"{point.x:.2f}", f"{point.y:.2f}", f"{point.radius_m:.2f}", f"{point.zone_height_m:.2f}", point.condition]
            for point in all_points
        ])
        style = ParagraphStyle("Stage1SOZRCell", fontName=font, fontSize=5.2, leading=6.2)
        table = Table(
            [[Paragraph(str(value), style) for value in row] for row in rows],
            colWidths=[18 * mm, 18 * mm, 18 * mm, 18 * mm, 18 * mm, 62 * mm],
            repeatRows=1,
        )
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.35, colors.black),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8E8")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        _, table_h = table.wrap(152 * mm, panel_h - 15 * mm)
        if table_h > panel_h - 18 * mm:
            raise ValueError("Таблица точек СОЗР не помещается на расчётный лист")
        table.drawOn(canvas, panel_x + 3 * mm, panel_y + panel_h - 11 * mm - table_h)
        canvas.setFillColor(RED)
        canvas.setFont(font, 5.5)
        canvas.drawString(panel_x + 3 * mm, panel_y + 4 * mm, "Точки переносятся в координатную защиту только после наладки специалистом.")
        canvas.restoreState()
        _draw_metadata(canvas, variant, protocol)

    return draw


def _section_overlay(variant: RankedVariant, protocol: Sequence[VerificationCheck]):
    def draw(canvas: Canvas) -> None:
        _draw_metadata(canvas, variant, protocol, section_position=True)

    return draw


def _schedule_overlay(variant: RankedVariant, protocol: Sequence[VerificationCheck]):
    def draw(canvas: Canvas) -> None:
        _draw_metadata(canvas, variant, protocol, schedule_position=True)
        canvas.saveState()
        canvas.setFillColor(colors.black)
        canvas.setFont(_font(), 6)
        canvas.drawString(22 * mm, canvas._pagesize[1] - 25 * mm, "Подтверждённые стадии включены в таблицу и схемы этапов")
        canvas.restoreState()

    return draw


def _validate_release(variant: RankedVariant, protocol: Sequence[VerificationCheck]) -> None:
    candidate = variant.candidate
    if not candidate.stage1_release_verified or candidate.status not in {"PASS", "PASS_WITH_CONDITIONS"}:
        raise ValueError("Выпуск расчётных листов возможен только для независимо проверенного варианта")
    if candidate.route_failures:
        raise ValueError("Выпуск расчётных листов заблокирован: имеются ошибки маршрута")
    if not candidate.routes:
        raise ValueError("Выпуск расчётных листов заблокирован: отсутствуют проверенные маршруты")
    if not protocol or any(not check.passed for check in protocol):
        raise ValueError("Выпуск расчётных листов заблокирован: протокол проверки не пройден")
    if len(candidate.placements) not in (1, 2):
        raise ValueError("Расчётный лист поддерживает один или два крана")
    if len(candidate.placements) == 2 and candidate.joint_plan is None:
        raise ValueError("Для двух кранов отсутствует подтверждённый график совместной работы")
    if len(candidate.placements) == 2:
        stages = candidate.joint_plan.schedule_stages
        if len(stages) != 4 or any(not str(stage).strip() for stage in stages):
            raise ValueError("Подтверждённый график совместной работы должен содержать четыре стадии")


def generate_stage1_report(
    path: Path,
    project: ProjectInput,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
) -> Path:
    """Generate the compact, calculation-only Stage 1 sheet set."""

    _validate_release(variant, protocol)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.stem}.stage1.tmp.pdf")
    if temporary.exists():
        temporary.unlink()
    plan_points = sum(len(item.sozr_plan.points) for item in variant.candidate.placements if item.sozr_plan)
    plan_size = landscape(A1 if plan_points > 24 else A2)
    try:
        canvas = Canvas(str(temporary), pagesize=plan_size, pageCompression=1)
        _plan_page(
            canvas,
            project,
            variant.candidate,
            "1",
            right_panel_width=170 * mm,
            overlay_drawer=_plan_overlay(variant, protocol),
        )
        canvas.setPageSize(landscape(A3))
        _section_page(
            canvas,
            project,
            variant.candidate,
            "2",
            overlay_drawer=_section_overlay(variant, protocol),
        )
        if len(variant.candidate.placements) == 2:
            canvas.setPageSize(landscape(A3))
            _joint_work_schedule_page(
                canvas,
                project,
                variant.candidate,
                variant.candidate_id,
                3,
                overlay_drawer=_schedule_overlay(variant, protocol),
                verified_stage_labels=variant.candidate.joint_plan.schedule_stages,
            )
        canvas.save()
        expected = 2 if len(variant.candidate.placements) == 1 else 3
        generated = PdfReader(str(temporary))
        if len(generated.pages) != expected:
            raise ValueError(f"Ожидалось {expected} расчётных листа, сформировано {len(generated.pages)}")
        if any(not (page.extract_text() or "").strip() for page in generated.pages):
            raise ValueError("Расчётный комплект содержит пустой лист")
        temporary.replace(target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target

