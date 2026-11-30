"""Shared calibrated source-plan viewport for PPRk graphical sheets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from reportlab.lib.utils import ImageReader

from .models import ProjectInput
from .pdf_workspace import render_page


Point = tuple[float, float]
Rect = tuple[float, float, float, float]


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
        from pypdf import PdfReader

        page = PdfReader(str(source)).pages[0]
        x0, y0, x1, y1 = project.plan_crop_box
        pixel_w = float(page.mediabox.width) * project.plan_render_scale * (x1 - x0)
        pixel_h = float(page.mediabox.height) * project.plan_render_scale * (y1 - y0)
        if pixel_w <= 0 or pixel_h <= 0:
            raise ValueError("Окно подложки плана должно иметь положительную площадь")
        scale = min(draw_w / pixel_w, draw_h / pixel_h)
        shown_w, shown_h = pixel_w * scale, pixel_h * scale
        image_left = left + (draw_w - shown_w) / 2
        image_bottom = bottom + (draw_h - shown_h) / 2

        def transform(point: Point) -> Point:
            px = project.plan_origin_x_px + point[0] / project.plan_m_per_pixel
            py = project.plan_origin_y_px - point[1] / project.plan_m_per_pixel
            return (
                image_left + px * scale,
                image_bottom + (pixel_h - py) * scale,
            )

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
            _scale_denominator(scale / project.plan_m_per_pixel),
        )

    min_x, min_y, max_x, max_y = world_bounds
    world_w, world_h = max_x - min_x, max_y - min_y
    if world_w <= 0 or world_h <= 0:
        raise ValueError("Инженерные границы планового листа должны иметь положительную площадь")
    scale = min(draw_w / world_w, draw_h / world_h)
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
