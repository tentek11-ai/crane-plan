"""Independent verification of a proposed crane solution.

This module deliberately does not import the candidate constraint evaluator.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from math import atan2, cos, degrees, hypot, isfinite, pi, sin
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from crane_plan.service_region import ServiceRegionProof

from crane_plan.geometry import (
    circle_inside_polygon,
    distance_to_polygon,
    distance_point_to_segment,
    distance_arc_to_segment,
    distance_segment_to_segment,
    arc_intersects_polygon_exact,
    arc_inside_polygon_with_clearance,
    point_in_polygon,
    sector_intersects_polygon_exact,
    segment_intersects_polygon_exact,
    segment_inside_polygon_with_clearance,
    segment_intersects_polygon,
    segments_intersect,
)
from crane_plan.tieins import SECTION_HEIGHT_M, MAX_SECTIONS_PER_STAGE, TIE_OFFSET_M, STAGE_RISE_M
from crane_plan.normative import (
    NormativeInputError,
    danger_zone_offset_from_outer_edge,
    required_hook_height,
)

from .catalog import EPS, CraneConfigurationV3, conservative_capacity_kg, validate_capacity_curve
from .domain import (
    ProjectSolutionV3,
    ProjectV3,
    RestrictedZoneTypeV3,
    SourceKind,
    SourceLocator,
    validate_project,
    validate_solution_structure,
)
from .operations import validate_operations


class VerificationStatus(StrEnum):
    VALID = "VALID"
    VALID_WITH_CONDITIONS = "VALID_WITH_CONDITIONS"
    EXPERT_REVIEW_REQUIRED = "EXPERT_REVIEW_REQUIRED"
    INVALID = "INVALID"


@dataclass(frozen=True)
class VerificationCheck:
    code: str
    passed: bool
    measured_value: float | str | None
    limit: float | str | None
    units: str
    operation_id: str | None
    crane_id: str | None
    sources: tuple[SourceLocator, ...]
    conditional: bool = False
    review_required: bool = False


@dataclass(frozen=True)
class VerificationReport:
    status: VerificationStatus
    checks: tuple[VerificationCheck, ...]


def continuous_service_region_check(proof: "ServiceRegionProof") -> VerificationCheck:
    """Translate the Stage 1 continuous-region proof into the common protocol."""
    reason = (
        proof.uncovered_witnesses[0].reason
        if proof.uncovered_witnesses
        else "connected from unloading"
    )
    return VerificationCheck(
        code="CONTINUOUS_SERVICE_REGION",
        passed=proof.covered,
        measured_value=reason,
        limit="whole building area connected to unloading",
        units="",
        operation_id=None,
        crane_id=None,
        sources=(),
        conditional=False,
        review_required=proof.covered and (proof.preliminary or bool(proof.warning_codes)),
    )


def _circle_polygon(center, radius: float, sides: int = 48):
    return tuple(
        (center[0] + radius * cos(2 * pi * index / sides), center[1] + radius * sin(2 * pi * index / sides))
        for index in range(sides)
    )


def _segment_buffer_polygon(start, end, radius: float = 1e-6):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = hypot(dx, dy)
    if length <= EPS:
        return ((start[0] - radius, start[1] - radius), (start[0] + radius, start[1] - radius),
                (start[0] + radius, start[1] + radius), (start[0] - radius, start[1] + radius))
    nx, ny = -dy / length * radius, dx / length * radius
    return ((start[0] + nx, start[1] + ny), (end[0] + nx, end[1] + ny),
            (end[0] - nx, end[1] - ny), (start[0] - nx, start[1] - ny))


def _vertical_conflict(bottom_a: float, height_a: float, bottom_b: float, height_b: float, clearance: float = 1.0) -> bool:
    return not (bottom_a + height_a + clearance <= bottom_b + EPS or bottom_b + height_b + clearance <= bottom_a + EPS)


def _source_evidence(project: ProjectV3, configurations: Mapping[str, CraneConfigurationV3]) -> tuple[SourceLocator, ...]:
    sources: list[SourceLocator] = list(project.site.sources)
    for stage in project.stages:
        sources.extend(stage.sources)
    for operation in project.operations:
        sources.extend(operation.sources)
        sources.extend(operation.load.sources)
    for config in configurations.values():
        sources.append(config.source)
    return tuple(sources)


def verify_solution(
    project: ProjectV3,
    configurations: Mapping[str, CraneConfigurationV3],
    solution: ProjectSolutionV3,
) -> VerificationReport:
    checks: list[VerificationCheck] = []

    def record(
        code: str,
        passed: bool,
        measured: float | str | None,
        limit: float | str | None,
        units: str,
        operation_id: str | None,
        crane_id: str | None,
        sources: tuple[SourceLocator, ...],
        *,
        conditional: bool = False,
        review_required: bool = False,
    ) -> None:
        checks.append(
            VerificationCheck(
                code,
                passed,
                measured,
                limit,
                units,
                operation_id,
                crane_id,
                sources,
                conditional,
                review_required,
            )
        )

    input_issues = validate_project(project) + validate_operations(project)
    for issue in input_issues:
        record(issue.code, False, issue.path, "valid input", "", None, None, ())
    structure_issues = validate_solution_structure(project, solution)
    for issue in structure_issues:
        record(issue.code, False, issue.path, "valid solution structure", "", None, None, ())

    all_sources = _source_evidence(project, configurations)
    assumptions = tuple(source for source in all_sources if source.kind == SourceKind.ASSUMPTION)
    record(
        "SOURCE_EVIDENCE",
        not assumptions,
        len(assumptions),
        0,
        "assumption sources",
        None,
        None,
        all_sources,
        review_required=bool(assumptions),
    )

    operations = {operation.id: operation for operation in project.operations}
    operation_routes = {
        (route.operation_id, route.placement_id): route for route in solution.operation_routes
    }
    for stage_solution in sorted(solution.stages, key=lambda item: item.stage_id):
        placements = {placement.id: placement for placement in stage_solution.placements}
        assignments_by_placement: dict[str, list[str]] = {identifier: [] for identifier in placements}
        for assignment in stage_solution.assignments:
            if assignment.placement_id in assignments_by_placement and assignment.operation_id in operations:
                assignments_by_placement[assignment.placement_id].append(assignment.operation_id)

        def jib_segments(placement):
            config=configurations.get(placement.configuration_id)
            if config is None:return []
            result=[]; center=(placement.x_m,placement.y_m)
            for route in solution.operation_routes:
                if route.placement_id!=placement.id:continue
                for waypoint in route.waypoints:
                    dx=waypoint.x_m-center[0]; dy=waypoint.y_m-center[1]; radius=hypot(dx,dy)
                    if radius<=EPS:continue
                    result.append((center,(center[0]+dx/radius*config.jib_length_m,center[1]+dy/radius*config.jib_length_m)))
            return result

        def continuous_pair_conflict(moving, fixed) -> str:
            moving_config = configurations.get(moving.configuration_id)
            fixed_config = configurations.get(fixed.configuration_id)
            if moving_config is None or fixed_config is None:
                return ""
            center = (moving.x_m, moving.y_m)
            fixed_segments = jib_segments(fixed)
            for route in solution.operation_routes:
                if route.placement_id != moving.id:
                    continue
                operation = operations.get(route.operation_id)
                for start, end in zip(route.waypoints, route.waypoints[1:]):
                    start_point = (start.x_m, start.y_m); end_point = (end.x_m, end.y_m)
                    start_angle = degrees(atan2(start.y_m-center[1], start.x_m-center[0])) % 360.0
                    end_angle = degrees(atan2(end.y_m-center[1], end.x_m-center[0])) % 360.0
                    clockwise = ((start_angle-end_angle)%360.0) < ((end_angle-start_angle)%360.0)
                    boom_sweeps = end.movement == "slew" or abs((end_angle-start_angle+180) % 360-180) > EPS
                    if boom_sweeps and sector_intersects_polygon_exact(
                        center, moving_config.jib_length_m, start_angle, end_angle, clockwise,
                        list(_circle_polygon((fixed.x_m, fixed.y_m), fixed_config.tower_width_m / 2)),
                    ):
                        return f"башня {fixed.id}–стрела {moving.id} на секторе поворота"
                    if moving.jib_bottom_m is not None and fixed.jib_bottom_m is not None and _vertical_conflict(
                        moving.jib_bottom_m, moving_config.jib_structural_height_m, fixed.jib_bottom_m, fixed_config.jib_structural_height_m
                    ):
                        for fixed_start, fixed_end in fixed_segments:
                            if boom_sweeps and sector_intersects_polygon_exact(
                                center, moving_config.jib_length_m, start_angle, end_angle, clockwise,
                                list(_segment_buffer_polygon(fixed_start, fixed_end)),
                            ):
                                return f"стрела {moving.id}–стрела {fixed.id} на секторе поворота"
                    if operation is None or fixed.jib_bottom_m is None:
                        continue
                    load_bottom = min(start.hook_height_m, end.hook_height_m) - operation.load.rigging_height_m - operation.load.height_m
                    if not _vertical_conflict(load_bottom, operation.load.height_m, fixed.jib_bottom_m, fixed_config.jib_structural_height_m):
                        continue
                    load_radius = max(operation.load.length_m, operation.load.width_m) / 2.0
                    for fixed_start, fixed_end in fixed_segments:
                        separation = (
                            distance_arc_to_segment(center, hypot(start.x_m-center[0], start.y_m-center[1]), start_angle, end_angle, clockwise, fixed_start, fixed_end)
                            if end.movement == "slew" else
                            distance_segment_to_segment(start_point, end_point, fixed_start, fixed_end)
                        )
                        if separation <= load_radius + EPS:
                            return f"груз {moving.id}–стрела {fixed.id} на участке маршрута"
            return ""

        placement_list=[placements[key] for key in sorted(placements)]
        missing_pair_routes: set[str] = set()
        # In the standard-area calculation there are deliberately no explicit
        # lifting operations: the 1.8 t design case covers the whole building.
        # Route assignments are evidence only for projects that define actual
        # operations, so do not invent a missing-assignment failure here.
        if len(placement_list) > 1 and operations:
            for placement in placement_list:
                if not assignments_by_placement[placement.id]:
                    missing_pair_routes.add(placement.id)
                    config = configurations.get(placement.configuration_id)
                    sources = (config.source,) if config is not None else ()
                    record("PAIR_ASSIGNED_OPERATION_REQUIRED", False, "unassigned", "assigned operation and route", "",
                           None, placement.id, sources, review_required=True)
                for operation_id in assignments_by_placement[placement.id]:
                    route = operation_routes.get((operation_id, placement.id))
                    missing = route is None or len(route.waypoints) < 2
                    if missing:
                        missing_pair_routes.add(placement.id)
                        config = configurations.get(placement.configuration_id)
                        sources = operations[operation_id].sources + operations[operation_id].load.sources
                        if config is not None:
                            sources += (config.source,)
                        record("PAIR_ROUTE_EVIDENCE_REQUIRED", False, "missing", "explicit route", "",
                               operation_id, placement.id, sources, review_required=True)

        for first_index,first in enumerate(placement_list):
            for second in placement_list[first_index+1:]:
                first_segments=jib_segments(first); second_segments=jib_segments(second)
                first_center=(first.x_m,first.y_m); second_center=(second.x_m,second.y_m)
                conflict=""
                first_config = configurations.get(first.configuration_id)
                second_config = configurations.get(second.configuration_id)
                if first_config is None or second_config is None:
                    continue
                if any(distance_point_to_segment(second_center,*segment)<=second_config.tower_width_m/2+EPS for segment in first_segments):
                    conflict=f"башня {second.id}–стрела {first.id}"
                elif any(distance_point_to_segment(first_center,*segment)<=first_config.tower_width_m/2+EPS for segment in second_segments):
                    conflict=f"башня {first.id}–стрела {second.id}"
                elif first.jib_bottom_m is not None and second.jib_bottom_m is not None:
                    first_top=first.jib_bottom_m+first_config.jib_structural_height_m; second_top=second.jib_bottom_m+second_config.jib_structural_height_m
                    vertical_clear=first_top+1.0<=second.jib_bottom_m+EPS or second_top+1.0<=first.jib_bottom_m+EPS
                    if not vertical_clear and any(segments_intersect(*a,*b) for a in first_segments for b in second_segments):
                        conflict=f"стрела {first.id}–стрела {second.id}"
                if not conflict:
                    conflict = continuous_pair_conflict(first, second) or continuous_pair_conflict(second, first)
                clearances = []
                for moving, fixed, moving_config, fixed_config in ((first, second, first_config, second_config), (second, first, second_config, first_config)):
                    center = (moving.x_m, moving.y_m)
                    target = (fixed.x_m, fixed.y_m)
                    for route in solution.operation_routes:
                        if route.placement_id != moving.id:
                            continue
                        for start, end in zip(route.waypoints, route.waypoints[1:]):
                            angles = [degrees(atan2(w.y_m-center[1], w.x_m-center[0])) % 360 for w in (start, end)]
                            distances = []
                            for angle in angles:
                                tip = (center[0]+moving_config.jib_length_m*cos(angle*pi/180), center[1]+moving_config.jib_length_m*sin(angle*pi/180))
                                distances.append(distance_point_to_segment(target, center, tip))
                            if end.movement == "slew" or abs((angles[1]-angles[0]+180) % 360-180) > EPS:
                                target_angle = degrees(atan2(target[1]-center[1], target[0]-center[0])) % 360
                                clockwise = ((angles[0]-angles[1]) % 360) < ((angles[1]-angles[0]) % 360)
                                span = ((angles[0]-angles[1]) % 360) if clockwise else ((angles[1]-angles[0]) % 360)
                                offset = ((angles[0]-target_angle) % 360) if clockwise else ((target_angle-angles[0]) % 360)
                                if offset <= span + EPS:
                                    distances.append(max(0.0, hypot(target[0]-center[0], target[1]-center[1])-moving_config.jib_length_m))
                            clearances.append((min(distances), fixed_config.tower_width_m / 2))
                load_jib_candidates = []
                for moving, fixed, fixed_config in ((first, second, second_config), (second, first, first_config)):
                    if fixed.jib_bottom_m is None:
                        continue
                    center = (moving.x_m, moving.y_m)
                    for route in solution.operation_routes:
                        if route.placement_id != moving.id or route.operation_id not in operations:
                            continue
                        operation = operations[route.operation_id]
                        for start, end in zip(route.waypoints, route.waypoints[1:]):
                            load_bottom = min(start.hook_height_m, end.hook_height_m) - operation.load.rigging_height_m - operation.load.height_m
                            if not _vertical_conflict(load_bottom, operation.load.height_m, fixed.jib_bottom_m, fixed_config.jib_structural_height_m):
                                continue
                            start_point, end_point = (start.x_m, start.y_m), (end.x_m, end.y_m)
                            start_angle = degrees(atan2(start.y_m-center[1], start.x_m-center[0])) % 360
                            end_angle = degrees(atan2(end.y_m-center[1], end.x_m-center[0])) % 360
                            clockwise = ((start_angle-end_angle) % 360) < ((end_angle-start_angle) % 360)
                            for fixed_start, fixed_end in jib_segments(fixed):
                                separation = (distance_arc_to_segment(center, hypot(start.x_m-center[0], start.y_m-center[1]),
                                             start_angle, end_angle, clockwise, fixed_start, fixed_end)
                                              if end.movement == "slew" else distance_segment_to_segment(start_point, end_point, fixed_start, fixed_end))
                                envelope = max(operation.load.length_m, operation.load.width_m) / 2
                                load_jib_candidates.append((separation, envelope, operation, moving, fixed_config))
                if load_jib_candidates:
                    separation, envelope, operation, moving, fixed_config = min(load_jib_candidates, key=lambda item: item[0] - item[1])
                    record("PAIR_LOAD_JIB_CLEARANCE", separation > envelope + EPS, separation, envelope, "m",
                           operation.id, f"{first.id}/{second.id}", operation.sources + operation.load.sources + (fixed_config.source,))
                horizontal, tower_limit = min(clearances, key=lambda pair: pair[0]-pair[1]) if clearances else (float("inf"), 0.0)
                vertical = (max(second.jib_bottom_m-(first.jib_bottom_m+first_config.jib_structural_height_m),
                                first.jib_bottom_m-(second.jib_bottom_m+second_config.jib_structural_height_m))
                            if first.jib_bottom_m is not None and second.jib_bottom_m is not None else None)
                measured_pair = f"horizontal={horizontal:g}; vertical={vertical}; {conflict or 'clear'}"
                pair_limit = (f"tower half-width={tower_limit:g}; jib heights={first_config.jib_structural_height_m:g}/"
                              f"{second_config.jib_structural_height_m:g}; vertical clearance=1")
                record(
                    "SECOND_CRANE_CONFLICT",
                    not conflict and not (first.id in missing_pair_routes or second.id in missing_pair_routes),
                    measured_pair,
                    pair_limit,
                    "",
                    None,
                    f"{first.id}/{second.id}",
                    project.site.sources + (first_config.source, second_config.source),
                    review_required=not conflict and bool(first.id in missing_pair_routes or second.id in missing_pair_routes),
                )

        for placement_id in sorted(placements):
            placement = placements[placement_id]
            point = (placement.x_m, placement.y_m)
            config = configurations.get(placement.configuration_id)
            if config is None:
                record(
                    "CONFIGURATION_UNKNOWN",
                    False,
                    placement.configuration_id,
                    "known configuration",
                    "",
                    None,
                    placement.id,
                    (),
                )
                continue
            config_sources = (config.source,)
            supported = (
                not validate_capacity_curve(config)
                and any(abs(config.jib_length_m - value) <= EPS for value in config.allowed_jib_lengths_m)
            )
            record(
                "CONFIGURATION_SUPPORTED",
                supported,
                config.jib_length_m,
                ", ".join(str(value) for value in config.allowed_jib_lengths_m),
                "m",
                None,
                placement.id,
                config_sources,
            )
            free_height = placement.free_standing_height_m if placement.free_standing_height_m is not None else config.max_free_standing_hook_height_m
            accepted_height = placement.accepted_height_m if placement.accepted_height_m is not None else free_height
            levels = placement.tie_levels_m
            sections = placement.tie_sections_per_stage
            tie_sources = config_sources + next((stage.sources for stage in project.stages if stage.id == stage_solution.stage_id), ())
            untied_height_valid = (
                not levels
                and not sections
                and isfinite(accepted_height)
                and 0 < accepted_height <= free_height + EPS
            )
            complete = (abs(free_height - config.max_free_standing_hook_height_m) <= EPS
                        and len(levels) == len(sections)
                        and (bool(levels) or untied_height_valid))
            record("TIE_SCHEDULE_COMPLETE", complete, f"{len(levels)} levels / {len(sections)} stages; free={free_height}",
                   f"matching stages; free={config.max_free_standing_hook_height_m}", "", None, placement.id, tie_sources, review_required=not complete)
            schedule_ok = complete
            if levels:
                first_ok = 0 < levels[0] <= free_height - TIE_OFFSET_M + EPS
                record("TIE_FIRST_LEVEL", first_ok, levels[0], free_height - TIE_OFFSET_M, "m", None, placement.id, tie_sources)
                schedule_ok &= first_ok
            for index, count in enumerate(sections):
                valid = isinstance(count, int) and not isinstance(count, bool) and 1 <= count <= MAX_SECTIONS_PER_STAGE
                record("TIE_STAGE_SECTIONS", valid, count, f"1..{MAX_SECTIONS_PER_STAGE}", "sections", None, placement.id, tie_sources)
                schedule_ok &= valid
            for index in range(1, len(levels)):
                limit = levels[index - 1] + STAGE_RISE_M
                valid = abs(levels[index] - limit) <= EPS
                record("TIE_STAGE_LEVEL", valid, levels[index], limit, "m", None, placement.id, tie_sources)
                schedule_ok &= valid
                if all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in sections[:index]) and len(sections) >= index:
                    reached_limit = free_height + SECTION_HEIGHT_M * sum(sections[:index]) - TIE_OFFSET_M
                    reached = levels[index] <= reached_limit + EPS
                    record("TIE_STAGE_REACH", reached, levels[index], reached_limit, "m", None, placement.id, tie_sources)
                    schedule_ok &= reached
            numeric_sections = all(isinstance(n, int) and not isinstance(n, bool) for n in sections)
            expected_height = free_height + SECTION_HEIGHT_M * sum(sections) if numeric_sections else free_height
            height_valid = (
                untied_height_valid
                if not levels and not sections
                else abs(accepted_height - expected_height) <= EPS
            )
            record("TIE_ACCEPTED_HEIGHT", height_valid, accepted_height, expected_height, "m", None, placement.id, tie_sources, review_required=not complete)
            schedule_ok &= height_valid
            verified_height = accepted_height if schedule_ok else config.max_free_standing_hook_height_m
            jib_valid = ((placement.jib_bottom_m is None and len(placements) == 1 and not project.site.restricted_zones)
                         or (placement.jib_bottom_m is not None and isfinite(placement.jib_bottom_m)
                             and placement.jib_bottom_m >= 0
                             and abs(placement.jib_bottom_m - (verified_height - config.jib_structural_height_m)) <= EPS))
            record("JIB_ELEVATION_SUPPORTED", jib_valid, placement.jib_bottom_m,
                   verified_height - config.jib_structural_height_m, "m", None, placement.id, config_sources)
            record(
                "BASE_INSIDE_SITE",
                point_in_polygon(point, list(project.site.boundary)),
                str(point),
                "site boundary",
                "m",
                None,
                placement.id,
                project.site.sources,
            )
            record(
                "BASE_OUTSIDE_BUILDING",
                not point_in_polygon(point, list(project.site.building)),
                str(point),
                "outside building",
                "m",
                None,
                placement.id,
                project.site.sources,
            )
            zone_conflict = any(point_in_polygon(point, list(zone.buffered_polygon)) for zone in project.site.restricted_zones)
            record(
                "RESTRICTED_ZONE_CLEAR",
                not zone_conflict,
                str(point),
                "outside restricted zones",
                "m",
                None,
                placement.id,
                project.site.sources,
            )
            distance_m = distance_to_polygon(point, list(project.site.building))
            clearance_ok = (
                distance_m + EPS >= project.site.min_crane_to_building_m
                and distance_m <= project.site.max_crane_to_building_m + EPS
            )
            record(
                "BASE_CLEARANCE",
                clearance_ok,
                distance_m,
                f"{project.site.min_crane_to_building_m}..{project.site.max_crane_to_building_m}",
                "m",
                None,
                placement.id,
                project.site.sources,
            )

            permitted_screen = "PROTECTIVE_SCREEN" in placement.protective_measures
            unsupported_measures = sorted(set(placement.protective_measures) - {"PROTECTIVE_SCREEN"})
            if unsupported_measures:
                record(
                    "PROTECTIVE_MEASURE_UNSUPPORTED",
                    False,
                    ", ".join(unsupported_measures),
                    "PROTECTIVE_SCREEN",
                    "",
                    None,
                    placement.id,
                    project.site.sources,
                )

            for operation_id in sorted(assignments_by_placement[placement_id]):
                operation = operations[operation_id]
                operation_sources = operation.sources + operation.load.sources + config_sources
                source_point = (operation.source.x_m, operation.source.y_m)
                destination_point = (operation.destination.x_m, operation.destination.y_m)
                radius_m = max(hypot(source_point[0] - point[0], source_point[1] - point[1]), hypot(destination_point[0] - point[0], destination_point[1] - point[1]))
                record(
                    "REACH",
                    radius_m <= config.jib_length_m + EPS,
                    radius_m,
                    config.jib_length_m,
                    "m",
                    operation.id,
                    placement.id,
                    operation_sources,
                )
                capacity_kg = conservative_capacity_kg(config, radius_m)
                record(
                    "CAPACITY_INSUFFICIENT",
                    capacity_kg + EPS >= operation.load.total_kg,
                    operation.load.total_kg,
                    capacity_kg,
                    "kg",
                    operation.id,
                    placement.id,
                    operation_sources,
                )
                try:
                    required_height_m = required_hook_height(
                        max(operation.source.z_m, operation.destination.z_m),
                        operation.load.height_m,
                        operation.load.rigging_height_m,
                        people_may_be_below=False,
                    )
                except NormativeInputError as exc:
                    record(
                        "NORMATIVE_INPUT_ERROR",
                        False,
                        str(exc),
                        "valid normative input",
                        "",
                        operation.id,
                        placement.id,
                        operation_sources,
                    )
                else:
                    record(
                        "HEIGHT",
                        required_height_m <= verified_height + EPS,
                        required_height_m,
                        verified_height,
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources,
                    )
                route = operation_routes.get((operation.id, placement.id))
                if route is not None and len(route.waypoints) < 2:
                    route = None
                if route is None:
                    route_conflict = any(
                        segment_intersects_polygon(source_point, destination_point, list(zone.buffered_polygon))
                        for zone in project.site.restricted_zones
                    )
                    record(
                        "ROUTE_CLEAR",
                        not route_conflict,
                        str((source_point, destination_point)),
                        "outside restricted zones",
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                    )
                else:
                    route_clear = True
                    measured = "verified"
                    first = route.waypoints[0]
                    last = route.waypoints[-1]
                    endpoint_tolerance = max(project.route_settings.radius_step_m, 0.05) + EPS
                    if hypot(first.x_m - source_point[0], first.y_m - source_point[1]) > endpoint_tolerance or hypot(
                        last.x_m - destination_point[0], last.y_m - destination_point[1]
                    ) > endpoint_tolerance:
                        route_clear = False
                        measured = "route endpoints differ from operation"
                    endpoint_load_height = operation.load.rigging_height_m + operation.load.height_m
                    if first.hook_height_m + EPS < operation.source.z_m + endpoint_load_height or last.hook_height_m + EPS < operation.destination.z_m + endpoint_load_height:
                        route_clear = False
                        measured = "route hook heights do not serve endpoint elevations"
                    for waypoint in route.waypoints:
                        waypoint_radius = hypot(waypoint.x_m - point[0], waypoint.y_m - point[1])
                        if (
                            waypoint_radius > config.jib_length_m + EPS
                            or conservative_capacity_kg(config, waypoint_radius) + EPS < operation.load.total_kg
                            or waypoint.hook_height_m > verified_height + EPS
                            or not point_in_polygon((waypoint.x_m, waypoint.y_m), list(project.site.boundary))
                        ):
                            route_clear = False
                            measured = "waypoint violates reach, capacity, height, or site boundary"
                            break
                    load_below_hook = operation.load.rigging_height_m + operation.load.height_m
                    for start, end in zip(route.waypoints, route.waypoints[1:]):
                        if not route_clear:
                            break
                        load_bottom = min(start.hook_height_m, end.hook_height_m) - load_below_hook
                        start_point = (start.x_m, start.y_m)
                        end_point = (end.x_m, end.y_m)
                        start_angle = degrees(atan2(start.y_m - point[1], start.x_m - point[0])) % 360.0
                        end_angle = degrees(atan2(end.y_m - point[1], end.x_m - point[0])) % 360.0
                        clockwise = ((start_angle - end_angle) % 360.0) < ((end_angle - start_angle) % 360.0)
                        for zone in project.site.restricted_zones:
                            polygon = list(zone.buffered_polygon)
                            load_active = zone.kind in {
                                RestrictedZoneTypeV3.LOAD_PROHIBITED,
                                RestrictedZoneTypeV3.FULL_EXCLUSION,
                            } or load_bottom + EPS < zone.height_m + max(3.0, project.route_settings.vertical_clearance_m)
                            jib_active = zone.kind is RestrictedZoneTypeV3.FULL_EXCLUSION or (
                                placement.jib_bottom_m is not None
                                and placement.jib_bottom_m + EPS
                                < zone.height_m + max(3.0, project.route_settings.vertical_clearance_m)
                            )
                            if end.movement == "slew":
                                load_collision = load_active and arc_intersects_polygon_exact(
                                    point,
                                    hypot(start.x_m - point[0], start.y_m - point[1]),
                                    start_angle,
                                    end_angle,
                                    clockwise,
                                    polygon,
                                )
                                jib_collision = jib_active and sector_intersects_polygon_exact(
                                    point,
                                    config.jib_length_m,
                                    start_angle,
                                    end_angle,
                                    clockwise,
                                    polygon,
                                )
                            else:
                                load_collision = load_active and segment_intersects_polygon_exact(
                                    start_point, end_point, polygon
                                )
                                start_radius = hypot(start.x_m - point[0], start.y_m - point[1])
                                end_radius = hypot(end.x_m - point[0], end.y_m - point[1])
                                heading = start_angle if start_radius > EPS else end_angle
                                boom_end = (point[0] + config.jib_length_m * cos(heading*pi/180),
                                            point[1] + config.jib_length_m * sin(heading*pi/180))
                                jib_collision = jib_active and segment_intersects_polygon_exact(point, boom_end, polygon)
                                if jib_active and start_radius > EPS and end_radius > EPS and abs((end_angle-start_angle+180) % 360-180) > EPS:
                                    jib_collision = jib_collision or sector_intersects_polygon_exact(
                                        point, config.jib_length_m, start_angle, end_angle, clockwise, polygon)
                            if load_collision or jib_collision:
                                route_clear = False
                                measured = f"conflict with zone {zone.id}"
                                break
                    record(
                        "ROUTE_EXACT_CLEAR",
                        route_clear,
                        measured,
                        "all route edges exactly verified",
                        "",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                    )
                try:
                    danger_offset_m = danger_zone_offset_from_outer_edge(
                        max(operation.source.z_m, operation.destination.z_m, EPS),
                        operation.load.largest_dimension_m,
                    )
                except NormativeInputError as exc:
                    record(
                        "NORMATIVE_INPUT_ERROR",
                        False,
                        str(exc),
                        "height within normative table",
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                    )
                    continue
                danger_inside = circle_inside_polygon(
                    destination_point,
                    danger_offset_m,
                    list(project.site.boundary),
                )
                if danger_inside:
                    record(
                        "DANGER_ZONE_INSIDE_SITE",
                        True,
                        danger_offset_m,
                        "inside site boundary",
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                    )
                elif permitted_screen:
                    record(
                        "DANGER_ZONE_PROTECTED",
                        True,
                        danger_offset_m,
                        "PROTECTIVE_SCREEN",
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                        conditional=True,
                    )
                else:
                    record(
                        "DANGER_ZONE_CONFLICT",
                        False,
                        danger_offset_m,
                        "inside site boundary",
                        "m",
                        operation.id,
                        placement.id,
                        operation_sources + project.site.sources,
                    )
                if route is not None:
                    route_danger_inside = True
                    boundary = list(project.site.boundary)
                    for start, end in zip(route.waypoints, route.waypoints[1:]):
                        start_point = (start.x_m, start.y_m)
                        end_point = (end.x_m, end.y_m)
                        if end.movement == "slew":
                            start_angle = degrees(atan2(start.y_m - point[1], start.x_m - point[0])) % 360.0
                            end_angle = degrees(atan2(end.y_m - point[1], end.x_m - point[0])) % 360.0
                            clockwise = ((start_angle - end_angle) % 360.0) < ((end_angle - start_angle) % 360.0)
                            edge_inside = arc_inside_polygon_with_clearance(
                                point,
                                hypot(start.x_m - point[0], start.y_m - point[1]),
                                start_angle,
                                end_angle,
                                clockwise,
                                boundary,
                                danger_offset_m,
                            )
                        else:
                            edge_inside = segment_inside_polygon_with_clearance(
                                start_point, end_point, boundary, danger_offset_m
                            )
                        if not edge_inside:
                            route_danger_inside = False
                            break
                    if route_danger_inside:
                        record(
                            "DANGER_ROUTE_INSIDE_SITE", True, danger_offset_m,
                            "swept envelope inside site boundary", "m",
                            operation.id, placement.id, operation_sources + project.site.sources,
                        )
                    elif permitted_screen:
                        record(
                            "DANGER_ROUTE_PROTECTED", True, danger_offset_m,
                            "PROTECTIVE_SCREEN", "m", operation.id, placement.id,
                            operation_sources + project.site.sources, conditional=True,
                        )
                    else:
                        record(
                            "DANGER_ROUTE_INSIDE_SITE", False, danger_offset_m,
                            "swept envelope inside site boundary", "m",
                            operation.id, placement.id, operation_sources + project.site.sources,
                        )

    failed_route_cranes = {check.crane_id for check in checks
                           if check.code in {"ROUTE_EXACT_CLEAR", "ROUTE_CLEAR", "DANGER_ROUTE_INSIDE_SITE", "DANGER_ZONE_INSIDE_SITE", "DANGER_ZONE_CONFLICT", "HEIGHT", "REACH", "CAPACITY_INSUFFICIENT", "NORMATIVE_INPUT_ERROR", "JIB_ELEVATION_SUPPORTED"} and not check.passed and not check.conditional}
    checks = [replace(check, passed=False, measured_value="route not independently verified", review_required=True)
              if check.code == "SECOND_CRANE_CONFLICT" and check.passed
              and failed_route_cranes.intersection((check.crane_id or "").split("/")) else check
              for check in checks]
    hard_failure = any(not check.passed and not check.review_required for check in checks)
    if hard_failure:
        status = VerificationStatus.INVALID
    elif any(check.review_required for check in checks):
        status = VerificationStatus.EXPERT_REVIEW_REQUIRED
    elif any(check.conditional for check in checks):
        status = VerificationStatus.VALID_WITH_CONDITIONS
    else:
        status = VerificationStatus.VALID
    return VerificationReport(status, tuple(checks))
