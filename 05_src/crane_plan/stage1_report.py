"""Compact calculation sheets for the accepted Stage 1 crane arrangement."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path
import re
from typing import Sequence

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A1, A2, A3, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from .calculation_models import RankedVariant, SearchOutcome, SearchStatus
from .engine.service import ENGINE_VERSION
from .engine.verification import VerificationCheck
from .models import CalculationInputMode, LogisticsZoneKind, ProjectInput, SOZRRestrictionClass
from .report import (
    NAVY,
    RED,
    _draw_polygon,
    _font,
    _joint_work_schedule_page,
    _plan_page,
    _section_page,
)


METADATA_FONT_SIZE = 7.0
SOZR_TABLE_FONT_SIZE = 7.0
RESEARCH_MODE_MARKER = "ИССЛЕДОВАТЕЛЬСКИЙ РЕЖИМ — ПРИОРИТЕТ МОДЕЛИ ОТКЛЮЧЁН"


@dataclass(frozen=True)
class Stage1ReportMetadata:
    """Immutable workflow evidence printed on every Stage 1 sheet."""

    search_status: SearchStatus
    catalog_digest: str
    catalog_version: str
    algorithm_version: str
    catalog_mode: str = "commercial"

    def __post_init__(self) -> None:
        if not isinstance(self.search_status, SearchStatus):
            raise TypeError("search_status must be SearchStatus")
        if len(self.catalog_digest) != 64 or any(char not in "0123456789abcdef" for char in self.catalog_digest.lower()):
            raise ValueError("catalog_digest must be a complete SHA-256 digest")
        if not self.catalog_version.strip() or not self.algorithm_version.strip():
            raise ValueError("catalog and algorithm versions are required")
        if self.catalog_mode not in {"commercial", "research"}:
            raise ValueError("catalog_mode is invalid")

    @classmethod
    def from_search_outcome(
        cls,
        outcome: SearchOutcome,
        *,
        catalog_digest: str,
        catalog_version: str,
        algorithm_version: str,
        catalog_mode: str = "commercial",
    ) -> "Stage1ReportMetadata":
        if not isinstance(outcome, SearchOutcome):
            raise TypeError("outcome must be SearchOutcome")
        return cls(outcome.status, catalog_digest, catalog_version, algorithm_version, catalog_mode)


def _metadata_lines(
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    metadata: Stage1ReportMetadata,
) -> tuple[str, ...]:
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
    algorithms = f"CranePlan Stage 1 {metadata.algorithm_version} / Engine {ENGINE_VERSION}"
    if sozr_versions:
        algorithms += " / " + ", ".join(sozr_versions)
    passed = sum(check.passed for check in protocol)
    passport_lines = tuple(
        f"Паспорт {index}: {identity}"
        for index, identity in enumerate(passport_sources, 1)
    ) or ("Паспорт каталога: идентификаторы конфигураций в протоколе",)
    research_lines = (
        (RESEARCH_MODE_MARKER,) if metadata.catalog_mode == "research" else ()
    )
    return (
        *research_lines,
        f"Вариант: {variant.candidate_id}; ранг {variant.rank}",
        f"Конфигурации каталога: {configurations}",
        f"Каталог: {metadata.catalog_version}; SHA-256 {metadata.catalog_digest}",
        *passport_lines,
        f"Алгоритм: {algorithms}",
        f"Статус поиска: {metadata.search_status.value}; Пройдено {passed} из {len(protocol)} проверок",
    )


def _draw_metadata(
    canvas: Canvas,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    metadata: Stage1ReportMetadata,
    *,
    section_position: bool = False,
    schedule_position: bool = False,
) -> None:
    font = _font()
    width, height = canvas._pagesize
    lines = _metadata_lines(variant, protocol, metadata)
    box_w = (158 if not section_position and not schedule_position else 190) * mm
    paragraphs, heights, box_h = _metadata_layout(lines, font, box_w)
    if schedule_position and box_h > 40 * mm:
        raise ValueError("Блок метаданных не помещается на листе совместной работы")
    if section_position and box_h > 80 * mm:
        raise ValueError("Блок метаданных не помещается на листе разреза")
    if not section_position and not schedule_position and box_h > height - 120 * mm:
        raise ValueError("Блок метаданных не помещается на листе плана")
    if schedule_position:
        x, y = 22 * mm, 7 * mm
    elif section_position:
        # The established section primitive reserves the upper-right corner
        # for its tie schedule and the lower-right corner for the title block.
        # This central blank band is measured clear of both.
        x, y = width - box_w - 25 * mm, height / 2 - box_h / 2
    else:
        x, y = width - box_w - 7 * mm, height - box_h - 5 * mm
    if x < 20 * mm or y < 5 * mm or x + box_w > width - 5 * mm or y + box_h > height - 5 * mm + 1e-6:
        raise ValueError("Блок метаданных выходит за границы расчётного листа")
    canvas.saveState()
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(colors.HexColor("#7F8C8D"))
    canvas.setLineWidth(0.35)
    canvas.rect(x, y, box_w, box_h, stroke=1, fill=1)
    cursor_y = y + box_h - 2 * mm
    for paragraph, paragraph_h in zip(paragraphs, heights):
        cursor_y -= paragraph_h
        paragraph.drawOn(canvas, x + 2 * mm, cursor_y)
        cursor_y -= 1.2 * mm
    canvas.restoreState()


def _metadata_layout(lines: Sequence[str], font: str, box_w: float):
    style = ParagraphStyle(
        "Stage1Metadata",
        fontName=font,
        fontSize=METADATA_FONT_SIZE,
        leading=8.5,
        wordWrap="CJK",
    )
    paragraphs = [Paragraph(escape(line), style) for line in lines]
    available_w = box_w - 4 * mm
    heights = [paragraph.wrap(available_w, 100 * mm)[1] for paragraph in paragraphs]
    box_h = 4 * mm + sum(heights) + (len(heights) - 1) * 1.2 * mm
    return paragraphs, heights, box_h


def _metadata_height(
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    metadata: Stage1ReportMetadata,
    box_w: float,
) -> float:
    return _metadata_layout(_metadata_lines(variant, protocol, metadata), _font(), box_w)[2]


def _route_color(slot: int):
    return (colors.HexColor("#0070C0"), colors.HexColor("#C05000"))[(slot - 1) % 2]


def _operation_base(operation_id: str) -> str | None:
    match = re.match(r"^(OP-W\d+-L\d+)(?:$|[-_:])", operation_id.upper())
    return match.group(1) if match else None


def _active_operation_ids(project: ProjectInput) -> set[str]:
    operations = set()
    for load_index, load in enumerate(project.loads):
        if not load.active:
            continue
        point_indices = [
            point_index for point_index, point in enumerate(project.work_points)
            if load_index in point.assigned_load_indices()
        ] or list(range(len(project.work_points)))
        for point_index in point_indices:
            operations.add(f"OP-W{point_index + 1}-L{load_index + 1}")
    return operations


def _canonical_assignment_slots(
    variant: RankedVariant,
    grouped_routes: dict[str, list[str]],
) -> dict[str, int]:
    """Map each explicit assignment key one-to-one to an actual route."""

    route_ids = {route_id for route_group in grouped_routes.values() for route_id in route_group}
    canonical: dict[str, int] = {}
    for assignment_id, slot in variant.candidate.operation_assignment_slots.items():
        if assignment_id in route_ids:
            route_id = assignment_id
        elif assignment_id in grouped_routes and len(grouped_routes[assignment_id]) == 1:
            route_id = grouped_routes[assignment_id][0]
        else:
            raise ValueError(
                f"Назначение {assignment_id}: ключ не соответствует проверенному маршруту "
                "или канонической операции"
            )
        if route_id in canonical:
            raise ValueError(f"Маршрут {route_id}: найдено более одного ручного назначения")
        canonical[route_id] = slot
    return canonical


def _route_slot(
    variant: RankedVariant,
    operation_id: str,
    explicit_slot: int | None,
) -> int:
    """Resolve one operation owner by reconciling every available evidence source."""

    claims: dict[str, set[int]] = {}
    crane_slots = set(range(1, len(variant.candidate.placements) + 1))
    base = _operation_base(operation_id)
    if explicit_slot is not None:
        if explicit_slot not in crane_slots:
            raise ValueError(f"Операция {operation_id}: неверный номер крана-владельца")
        claims["ручное назначение"] = {explicit_slot}
    suffix = re.search(r"(?:^|[-_])K([1-9]\d*)$", operation_id.upper())
    if suffix:
        slot = int(suffix.group(1))
        if slot not in crane_slots:
            raise ValueError(f"Операция {operation_id}: суффикс указывает на отсутствующий кран")
        claims["суффикс маршрута"] = {slot}
    sozr_owners = {
        slot for slot, placement in enumerate(variant.candidate.placements, 1)
        if placement.sozr_plan is not None
        and any(
            route.operation_id == operation_id
            or (base is not None and _operation_base(route.operation_id) == base)
            for route in placement.sozr_plan.critical_routes
        )
    }
    if sozr_owners:
        claims["план СОЗР"] = sozr_owners
    work_match = re.match(r"OP-W(\d+)-L\d+(?:$|-)", operation_id.upper())
    if work_match:
        work_index = int(work_match.group(1)) - 1
        work_owners = {
            slot for slot, placement in enumerate(variant.candidate.placements, 1)
            if work_index in placement.assigned_work_points
        }
        if work_owners:
            claims["рабочая точка"] = work_owners
    owners = set().union(*claims.values()) if claims else set()
    if len(owners) != 1:
        evidence = "; ".join(
            f"{source}={','.join(f'К{slot}' for slot in sorted(slots))}"
            for source, slots in claims.items()
        ) or "доказательства отсутствуют"
        raise ValueError(f"Операция {operation_id}: противоречивый или неоднозначный владелец ({evidence})")
    return next(iter(owners))


def _plan_overlay(
    project: ProjectInput,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    metadata: Stage1ReportMetadata,
    route_slots: dict[str, int],
):
    def draw(canvas: Canvas, transform, viewport) -> None:
        font = _font()
        width, height = canvas._pagesize
        canvas.saveState()

        for index, entrance in enumerate(project.site.entrances, 1):
            x, y = transform(entrance.point)
            canvas.setFillColor(colors.HexColor("#00A6C8"))
            canvas.setStrokeColor(colors.black)
            canvas.circle(x, y, 2.2 * mm, stroke=1, fill=1)
            canvas.setFont(font, 7)
            canvas.drawString(x + 3 * mm, y + 2 * mm, f"В{index}")
        for zone in variant.candidate.suggested_logistics_zones:
            stroke = (
                colors.HexColor("#E67E00")
                if zone.kind is LogisticsZoneKind.UNLOADING
                else colors.HexColor("#7A1FA2")
            )
            fill = (
                colors.HexColor("#FDEBD0")
                if zone.kind is LogisticsZoneKind.UNLOADING
                else colors.HexColor("#E8DAEF")
            )
            _draw_polygon(canvas, zone.polygon, transform, stroke, fill, 1.0)
            cx = sum(point[0] for point in zone.polygon) / len(zone.polygon)
            cy = sum(point[1] for point in zone.polygon) / len(zone.polygon)
            x, y = transform((cx, cy))
            canvas.setFillColor(stroke)
            canvas.setFont(font, 6)
            canvas.drawCentredString(x, y, f"{zone.id} — ПРЕДВАРИТЕЛЬНО")
        selected_ids = set(project.site.unloading_selection.selected_proposal_ids)
        for proposal in project.site.unloading_proposals:
            if proposal.id not in selected_ids:
                continue
            if proposal.access_corridor:
                _draw_polygon(
                    canvas, proposal.access_corridor, transform,
                    colors.HexColor("#00A6C8"), colors.HexColor("#D9F3F7"), 0.7,
                )
            _draw_polygon(
                canvas, proposal.vehicle_polygon, transform,
                colors.HexColor("#E67E00"), colors.HexColor("#FDEBD0"), 1.0,
            )
            cx = sum(point[0] for point in proposal.working_polygon) / len(proposal.working_polygon)
            cy = sum(point[1] for point in proposal.working_polygon) / len(proposal.working_polygon)
            x, y = transform((cx, cy))
            canvas.setFillColor(colors.HexColor("#9C5700"))
            canvas.setFont(font, 6)
            canvas.drawCentredString(x, y, proposal.id)

        # Verified operation routes are projected in the same world transform
        # as the crane axes and delivery points.
        for route in variant.candidate.routes:
            coordinates = [transform(waypoint.point) for waypoint in route.waypoints]
            if len(coordinates) < 2:
                continue
            color = _route_color(route_slots[route.operation_id])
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
        panel_w = 158 * mm
        metadata_h = _metadata_height(variant, protocol, metadata, 158 * mm)
        panel_top = height - metadata_h - 10 * mm
        panel_h = panel_top - panel_y
        if panel_h < 45 * mm:
            raise ValueError("Таблица СОЗР и метаданные не помещаются на расчётный лист")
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
        style = ParagraphStyle(
            "Stage1SOZRCell", fontName=font,
            fontSize=SOZR_TABLE_FONT_SIZE, leading=8.4,
        )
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
        canvas.setFont(font, 7)
        canvas.drawString(panel_x + 3 * mm, panel_y + 4 * mm, "Точки переносятся в координатную защиту только после наладки специалистом.")
        canvas.restoreState()
        _draw_metadata(canvas, variant, protocol, metadata)

    return draw


def _section_overlay(variant: RankedVariant, protocol: Sequence[VerificationCheck], metadata: Stage1ReportMetadata):
    def draw(canvas: Canvas) -> None:
        _draw_metadata(canvas, variant, protocol, metadata, section_position=True)

    return draw


def _schedule_overlay(variant: RankedVariant, protocol: Sequence[VerificationCheck], metadata: Stage1ReportMetadata):
    def draw(canvas: Canvas) -> None:
        _draw_metadata(canvas, variant, protocol, metadata, schedule_position=True)

    return draw


def _with_preliminary_banner(project: ProjectInput, overlay):
    def draw(canvas: Canvas, *args) -> None:
        overlay(canvas, *args)
        width, height = canvas._pagesize
        canvas.saveState()
        canvas.setFont(_font(), 8)
        canvas.setFillColor(RED)
        canvas.drawCentredString(width / 2, height - 7 * mm, "ПРЕДВАРИТЕЛЬНО — ЭТАП 1")
        canvas.drawCentredString(
            width / 2,
            height - 12 * mm,
            "ЛОГИСТИЧЕСКИЕ ЗОНЫ НЕ УЧАСТВОВАЛИ В ВЫБОРЕ КРАНА",
        )
        if not project.restricted_zones_confirmed:
            canvas.drawCentredString(
                width / 2,
                height - 17 * mm,
                "ЗАПРЕТНЫЕ И ОПАСНЫЕ ЗОНЫ НЕ ПОДТВЕРЖДЕНЫ",
            )
        canvas.restoreState()

    return draw


def _validate_release(
    project: ProjectInput,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
) -> dict[str, int]:
    candidate = variant.candidate
    logistics_deferred = any(
        check.code.startswith("STAGE2_LOGISTICS_REQUIRED")
        and check.passed
        and check.conditional
        and check.review_required
        for check in protocol
    )
    if not candidate.stage1_release_verified or candidate.status not in {"PASS", "PASS_WITH_CONDITIONS"}:
        raise ValueError("Выпуск расчётных листов возможен только для независимо проверенного варианта")
    if candidate.route_failures:
        raise ValueError("Выпуск расчётных листов заблокирован: имеются ошибки маршрута")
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
    route_ids = [route.operation_id for route in candidate.routes]
    if len(route_ids) != len(set(route_ids)):
        raise ValueError("Выпуск заблокирован: для операции найдено более одного проверенного маршрута")
    expected_operations = _active_operation_ids(project)
    minimal_mode = (
        project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
    )
    if not expected_operations:
        if minimal_mode:
            return {}
        raise ValueError("Выпуск заблокирован: в проекте отсутствуют активные операции")
    if not candidate.routes:
        if logistics_deferred:
            return {}
        raise ValueError("Выпуск расчётных листов заблокирован: отсутствуют проверенные маршруты")
    grouped_routes: dict[str, list[str]] = {}
    for route_id in route_ids:
        base = _operation_base(route_id)
        if base is None:
            raise ValueError(f"Маршрут {route_id} не связан с активной операцией OP-Wn-Lm")
        grouped_routes.setdefault(base, []).append(route_id)
    for operation_id in sorted(expected_operations):
        count = len(grouped_routes.get(operation_id, ()))
        if count > 1 or (count == 0 and not logistics_deferred):
            raise ValueError(
                f"Операция {operation_id}: требуется ровно один проверенный маршрут, найдено {count}"
            )
    unexpected = sorted(set(grouped_routes) - expected_operations)
    if unexpected:
        raise ValueError("Маршруты не соответствуют активным операциям: " + ", ".join(unexpected))
    assignment_slots = _canonical_assignment_slots(variant, grouped_routes)
    route_slots = {}
    for route in candidate.routes:
        if not any(alternative.accepted for alternative in route.alternatives):
            raise ValueError(f"Операция {route.operation_id}: отсутствует принятый проверенный маршрут")
        route_slots[route.operation_id] = _route_slot(
            variant,
            route.operation_id,
            assignment_slots.get(route.operation_id),
        )
    return route_slots


def generate_stage1_report(
    path: Path,
    project: ProjectInput,
    variant: RankedVariant,
    protocol: Sequence[VerificationCheck],
    *,
    metadata: Stage1ReportMetadata,
    stability_protocol=None,
    include_stability_sheet: bool = False,
) -> Path:
    """Generate the compact, calculation-only Stage 1 sheet set."""

    route_slots = _validate_release(project, variant, protocol)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.stem}.stage1.tmp.pdf")
    if temporary.exists():
        temporary.unlink()
    stability_result = None
    if include_stability_sheet and stability_protocol is not None:
        from .calculation_package import ranked_variant_fingerprint, stage1_engineering_sha256
        from .stability.reporting import select_current_stability_result

        stability_result = select_current_stability_result(
            stability_protocol,
            variant.candidate_id,
            stage1_sha256=stage1_engineering_sha256(project, metadata.catalog_digest),
            catalog_digest=metadata.catalog_digest,
            variant_fingerprint=ranked_variant_fingerprint(variant),
        )
    base_sheet_count = 2 if len(variant.candidate.placements) == 1 else 3
    total_sheet_count = base_sheet_count + (1 if stability_result is not None else 0)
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
            overlay_drawer=_with_preliminary_banner(
                project, _plan_overlay(project, variant, protocol, metadata, route_slots),
            ),
            variant_label=variant.candidate_id,
            variant_rank=variant.rank,
            total_sheets=total_sheet_count,
            draw_pprk_stamp=False,
        )
        canvas.setPageSize(landscape(A3))
        _section_page(
            canvas,
            project,
            variant.candidate,
            "2",
            overlay_drawer=_with_preliminary_banner(
                project, _section_overlay(variant, protocol, metadata),
            ),
            variant_label=variant.candidate_id,
            variant_rank=variant.rank,
            total_sheets=total_sheet_count,
            draw_pprk_stamp=False,
        )
        if len(variant.candidate.placements) == 2:
            canvas.setPageSize(landscape(A3))
            _joint_work_schedule_page(
                canvas,
                project,
                variant.candidate,
                variant.candidate_id,
                3,
                overlay_drawer=_with_preliminary_banner(
                    project, _schedule_overlay(variant, protocol, metadata),
                ),
                verified_stage_labels=variant.candidate.joint_plan.schedule_stages,
                variant_label=variant.candidate_id,
                variant_rank=variant.rank,
                total_sheets=total_sheet_count,
                draw_pprk_stamp=False,
                operation_owners=route_slots,
            )
        canvas.save()
        if stability_result is not None:
            from .stability.reporting import append_stability_sheet

            append_stability_sheet(temporary, stability_protocol, stability_result)
        expected = total_sheet_count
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

