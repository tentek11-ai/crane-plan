"""Traceable, read-only reporting context assembled from verified project results.

This module deliberately does not call geometry, capacity or optimization code.  It
copies project inputs, accepted scenario outputs and independent verification
checks into a uniform evidence ledger for the PPRk composer.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping

from .engine.integration import ScenarioVerificationV21
from .models import ProjectInput, ScenarioResult
from .pprk_models import CompletenessIssue


@dataclass(frozen=True)
class PPRKValueTrace:
    field_id: str
    value: object
    unit: str
    source: str
    rule: str
    algorithm_version: str
    operation_id: str = ""
    crane_id: str = ""
    verified: bool = True

    def __post_init__(self) -> None:
        if not self.field_id.strip():
            raise ValueError("field_id is required")
        numeric = isinstance(self.value, (int, float)) and not isinstance(self.value, bool)
        if numeric and (not isfinite(float(self.value)) or not all(
            item.strip() for item in (self.source, self.rule, self.algorithm_version)
        )):
            raise ValueError("Every numeric PPRk value requires source, rule and algorithm_version")


@dataclass(frozen=True)
class PPRKContext:
    object_name: str
    object_address: str
    organization: str
    project_code: str
    verification_status: str
    protocol_run_id: str
    protocol_input_sha256: str
    protocol_result_sha256: str
    crane_ids: tuple[str, ...]
    operation_ids: tuple[str, ...]
    values: Mapping[str, object]
    traces: tuple[PPRKValueTrace, ...]
    completeness_issues: tuple[CompletenessIssue, ...]

    def trace(self, field_id: str, operation_id: str = "", crane_id: str = "") -> PPRKValueTrace:
        for item in self.traces:
            if (
                item.field_id == field_id
                and item.operation_id == operation_id
                and item.crane_id == crane_id
            ):
                return item
        raise KeyError((field_id, operation_id, crane_id))


_CHECK_RULES = {
    "REACH": "Independent engine reach check: required radius <= configured jib length",
    "CAPACITY_INSUFFICIENT": "Independent engine load-chart check: load plus rigging <= Q(R)",
    "HEIGHT": "Independent engine hook-height check against accepted configuration",
}


def _source_text(sources: object, fallback: str) -> str:
    rows: list[str] = []
    for source in sources or ():
        kind = getattr(source, "kind", "")
        kind_value = getattr(kind, "value", kind)
        document = getattr(source, "document_id", "")
        locator = getattr(source, "locator", "")
        note = getattr(source, "note", "")
        row = ":".join(str(item) for item in (kind_value, document, locator) if item)
        if not row:
            row = str(note)
        if row:
            rows.append(row)
    return "; ".join(rows) or fallback


def build_pprk_context(
    project: ProjectInput,
    scenario: ScenarioResult,
    verification: ScenarioVerificationV21,
) -> PPRKContext:
    """Build the reporting boundary without recomputing engineering decisions."""

    protocol = verification.protocol
    algorithm_version = str(getattr(protocol, "algorithm_version", "") or "UNAVAILABLE")
    verified_result = bool(verification.release_allowed and protocol is not None)
    traces: list[PPRKValueTrace] = []
    issues: list[CompletenessIssue] = []

    def add(
        field_id: str,
        value: object,
        unit: str,
        source: str,
        rule: str,
        version: str = algorithm_version,
        *,
        operation_id: str = "",
        crane_id: str = "",
        verified: bool = verified_result,
    ) -> None:
        traces.append(
            PPRKValueTrace(
                field_id,
                value,
                unit,
                source,
                rule,
                version,
                operation_id,
                crane_id,
                verified,
            )
        )

    # Direct project inputs and a transparent coordinate difference used by the
    # existing UI as the manually entered building height.
    add("project.year", project.year, "year", "ProjectInput.year", "User-entered project year", "PROJECT-SCHEMA-4", verified=True)
    add("project.pit_bottom_m", project.pit_bottom_m, "m", "ProjectInput.pit_bottom_m", "User-entered bottom elevation", "PROJECT-SCHEMA-4", verified=True)
    add("project.parapet_m", project.parapet_m, "m", "ProjectInput.parapet_m", "User-entered parapet elevation", "PROJECT-SCHEMA-4", verified=True)
    building_height_m = project.parapet_m - project.pit_bottom_m
    add("project.building_height_m", building_height_m, "m", "ProjectInput.pit_bottom_m + ProjectInput.parapet_m", "parapet elevation - pit-bottom elevation", "PROJECT-SCHEMA-4", verified=True)
    add("project.floors", project.floors, "count", "ProjectInput.floors", "User-entered floor count", "PROJECT-SCHEMA-4", verified=True)
    add("site.storage_zone_count", len(project.site.storage_zones), "count", "ProjectInput.site.storage_zones", "Count of user-drawn storage polygons", "PROJECT-SCHEMA-4", verified=True)

    active_loads = [load for load in project.loads if load.active]
    for load_index, load in enumerate(active_loads, start=1):
        load_source = f"ProjectInput.loads[{load_index - 1}]"
        add("load.mass_kg", load.load_kg, "kg", load_source, "User-confirmed active load mass", "PROJECT-SCHEMA-4", operation_id=f"LOAD-{load_index}", verified=project.loads_verified)
        add("load.rigging_kg", load.rigging_kg, "kg", load_source, "User-confirmed rigging mass", "PROJECT-SCHEMA-4", operation_id=f"LOAD-{load_index}", verified=project.loads_verified)
        add("load.length_m", load.length_m, "m", load_source, "User-confirmed load geometry", "PROJECT-SCHEMA-4", operation_id=f"LOAD-{load_index}", verified=project.loads_verified)
        add("load.lift_count", load.lifts, "count", load_source, "User-entered active lift count", "PROJECT-SCHEMA-4", operation_id=f"LOAD-{load_index}", verified=project.loads_verified)

    crane_ids = tuple(placement.crane_id for placement in scenario.placements)
    for placement_index, placement in enumerate(scenario.placements):
        source = f"ScenarioResult.placements[{placement_index}]"
        crane_id = placement.crane_id
        for field_id, value, unit, rule in (
            ("crane.x_m", placement.x, "m", "Selected crane base coordinate"),
            ("crane.y_m", placement.y, "m", "Selected crane base coordinate"),
            ("crane.jib_length_m", placement.jib_length_m, "m", "Accepted catalog jib configuration"),
            ("crane.required_hook_height_m", placement.required_hook_height_m, "m", "Accepted scenario hook-height requirement"),
            ("crane.max_free_standing_height_m", placement.max_free_standing_height_m, "m", "Accepted catalog free-standing height"),
            ("crane.accepted_height_m", placement.accepted_crane_height_m, "m", "Accepted scenario tower height"),
            ("crane.total_additional_sections", placement.total_additional_sections, "count", "Accepted scenario tower-section count"),
            ("crane.required_tie_length_m", placement.required_tie_length_m, "m", "Accepted preliminary tie geometry"),
        ):
            add(field_id, value, unit, source, rule, crane_id=crane_id)
        for tie_index, level in enumerate(placement.tie_in_levels_m):
            add("crane.tie_level_m", level, "m", f"{source}.tie_in_levels_m[{tie_index}]", "Accepted preliminary tie level", crane_id=crane_id)
        for tie_index, section_count in enumerate(placement.tie_in_stage_sections):
            add("crane.tie_stage_sections", section_count, "count", f"{source}.tie_in_stage_sections[{tie_index}]", "Accepted tower sections at tie stage", crane_id=crane_id)

        sozr = placement.sozr_plan
        if sozr is not None:
            add("sozr.technical_radius_m", sozr.technical_radius_m, "m", f"{source}.sozr_plan", "Accepted SOZR technical radius", sozr.algorithm_version, crane_id=crane_id)
            for point_index, point in enumerate(sozr.points):
                point_source = f"{source}.sozr_plan.points[{point_index}]"
                for field_id, value, unit in (
                    ("sozr.point.x_m", point.x, "m"),
                    ("sozr.point.y_m", point.y, "m"),
                    ("sozr.point.bearing_deg", point.bearing_deg, "deg"),
                    ("sozr.point.radius_m", point.radius_m, "m"),
                    ("sozr.point.zone_height_m", point.zone_height_m, "m"),
                ):
                    add(field_id, value, unit, point_source, "Accepted SOZR constraint point", sozr.algorithm_version, operation_id=point.label, crane_id=crane_id)

    for zone_index, zone in enumerate(project.site.restricted_zones):
        source = "; ".join(zone.source_refs) or f"ProjectInput.site.restricted_zones[{zone_index}]"
        add("restricted_zone.height_m", zone.height_m, "m", source, "User-entered obstacle height above project zero", "PROJECT-SCHEMA-4", operation_id=zone.id, verified=zone.verified)
        add("restricted_zone.horizontal_clearance_m", zone.horizontal_clearance_m, "m", source, "User-entered zone clearance", "PROJECT-SCHEMA-4", operation_id=zone.id, verified=zone.verified)

    route_operation_ids: list[str] = []
    for route_index, route in enumerate(scenario.routes):
        route_operation_ids.append(route.operation_id)
        route_source = f"ScenarioResult.routes[{route_index}] input={route.input_sha256}"
        add("route.transport_hook_height_m", route.transport_hook_height_m, "m", route_source, "Accepted route transport height", operation_id=route.operation_id)
        for waypoint_index, waypoint in enumerate(route.waypoints):
            waypoint_source = f"{route_source}.waypoints[{waypoint_index}]"
            add("route.waypoint.x_m", waypoint.x, "m", waypoint_source, "Accepted route waypoint", operation_id=route.operation_id)
            add("route.waypoint.y_m", waypoint.y, "m", waypoint_source, "Accepted route waypoint", operation_id=route.operation_id)
            add("route.waypoint.hook_height_m", waypoint.hook_height_m, "m", waypoint_source, "Accepted route waypoint hook height", operation_id=route.operation_id)

    check_source = None
    if verification.engine_result is not None:
        check_source = getattr(verification.engine_result, "verification", None)
    if check_source is None and protocol is not None:
        check_source = getattr(protocol, "verification", None)
    checks = tuple(getattr(check_source, "checks", ()) or ())
    required_checks = {"REACH", "CAPACITY_INSUFFICIENT", "HEIGHT"}
    present_checks: set[str] = set()
    work_radii: list[float] = []
    capacities: list[float] = []
    verified_heights: list[float] = []
    for check in checks:
        if check.code not in required_checks:
            continue
        present_checks.add(check.code)
        source = _source_text(check.sources, f"CalculationProtocol[{getattr(protocol, 'run_id', '')}]")
        rule = _CHECK_RULES[check.code]
        common = {"operation_id": check.operation_id or "", "crane_id": check.crane_id or "", "verified": bool(check.passed)}
        if check.code == "REACH":
            add("reach.required_m", check.measured_value, check.units, source, rule, **common)
            add("reach.available_m", check.limit, check.units, source, rule, **common)
            if isinstance(check.measured_value, (int, float)):
                work_radii.append(float(check.measured_value))
        elif check.code == "CAPACITY_INSUFFICIENT":
            add("capacity.required_kg", check.measured_value, check.units, source, rule, **common)
            add("capacity.available_kg", check.limit, check.units, source, rule, **common)
            if isinstance(check.limit, (int, float)):
                capacities.append(float(check.limit))
        elif check.code == "HEIGHT":
            add("height.required_m", check.measured_value, check.units, source, rule, **common)
            add("height.available_m", check.limit, check.units, source, rule, **common)
            if isinstance(check.measured_value, (int, float)):
                verified_heights.append(float(check.measured_value))

    if protocol is None:
        issues.append(CompletenessIssue("PPRK_PROTOCOL_REQUIRED", "Отсутствует проверенный расчетный протокол.", True, "verification.protocol"))
        add("verification.protocol", None, "", "missing", "Protocol is required for traceable calculated values", "UNAVAILABLE", verified=False)
    else:
        for code in sorted(required_checks - present_checks):
            issues.append(CompletenessIssue("PPRK_TRACE_REQUIRED", f"В протоколе отсутствует проверка {code}.", True, code))

    operation_ids = tuple(sorted(set(route_operation_ids) | {str(getattr(check, "operation_id", "")) for check in checks if getattr(check, "operation_id", None)}))
    tie_levels = tuple(level for placement in scenario.placements for level in placement.tie_in_levels_m)
    tower_sections = tuple(count for placement in scenario.placements for count in placement.tie_in_stage_sections)
    sozr_labels = tuple(point.label for placement in scenario.placements if placement.sozr_plan for point in placement.sozr_plan.points)
    values: dict[str, object] = {
        "object_name": project.name,
        "object_address": project.pprk_release.object_address or project.city,
        "crane_count": len(scenario.placements),
        "crane_model": ", ".join(dict.fromkeys(placement.model for placement in scenario.placements)),
        "crane_configurations": tuple(f"{placement.model}; стрела {placement.jib_length_m:g} м" for placement in scenario.placements),
        "building_height_m": building_height_m,
        "floors": project.floors,
        "hook_height_m": tuple(verified_heights) or tuple(placement.required_hook_height_m for placement in scenario.placements),
        "jib_length_m": tuple(placement.jib_length_m for placement in scenario.placements),
        "max_capacity_t": (max(capacities) / 1000.0) if capacities else None,
        "active_loads": tuple(load.name for load in active_loads),
        "load_masses_kg": tuple(load.load_kg for load in active_loads),
        "rigging_masses_kg": tuple(load.rigging_kg for load in active_loads),
        "lift_counts": tuple(load.lifts for load in active_loads),
        "max_load_length_m": max((load.length_m for load in active_loads), default=None),
        "storage_zone_count": len(project.site.storage_zones),
        "unloading_zone": tuple(project.site.unloading_zone),
        "tie_levels_m": tie_levels,
        "tower_sections": tower_sections,
        "work_radii_m": tuple(work_radii),
        "sozr_points": sozr_labels,
        "route_register": operation_ids,
    }
    add("crane.count", len(scenario.placements), "count", "ScenarioResult.placements", "Count of accepted crane placements")
    if capacities:
        add("capacity.maximum_available_t", values["max_capacity_t"], "t", "Independent capacity checks", "Maximum verified available Q(R), converted kg to t")

    return PPRKContext(
        project.name,
        str(values["object_address"]),
        project.organization,
        project.project_code,
        str(getattr(verification.status, "value", verification.status)),
        str(getattr(protocol, "run_id", "") or ""),
        str(getattr(protocol, "input_sha256", "") or ""),
        str(getattr(protocol, "result_sha256", "") or ""),
        crane_ids,
        operation_ids,
        values,
        tuple(traces),
        tuple(issues),
    )
