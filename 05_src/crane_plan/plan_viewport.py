"""Shared calibrated source-plan viewport for PPRk graphical sheets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from reportlab.lib.utils import ImageReader

from .models import ProjectInput
from .pdf_workspace import render_page, rendered_crop_size


Point = tuple[float, float]
Rect = tuple[float, float, float, float]
NOMINAL_POINTS_PER_METRE = 5.0 * 72.0 / 25.4


@dataclass(frozen=True)
class PlanViewport:
    """One world-to-paper transform and its optional source-plan image."""

    transform: Callable[[Point], Point]
    drawing_rect: Rect
    background_rect: Rect | None
    background_image: Callable[[], object] | None
    actual_scale_denominator: float

    def point(self, point: Point) -> Point:
        return self.transform(point)

    def draw_background(self, canvas) -> None:
        if self.background_rect is None or self.background_image is None:
            return
        canvas.drawImage(
            ImageReader(self.background_image()),
            *self.background_rect,
            preserveAspectRatio=True,
            mask="auto",
        )


def _scale_denominator(points_per_metre: float) -> float:
    if points_per_metre <= 0:
        raise ValueError("Масштаб планового листа должен быть положительным")
    millimetres_per_metre = points_per_metre * 25.4 / 72.0
    return 1000.0 / millimetres_per_metre


def calibrated_plan_world_bounds(project: ProjectInput) -> tuple[float, float, float, float] | None:
    """Return the displayed source-plan crop in calibrated world metres."""
    source = Path(project.source_plan_pdf) if project.source_plan_pdf else None
    if not (source and source.is_file() and project.plan_m_per_pixel > 0):
        return None
    pixel_w, pixel_h = rendered_crop_size(
        source, 0, project.plan_render_scale, project.plan_crop_box
    )
    return (
        -project.plan_origin_x_px * project.plan_m_per_pixel,
        (project.plan_origin_y_px - pixel_h) * project.plan_m_per_pixel,
        (pixel_w - project.plan_origin_x_px) * project.plan_m_per_pixel,
        project.plan_origin_y_px * project.plan_m_per_pixel,
    )


def combined_plan_world_bounds(
    project: ProjectInput,
    engineering_bounds: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    source_bounds = calibrated_plan_world_bounds(project)
    if source_bounds is None:
        return engineering_bounds
    return (
        min(source_bounds[0], engineering_bounds[0]),
        min(source_bounds[1], engineering_bounds[1]),
        max(source_bounds[2], engineering_bounds[2]),
        max(source_bounds[3], engineering_bounds[3]),
    )


def build_plan_viewport(
    project: ProjectInput,
    page_size: tuple[float, float],
    drawing_rect: Rect,
    world_bounds: tuple[float, float, float, float],
) -> PlanViewport:
    """Fit a calibrated underlay or engineering bounds into ``drawing_rect``."""

    del page_size  # The caller owns the sheet; the destination rect is authoritative.
    left, bottom, draw_w, draw_h = drawing_rect
    if draw_w <= 0 or draw_h <= 0:
        raise ValueError("Рабочее поле планового листа должно иметь положительную площадь")

    source = Path(project.source_plan_pdf) if project.source_plan_pdf else None
    calibrated = bool(
        source and source.is_file() and project.plan_m_per_pixel > 0
    )
    if calibrated:
        pixel_w, pixel_h = rendered_crop_size(source, 0, project.plan_render_scale, project.plan_crop_box)
        if pixel_w <= 0 or pixel_h <= 0:
            raise ValueError("Окно подложки плана должно иметь положительную площадь")

        source_min_x, source_min_y, source_max_x, source_max_y = calibrated_plan_world_bounds(project)
        union_min_x, union_min_y, union_max_x, union_max_y = combined_plan_world_bounds(project, world_bounds)
        union_w = union_max_x - union_min_x
        union_h = union_max_y - union_min_y
        if union_w <= 0 or union_h <= 0:
            raise ValueError("Инженерные границы планового листа должны иметь положительную площадь")
        points_per_metre = min(
            NOMINAL_POINTS_PER_METRE,
            draw_w / union_w,
            draw_h / union_h,
        )
        shown_union_w = union_w * points_per_metre
        shown_union_h = union_h * points_per_metre
        plot_left = left + (draw_w - shown_union_w) / 2
        plot_bottom = bottom + (draw_h - shown_union_h) / 2

        def transform(point: Point) -> Point:
            return (
                plot_left + (point[0] - union_min_x) * points_per_metre,
                plot_bottom + (point[1] - union_min_y) * points_per_metre,
            )

        image_left, image_bottom = transform((source_min_x, source_min_y))
        shown_w = (source_max_x - source_min_x) * points_per_metre
        shown_h = (source_max_y - source_min_y) * points_per_metre

        return PlanViewport(
            transform,
            drawing_rect,
            (image_left, image_bottom, shown_w, shown_h),
            lambda: render_page(
                source,
                0,
                project.plan_render_scale,
                project.plan_crop_box,
                project.plan_background_intensity,
            ),
            _scale_denominator(points_per_metre),
        )

    min_x, min_y, max_x, max_y = world_bounds
    world_w, world_h = max_x - min_x, max_y - min_y
    if world_w <= 0 or world_h <= 0:
        raise ValueError("Инженерные границы планового листа должны иметь положительную площадь")
    scale = min(NOMINAL_POINTS_PER_METRE, draw_w / world_w, draw_h / world_h)
    shown_w, shown_h = world_w * scale, world_h * scale
    plot_left = left + (draw_w - shown_w) / 2
    plot_bottom = bottom + (draw_h - shown_h) / 2

    def transform(point: Point) -> Point:
        return (
            plot_left + (point[0] - min_x) * scale,
            plot_bottom + (point[1] - min_y) * scale,
        )

    return PlanViewport(
        transform,
        drawing_rect,
        None,
        None,
        _scale_denominator(scale),
    )
