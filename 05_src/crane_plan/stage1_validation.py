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
from .models import ProjectInput


def _nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _finite_number(value: object) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _source_complete(source: SourceLocator, kind: SourceKind) -> bool:
    return source.kind == kind and all(
        _nonblank(value) for value in (source.document_id, source.locator, source.sha256)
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

    for attribute, code in (
        ("boundary", "SITE_BOUNDARY_MISSING"),
        ("building", "BUILDING_CONTOUR_MISSING"),
        ("unloading_zone", "UNLOAD_ZONE_MISSING"),
    ):
        if len(getattr(project.site, attribute)) < 3:
            issues.append(Stage1Issue(
                code, "At least three geometry points are required.", f"site.{attribute}",
            ))

    if not project.work_points:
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
