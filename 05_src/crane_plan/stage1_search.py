from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from math import isfinite
import re

from .calculation_models import CatalogBundle
from .engine.domain import LiftEndpoint, SourceKind, SourceLocator
from .engine.integration import IntegrationStatus, ScenarioVerificationV21, verify_scenario_v21
from .engine.operations import OperationRequest
from .engine.protocol import build_protocol
from .engine.verification import VerificationCheck, VerificationReport, VerificationStatus
from .geometry import distance_to_polygon, polygon_centroid
from .tieins import calculate_tie_in_plan
from .stage1_validation import _source_complete
from .models import ProjectInput, ScenarioResult


def expand_stage1_operations(project: ProjectInput) -> tuple[OperationRequest, ...]:
    if not project.site.unloading_zone:
        raise ValueError('unloading polygon is required for stage 1 operations')
    x, y = polygon_centroid(project.site.unloading_zone)
    source = LiftEndpoint(x, y, 0.0)
    requests = []
    for point_index, point in enumerate(project.work_points):
        for load_index in point.assigned_load_indices():
            if not 0 <= load_index < len(project.loads) or not project.loads[load_index].active:
                continue
            load = project.loads[load_index]
            requests.append(OperationRequest(
                f'W{point_index + 1}-L{load_index + 1}-unloading', 'MAIN_STAGE',
                f'LOAD-L{load_index + 1}', source,
                LiftEndpoint(point.x, point.y, point.level_m), load.lifts,
                SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'unloading zone'),
            ))
    return tuple(requests)


def verify_candidate(project: ProjectInput, scenario: ScenarioResult,
                     operations: Sequence[OperationRequest], catalog: CatalogBundle) -> ScenarioVerificationV21:
    for request in operations:
        match = re.fullmatch(r"W([1-9]\d*)-L([1-9]\d*)-(.+)", request.request_id)
        valid = bool(match)
        if match:
            point_index, load_index = int(match.group(1)) - 1, int(match.group(2)) - 1
            valid = (match.group(3) == "unloading" and point_index < len(project.work_points) and load_index < len(project.loads)
                     and load_index in project.work_points[point_index].assigned_load_indices()
                     and project.loads[load_index].active and request.load_template_id == f"LOAD-L{load_index + 1}"
                     and request.stage_id == "MAIN_STAGE" and not request.load_overrides
                     and request.destination == LiftEndpoint(project.work_points[point_index].x, project.work_points[point_index].y, project.work_points[point_index].level_m)
                     and request.count == project.loads[load_index].lifts)
        if not valid:
            return ScenarioVerificationV21(0, IntegrationStatus.REJECTED, False,
                                           (f"OPERATION_IDENTITY_MISMATCH: {request.request_id}",), None, None)
    if any(placement.tie_in_levels_m or placement.tie_in_stage_sections for placement in scenario.placements):
        serialized_tie_values = [coordinate for point in project.site.building for coordinate in point]
        serialized_tie_values.extend(config.max_free_standing_hook_height_m for config in catalog.verified)
        for placement in scenario.placements:
            serialized_tie_values.extend((placement.x, placement.y, placement.accepted_crane_height_m,
                                          placement.max_free_standing_height_m, *placement.tie_in_levels_m,
                                          *placement.tie_in_stage_sections))
            if placement.jib_level_m is not None:
                serialized_tie_values.append(placement.jib_level_m)
        bad = next((value for value in serialized_tie_values if not isfinite(value)), None)
        if bad is not None:
            return ScenarioVerificationV21(0, IntegrationStatus.REJECTED, False,
                                           (f"TIE_PLAN_INVALID: non-finite tie input: {bad}",), None, None)
    result = verify_scenario_v21(project, scenario, catalog.verified, scenario_index=0,
                                 run_id='STAGE1', created_at='1970-01-01T00:00:00Z',
                                 operations=operations, normative_sources=catalog.normative_sources)
    issues = []
    route_evidence = {}
    if result.protocol is not None and result.protocol.solution is not None:
        routed = {(route.operation_id, route.placement_id) for route in result.protocol.solution.operation_routes if len(route.waypoints) >= 2}
        for stage in result.protocol.solution.stages:
            for assignment in stage.assignments:
                if (assignment.operation_id, assignment.placement_id) not in routed:
                    message = f"STAGE1_ROUTE_REQUIRED: operation {assignment.operation_id}, crane {assignment.placement_id}"
                    operation = next(item for item in result.protocol.project.operations if item.id == assignment.operation_id)
                    route_evidence[message] = (assignment.operation_id, assignment.placement_id, operation.sources + operation.load.sources)
                    issues.append((0, message))
    if not catalog.normative_sources or any(not _source_complete(source, SourceKind.NORMATIVE) for source in catalog.normative_sources):
        issues.append((0, 'RULE_SOURCE_UNVERIFIED: complete normative evidence required'))
    validations = []
    for index, placement in enumerate(scenario.placements, start=1):
        if not placement.tie_in_levels_m and not placement.tie_in_stage_sections:
            continue
        config = next((item for item in catalog.optimizer if item.id == placement.crane_id), None)
        if config is None:
            issues.append((index, f'TIE_PLAN_CATALOG_REQUIRED: crane {index}: optimizer configuration missing'))
            continue
        try:
            finite_values = (project.pit_bottom_m, project.parapet_m, project.floors, project.tie_length_m,
                             project.tie_angle_deg, placement.x, placement.y, placement.required_hook_height_m,
                             placement.accepted_crane_height_m, config.max_free_standing_hook_height_m,
                             *placement.tie_in_levels_m, *placement.tie_in_stage_sections,
                             *(coordinate for point in project.section_building_contour for coordinate in point))
            if placement.jib_level_m is not None:
                finite_values += (placement.jib_level_m,)
            bad = next((value for value in finite_values if not isfinite(value)), None)
            if bad is not None:
                raise ValueError(f"non-finite tie input: {bad}")
            required = max(placement.required_hook_height_m,
                           (placement.jib_level_m or 0.0) if len(scenario.placements) > 1 else 0.0)
            plan = calculate_tie_in_plan(
                required, config.max_free_standing_hook_height_m,
                project.parapet_m - project.pit_bottom_m, project.floors,
                project.tie_length_m, project.tie_angle_deg,
                distance_to_polygon((placement.x, placement.y), project.site.building),
                project.section_building_contour, project.tie_ins_possible,
            )
            derived = (plan.required_height_m, plan.free_standing_height_m, plan.accepted_height_m,
                       plan.required_tie_length_m, *(stage.level_m for stage in plan.stages),
                       *(stage.accepted_height_m for stage in plan.stages))
            bad_derived = next((value for value in derived if not isfinite(value)), None)
            if bad_derived is not None:
                raise ValueError(f"non-finite tie result: {bad_derived}")
        except (ValueError, OverflowError) as exc:
            issues.append((index, f'TIE_PLAN_INVALID: crane {index}: {exc}'))
            continue
        actual_levels = tuple(placement.tie_in_levels_m)
        expected_levels = tuple(stage.level_m for stage in plan.stages)
        matches = (abs(placement.accepted_crane_height_m - plan.accepted_height_m) <= 1e-6
                   and len(actual_levels) == len(expected_levels)
                   and all(abs(actual - expected) <= 1e-6 for actual, expected in zip(actual_levels, expected_levels))
                   and tuple(placement.tie_in_stage_sections) == tuple(stage.sections_this_stage for stage in plan.stages)
                   and placement.tie_geometry_ok == plan.geometry_ok)
        if matches and plan.geometry_ok and not plan.reasons:
            validations.append((index, placement, plan, config))
        if not matches or not plan.geometry_ok or plan.reasons:
            issues.append((index, f'TIE_PLAN_MISMATCH: crane {index}: expected height {plan.accepted_height_m:g} m, '
                           f'levels {expected_levels}, sections {tuple(stage.sections_this_stage for stage in plan.stages)}; '
                           f'geometry_ok={plan.geometry_ok}; reasons={tuple(plan.reasons)}'))
    if issues or validations:
        status = (IntegrationStatus.REJECTED if result.status == IntegrationStatus.REJECTED else IntegrationStatus.EXPERT_REVIEW_REQUIRED) if issues else result.status
        engine = result.engine_result
        protocol = result.protocol
        if engine is not None and engine.verification is not None and protocol is not None:
            source = SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'tie geometry and schedule')
            checks = tuple(VerificationCheck(
                message.split(':', 1)[0], False, message,
                'complete normative evidence' if message.startswith('RULE_SOURCE_UNVERIFIED') else ('explicit operation route' if message.startswith('STAGE1_ROUTE_REQUIRED') else 'verified tie plan'),
                '', route_evidence[message][0] if message in route_evidence else None,
                route_evidence[message][1] if message in route_evidence else (f'SCENARIO-1-CRANE-{index}' if index else None),
                catalog.normative_sources if message.startswith('RULE_SOURCE_UNVERIFIED') else (route_evidence[message][2] if message in route_evidence else (source,)) + tuple(config.source for config in protocol.catalog),
                review_required=True,
            ) for index, message in issues)
            valid_checks = tuple(VerificationCheck(
                'TIE_PLAN_VERIFIED', True,
                f'height={placement.accepted_crane_height_m}; levels={tuple(placement.tie_in_levels_m)}; sections={tuple(placement.tie_in_stage_sections)}',
                f'height={plan.accepted_height_m}; levels={tuple(stage.level_m for stage in plan.stages)}; sections={tuple(stage.sections_this_stage for stage in plan.stages)}',
                '', None, f'SCENARIO-1-CRANE-{index}',
                (SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'tie geometry and schedule',
                               note=f'building_height={project.parapet_m - project.pit_bottom_m}; floors={project.floors}; tie_length={project.tie_length_m}; tie_angle={project.tie_angle_deg}; distance={distance_to_polygon((placement.x, placement.y), project.site.building)}; contour={project.section_building_contour}; permitted={project.tie_ins_possible}'),) + tuple(item.source for item in protocol.catalog),
            ) for index, placement, plan, config in validations)
            verified_status = ((VerificationStatus.INVALID if engine.verification.status == VerificationStatus.INVALID
                               else VerificationStatus.EXPERT_REVIEW_REQUIRED) if issues else engine.verification.status)
            report = VerificationReport(verified_status, engine.verification.checks + checks + valid_checks)
            protocol = build_protocol(protocol.project, protocol.catalog, protocol.placement_evaluations,
                                      protocol.solution, report, run_id=protocol.run_id,
                                      created_at=protocol.created_at, duration_seconds=protocol.duration_seconds,
                                      algorithm_version=protocol.algorithm_version)
            engine = replace(engine, accepted_solution=None if issues else engine.accepted_solution, verification=report, protocol=protocol)
        return replace(result, status=status, release_allowed=False if issues else result.release_allowed, messages=result.messages + tuple(message for _, message in issues),
                       engine_result=engine, protocol=protocol)
    return result
