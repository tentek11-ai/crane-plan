"""Planning and rendering of bundle-driven calculated PPRk sheets.

The module selects paper formats and delegates engineering graphics to the
existing report/SOZR drawing primitives.  It never recalculates crane geometry.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from math import inf
from typing import TYPE_CHECKING

from reportlab.lib import colors
from reportlab.lib.pagesizes import A1, A2, A3, landscape
from reportlab.lib.units import mm

from .models import ProjectInput, ScenarioResult
from .pprk_composer import PPRKBundle

if TYPE_CHECKING:
    from reportlab.pdfgen.canvas import Canvas
    from .pprk_context import PPRKContext


@dataclass(frozen=True)
class SheetFormat:
    name: str
    page_size: tuple[float, float]
    usable_width_mm: float
    usable_height_mm: float


@dataclass(frozen=True)
class CalculatedSheetPlan:
    sheet_id: str
    source_sheet_id: str
    title: str
    render_kind: str
    designation: str
    stage: str
    sheet_format: SheetFormat
    crane_index: int | None = None


@dataclass(frozen=True)
class CalculatedSheetRenderContext:
    project: ProjectInput
    scenario: ScenarioResult
    pprk_context: "PPRKContext | None" = None


_FORMATS = (
    SheetFormat("A3", landscape(A3), 385.0, 247.0),
    SheetFormat("A2", landscape(A2), 559.0, 370.0),
    SheetFormat("A1", landscape(A1), 806.0, 544.0),
)


def choose_sheet_format(
    bounds: tuple[float, float, float, float],
    min_text_mm: float,
) -> SheetFormat:
    """Return the smallest landscape ISO sheet fitting plotted mm extents.

    ``bounds`` are already-scaled drawing extents in millimetres.  The caller
    controls engineering scale; this function protects the reserved frame and
    a readable text height of at least 1.8 mm.
    """

    if min_text_mm < 1.8:
        raise ValueError("Минимальная высота текста на графическом листе — 1,8 мм")
    min_x, min_y, max_x, max_y = (float(value) for value in bounds)
    width = max_x - min_x
    height = max_y - min_y
    if width <= 0 or height <= 0:
        raise ValueError("Границы графического листа должны иметь положительную площадь")
    for candidate in _FORMATS:
        if width <= candidate.usable_width_mm and height <= candidate.usable_height_mm:
            return candidate
    raise ValueError("Расчётная схема не помещается на A1 при принятом масштабе")


def _world_bounds(project: ProjectInput, scenario: ScenarioResult) -> tuple[float, float, float, float]:
    points: list[tuple[float, float]] = []
    for polygon in (
        project.site.boundary,
        project.site.building,
        project.site.unloading_zone,
        *project.site.storage_zones,
    ):
        points.extend(polygon or ())
    for placement in scenario.placements:
        radius = placement.jib_length_m or placement.max_radius_m
        points.extend(((placement.x - radius, placement.y - radius), (placement.x + radius, placement.y + radius)))
    if not points:
        return (0.0, 0.0, 100.0, 60.0)
    return (
        min(point[0] for point in points),
        min(point[1] for point in points),
        max(point[0] for point in points),
        max(point[1] for point in points),
    )


def _format_for_kind(kind: str, project: ProjectInput, scenario: ScenarioResult) -> SheetFormat:
    if kind in {"site_plan", "sozr", "route_plan", "joint_work_plan"}:
        min_x, min_y, max_x, max_y = _world_bounds(project, scenario)
        # Default graphical scale 1:200: one metre occupies five millimetres.
        required = (0.0, 0.0, max(1.0, (max_x - min_x) * 5.0), max(1.0, (max_y - min_y) * 5.0))
        return choose_sheet_format(required, 2.5)
    if kind == "vertical_section":
        height_m = max(project.parapet_m - project.pit_bottom_m, 1.0)
        required = (0.0, 0.0, 500.0, max(180.0, height_m * 5.0))
        return choose_sheet_format(required, 2.5)
    return _FORMATS[0]


def _different_zero_stages(project: ProjectInput, scenario: ScenarioResult) -> bool:
    if not (project.pit_bottom_m < 0 < project.parapet_m):
        return False
    levels = [point.level_m for point in project.work_points]
    split_points = any(level <= 0 for level in levels) and any(level > 0 for level in levels)
    ties = any(placement.tie_in_levels_m for placement in scenario.placements)
    return split_points or ties


_RENDER_KINDS = {
    "SITE_PLAN": "site_plan",
    "SOZR_PLAN": "sozr",
    "VERTICAL_SECTION": "vertical_section",
    "ROUTE_PLAN": "route_plan",
    "JOINT_WORK_PLAN": "joint_work_plan",
    "JOINT_WORK_SCHEDULE": "joint_work_schedule",
    "LOAD_SCHEDULE": "load_schedule",
}


def plan_calculated_sheets(
    bundle: PPRKBundle,
    project: ProjectInput,
    scenario: ScenarioResult,
) -> tuple[CalculatedSheetPlan, ...]:
    """Expand graphical bundle references into deterministic physical sheets."""

    result: list[CalculatedSheetPlan] = []
    split_stages = _different_zero_stages(project, scenario)
    for part in bundle.parts:
        if part.kind != "graphical":
            continue
        source = part.sheets[0]
        reference = source.sheet_id.removeprefix("drawing.")
        render_kind = _RENDER_KINDS.get(reference)
        if render_kind is None:
            continue
        expansions: list[tuple[str, int | None]]
        if render_kind in {"site_plan", "vertical_section"} and split_stages:
            expansions = [("below_zero", None), ("above_zero", None)]
        elif render_kind in {"sozr", "route_plan"}:
            available = [index for index, placement in enumerate(scenario.placements) if placement.sozr_plan is not None]
            expansions = [("all", index) for index in available] or [("all", None)]
        else:
            expansions = [("all", None)]
        for expansion_index, (stage, crane_index) in enumerate(expansions, 1):
            suffix = f".{expansion_index}" if len(expansions) > 1 else ""
            stage_title = {
                "below_zero": "ниже 0,000",
                "above_zero": "выше 0,000",
                "all": "",
            }[stage]
            title = part.title if not stage_title else f"{part.title} — {stage_title}"
            result.append(
                CalculatedSheetPlan(
                    sheet_id=f"{source.sheet_id}{suffix}",
                    source_sheet_id=source.sheet_id,
                    title=title,
                    render_kind=render_kind,
                    designation=f"{source.designation}{suffix}",
                    stage=stage,
                    sheet_format=_format_for_kind(render_kind, project, scenario),
                    crane_index=crane_index,
                )
            )
    return tuple(result)


def calculated_sheet_page_map(
    plans: tuple[CalculatedSheetPlan, ...],
    start_page: int,
) -> dict[str, int]:
    """Return actual page starts for stable graphical bundle targets."""

    result: dict[str, int] = {}
    for offset, plan in enumerate(plans):
        result.setdefault(plan.source_sheet_id, start_page + offset)
        result[plan.sheet_id] = start_page + offset
    return result


def _scenario_for_stage(
    context: CalculatedSheetRenderContext,
    stage: str,
) -> ScenarioResult:
    if stage == "all":
        return context.scenario
    scenario = deepcopy(context.scenario)
    above = stage == "above_zero"
    for placement in scenario.placements:
        placement.assigned_work_points = [
            index
            for index in placement.assigned_work_points
            if 0 <= index < len(context.project.work_points)
            and ((context.project.work_points[index].level_m > 0) == above)
        ]
        if not above:
            placement.tie_in_levels_m = []
            placement.tie_in_stage_sections = []
            placement.tie_nearest_floors = []
            if placement.max_free_standing_height_m:
                placement.accepted_crane_height_m = min(
                    placement.accepted_crane_height_m or inf,
                    placement.max_free_standing_height_m,
                )
    return scenario


def _draw_load_schedule(canvas: "Canvas", plan: CalculatedSheetPlan, context: CalculatedSheetRenderContext) -> None:
    from .report import _font, _sheet_frame, _canvas_table

    project = context.project
    font = _font()
    width, height = canvas._pagesize
    canvas.saveState()
    canvas.setFillColor(colors.HexColor("#17365D"))
    canvas.setFont(font, 14)
    canvas.drawString(22 * mm, height - 14 * mm, "ГРУЗОВАЯ ВЕДОМОСТЬ И РАСЧЁТНЫЕ МАССЫ")
    rows = [["№", "Груз", "Груз, кг", "Оснастка, кг", "Итого, кг", "Габарит, м", "Подъёмов"]]
    for index, load in enumerate((item for item in project.loads if item.active), 1):
        rows.append([
            str(index),
            load.name,
            f"{load.load_kg:g}",
            f"{load.rigging_kg:g}",
            f"{load.total_kg:g}",
            f"{load.length_m:g}×{load.width_m:g}×{load.height_m:g}",
            str(load.lifts),
        ])
    _canvas_table(canvas, rows, 22 * mm, height - 23 * mm, [12 * mm, 80 * mm, 25 * mm, 27 * mm, 25 * mm, 42 * mm, 20 * mm], font, 7)
    _sheet_frame(canvas, project, "Грузовая ведомость", plan.designation)
    canvas.restoreState()
    canvas.showPage()


def draw_calculated_sheet(
    canvas: "Canvas",
    sheet: CalculatedSheetPlan,
    context: CalculatedSheetRenderContext,
) -> None:
    """Draw one planned sheet by delegating to the established primitives."""

    from . import report
    from .sozr_report import draw_sozr_sheet

    canvas.setPageSize(sheet.sheet_format.page_size)
    scenario = _scenario_for_stage(context, sheet.stage)
    stage_label = {
        "below_zero": "НИЖЕ 0,000",
        "above_zero": "ВЫШЕ 0,000",
        "all": "",
    }[sheet.stage]
    if sheet.render_kind == "site_plan":
        report._plan_page(canvas, context.project, scenario, sheet.designation, stage_label=stage_label)
    elif sheet.render_kind == "vertical_section":
        report._section_page(canvas, context.project, scenario, sheet.designation, stage_label=stage_label)
    elif sheet.render_kind in {"sozr", "route_plan"}:
        index = sheet.crane_index if sheet.crane_index is not None else 0
        if not (0 <= index < len(scenario.placements)) or scenario.placements[index].sozr_plan is None:
            raise ValueError(f"Для листа {sheet.sheet_id} отсутствуют подтвержденные данные СОЗР")
        placement = scenario.placements[index]
        title_prefix = "МАРШРУТЫ ПОДАЧИ И СОЗР" if sheet.render_kind == "route_plan" else "СОЗР"
        draw_sozr_sheet(
            canvas,
            context.project,
            placement,
            placement.sozr_plan,
            sheet.designation,
            title_prefix=title_prefix,
        )
    elif sheet.render_kind == "joint_work_plan":
        report._coordination_page(canvas, context.project, scenario, 1, sheet.designation)
    elif sheet.render_kind == "joint_work_schedule":
        if scenario.joint_plan is None:
            raise ValueError("График совместной работы требует подтвержденный план двух кранов")
        report._joint_work_schedule_page(canvas, context.project, scenario, 1, sheet.designation)
    elif sheet.render_kind == "load_schedule":
        _draw_load_schedule(canvas, sheet, context)
    else:
        raise ValueError(f"Неизвестный тип расчётного листа: {sheet.render_kind}")
