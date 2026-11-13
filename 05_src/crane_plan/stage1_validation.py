"""Engineering readiness checks, independent of PPRk release completeness.

Source evidence is checked structurally against the supplied snapshot. Loading
documents, verifying their hashes and constructing that snapshot belong to the
caller; this boundary performs no filesystem or network operations.
"""

from __future__ import annotations

import math
from numbers import Real

from .calculation_models import CatalogBundle, Stage1Issue
from .engine.domain import SourceKind, SourceLocator
from .geometry import EPS, distance_to_polygon, section_contour_height
from .models import AreaCoverageRequirement, CalculationInputMode, ProjectInput, UnloadingMode


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _finite_number(value: object) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _source_complete(source: SourceLocator, kind: SourceKind) -> bool:
    return source.kind == kind and all(
        _nonblank(value) for value in (source.document_id, source.locator, source.sha256)
    )


def build_standard_area_requirement(project: ProjectInput) -> AreaCoverageRequirement:
    if project.calculation_input_mode is not CalculationInputMode.STANDARD_AREA:
        raise ValueError("Стандартный площадной расчёт не включён")
    if not project.standard_area_case.enabled:
        raise ValueError("Стандартный расчётный случай отключён")
    reference_height = project.parapet_m - project.pit_bottom_m
    return AreaCoverageRequirement(
        id="standard-building-area",
        polygon=tuple(project.site.building),
        level_m=reference_height + project.standard_area_case.hook_allowance_m,
        total_kg=project.standard_area_case.total_kg,
        source_version=project.standard_area_case.version,
    )


def validate_stage1_inputs(project: ProjectInput, catalog: CatalogBundle) -> tuple[Stage1Issue, ...]:
    """Return every readiness blocker in stable object/code/message order."""
    issues: list[Stage1Issue] = []

    for kind, source, scale in (
        ("plan", project.source_plan_pdf, project.plan_m_per_pixel),
        ("section", project.source_section_pdf, project.section_m_per_pixel),
    ):
        if not _nonblank(source) or not _finite_number(scale) or scale <= 0:
            issues.append(Stage1Issue(
                f"{kind.upper()}_SCALE_MISSING",
                f"A source {kind} and a finite positive calibrated scale are required.",
                kind,
            ))

    geometry_requirements = [
        ("boundary", "SITE_BOUNDARY_MISSING"),
        ("building", "BUILDING_CONTOUR_MISSING"),
    ]
    if project.site.unloading_mode is UnloadingMode.MANUAL:
        geometry_requirements.append(("unloading_zone", "UNLOAD_ZONE_MISSING"))
    for attribute, code in geometry_requirements:
        if len(getattr(project.site, attribute)) < 3:
            issues.append(Stage1Issue(
                code, "At least three geometry points are required.", f"site.{attribute}",
                severity=("warning" if code == "UNLOAD_ZONE_MISSING" else "error"),
            ))

    standard_mode = project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    if project.site.unloading_mode is UnloadingMode.AUTOMATIC:
        enabled_entrances = [item for item in project.site.entrances if item.enabled]
        if not enabled_entrances:
            issues.append(Stage1Issue(
                "SITE_ENTRANCE_MISSING",
                "Для автоматического размещения зоны разгрузки укажите хотя бы один въезд.",
                "site.entrances",
            ))
        for index, entrance in enumerate(enabled_entrances):
            if (
                entrance.boundary_segment_index >= len(project.site.boundary)
                or distance_to_polygon(entrance.point, project.site.boundary) > EPS
            ):
                issues.append(Stage1Issue(
                    "ENTRANCE_NOT_ON_BOUNDARY",
                    "Точка въезда должна находиться на границе строительной площадки.",
                    f"site.entrances[{index}]",
                ))
    if not standard_mode and not project.work_points:
        issues.append(Stage1Issue(
            "POINT_LOAD_MISSING", "At least one delivery point with an active load is required.",
            "work_points",
        ))

    for point_index, point in enumerate(project.work_points):
        point_ref = f"work_points[{point_index}]"
        if not _finite_number(point.level_m):
            issues.append(Stage1Issue(
                "POINT_HEIGHT_MISSING", "A finite delivery-point height is required.",
                f"{point_ref}.level_m",
            ))
        for load_index in point.assigned_load_indices():
            load_ref = f"{point_ref}.loads[{load_index}]"
            if type(load_index) is not int or not 0 <= load_index < len(project.loads):
                issues.append(Stage1Issue(
                    "LOAD_INDEX_INVALID", f"Assigned load index is invalid: {load_index!r}.", load_ref,
                ))
            elif not project.loads[load_index].active:
                issues.append(Stage1Issue(
                    "POINT_LOAD_MISSING",
                    "Точке подачи назначен груз, который не включён в проект. "
                    "Включите груз или переназначьте точку подачи.",
                    load_ref,
                ))

    if standard_mode:
        if not project.standard_area_case.enabled:
            issues.append(Stage1Issue(
                "STANDARD_AREA_DISABLED",
                "Стандартный площадной расчёт отключён без зафиксированного инженерного основания.",
                "standard_area_case.enabled",
            ))
        if len(project.section_building_contour) < 3:
            issues.append(Stage1Issue(
                "SECTION_BUILDING_CONTOUR_MISSING",
                "Для минимального расчёта требуется замкнутый контур здания на разрезе.",
                "section_building_contour",
            ))
        if type(project.floors) is not int or project.floors <= 0:
            issues.append(Stage1Issue(
                "FLOOR_COUNT_INVALID",
                "Количество этажей должно быть положительным целым числом.",
                "floors",
            ))
        if (
            not _finite_number(project.pit_bottom_m)
            or not _finite_number(project.parapet_m)
            or project.parapet_m <= project.pit_bottom_m
        ):
            issues.append(Stage1Issue(
                "SECTION_REFERENCE_HEIGHT_INVALID",
                "Верхняя высотная отметка должна быть выше нижней.",
                "section.reference_height",
            ))
        elif len(project.section_building_contour) >= 3:
            reference_height = project.parapet_m - project.pit_bottom_m
            contour_height = section_contour_height(project.section_building_contour)
            if abs(contour_height - reference_height) > 0.5:
                issues.append(Stage1Issue(
                    "SECTION_REFERENCE_CONTOUR_MISMATCH",
                    f"Высота по контуру разреза {contour_height:.2f} м отличается от "
                    f"опорной высоты {reference_height:.2f} м; в расчёте используется опорная высота.",
                    "section_building_contour",
                    severity="warning",
                ))
        if not project.restricted_zones_confirmed:
            issues.append(Stage1Issue(
                "RESTRICTED_ZONES_UNCONFIRMED",
                "Запретные и опасные зоны не нанесены либо их отсутствие не подтверждено.",
                "site.restricted_zones",
                severity="warning",
            ))

    for index, zone in enumerate(project.site.restricted_zones):
        if not zone.verified:
            issues.append(Stage1Issue(
                "RESTRICTED_ZONE_UNVERIFIED",
                f"{zone.name or 'Опасная зона'}: подтвердите тип, высоту и границы после миграции старого проекта.",
                f"site.restricted_zones[{index}]",
                severity="warning",
            ))

    optimizer_ids = [config.id for config in catalog.optimizer]
    verified_ids = [config.id for config in catalog.verified]
    if not optimizer_ids or set(optimizer_ids) != set(verified_ids):
        issues.append(Stage1Issue(
            "CRANE_SOURCE_UNVERIFIED",
            "Расчётный и проверенный каталоги кранов должны содержать "
            "одинаковые непустые идентификаторы.",
            "catalog.ids",
        ))
    for side, ids in (("optimizer", optimizer_ids), ("verified", verified_ids)):
        seen: set[str] = set()
        for index, config_id in enumerate(ids):
            if not _nonblank(config_id):
                issues.append(Stage1Issue(
                    "CRANE_SOURCE_UNVERIFIED", "A nonblank crane configuration ID is required.",
                    f"catalog.{side}[{index}].id",
                ))
            if config_id in seen:
                issues.append(Stage1Issue(
                    "CRANE_SOURCE_UNVERIFIED", f"Duplicate crane configuration ID: {config_id}.",
                    f"catalog.{side}[{index}].id",
                ))
            seen.add(config_id)

    if not _nonblank(catalog.digest):
        issues.append(Stage1Issue(
            "CRANE_SOURCE_UNVERIFIED", "A catalogue digest is required.", "catalog.digest",
        ))
    for index, config in enumerate(catalog.optimizer):
        if not _nonblank(config.source):
            issues.append(Stage1Issue(
                "CRANE_SOURCE_UNVERIFIED", "A legacy crane source reference is required.",
                f"catalog.optimizer[{index}].source",
            ))
    for index, config in enumerate(catalog.verified):
        if not _source_complete(config.source, SourceKind.PASSPORT):
            issues.append(Stage1Issue(
                "CRANE_SOURCE_UNVERIFIED",
                "Crane evidence requires PASSPORT kind, document ID, locator and SHA-256.",
                f"catalog.verified[{index}].source",
            ))

    if not catalog.normative_sources:
        issues.append(Stage1Issue(
            "RULE_SOURCE_UNVERIFIED", "At least one normative source is required.",
            "catalog.normative_sources",
        ))
    for index, source in enumerate(catalog.normative_sources):
        if not _source_complete(source, SourceKind.NORMATIVE):
            issues.append(Stage1Issue(
                "RULE_SOURCE_UNVERIFIED",
                "Rule evidence requires NORMATIVE kind, document ID, locator and SHA-256.",
                f"catalog.normative_sources[{index}]",
            ))

    return tuple(sorted(issues, key=lambda issue: (issue.object_ref or "", issue.code, issue.message)))
