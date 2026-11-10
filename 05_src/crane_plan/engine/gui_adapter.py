"""Pure conversion from the legacy desktop models to engine schema V3."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import ceil, hypot
import re

from crane_plan.geometry import point_in_polygon, polygon_centroid
from crane_plan.models import ProjectInput, ScenarioResult
from crane_plan.restricted_zones import buffered_zone_polygon

from .catalog import EPS, CraneConfigurationV3
from .operations import OperationRequest, build_operations
from .domain import (
    ConstructionStage,
    CranePlacementV3,
    LiftEndpoint,
    LiftingOperation,
    LoadSpec,
    OperationAssignment,
    OperationRouteV3,
    ProjectSolutionV3,
    ProjectV3,
    RestrictedZoneTypeV3,
    RestrictedZoneV3,
    RoutePlanningSettingsV3,
    RouteWaypointV3,
    SiteGeometry,
    SourceKind,
    SourceLocator,
    StageSolutionV3,
)


BASE_LEGACY_CONFIGURATION_ID = "LIEBHERR-130-ECB-6-60"
BASE_V3_CONFIGURATION_ID = "LIEBHERR-130-ECB-6-60-V3"


@dataclass(frozen=True)
class AdapterIssue:
    code: str
    message: str


@dataclass(frozen=True)
class AdaptedScenarioV21:
    project: ProjectV3 | None
    catalog: tuple[CraneConfigurationV3, ...]
    solution: ProjectSolutionV3 | None
    issues: tuple[AdapterIssue, ...]
    conditional_messages: tuple[str, ...] = ()


def _project_id(project: ProjectInput) -> str:
    slug = re.sub(r"[^0-9A-Za-zА-Яа-я]+", "-", f"{project.city}-{project.name}").strip("-")
    return f"GUI-{project.year}-{slug or 'PROJECT'}"


def _project_source(project: ProjectInput, locator: str, note: str = "") -> SourceLocator:
    return SourceLocator(SourceKind.PROJECT, project.name or "PROJECT", locator, note=note)


def _logistics_source(
    project: ProjectInput,
    scenario: ScenarioResult,
    work_index: int,
) -> tuple[tuple[float, float] | None, AdapterIssue | None]:
    if len(project.site.storage_zones) > 1:
        marker = f"->work-{work_index + 1}"
        for route in scenario.routes:
            match = re.search(rf"WP{work_index + 1}:storage-(\d+){re.escape(marker)}$", route.operation_id)
            if match:
                storage_index = int(match.group(1)) - 1
                if 0 <= storage_index < len(project.site.storage_zones):
                    return polygon_centroid(project.site.storage_zones[storage_index]), None
            if route.operation_id.startswith(f"OP-W{work_index + 1}-") and route.waypoints:
                source=route.waypoints[0].point
                for polygon in project.site.storage_zones:
                    if point_in_polygon(source,polygon):
                        return source,None
        return None, AdapterIssue(
            "LOGISTICS_ROUTE_NOT_SELECTED",
            f"Для точки подачи {work_index + 1} не выбран безопасный маршрут через одну из зон складирования.",
        )
    if len(project.site.storage_zones) == 1:
        return polygon_centroid(project.site.storage_zones[0]), None
    if project.site.unloading_zone:
        return polygon_centroid(project.site.unloading_zone), None
    return None, AdapterIssue(
        "LOGISTICS_SOURCE_REQUIRED",
        "Нанесите одну зону складирования либо зону разгрузки.",
    )


def _configuration_for_placement(
    crane_id: str,
    jib_length_m: float,
    catalog: tuple[CraneConfigurationV3, ...],
) -> tuple[CraneConfigurationV3 | None, AdapterIssue | None, str | None]:
    base = next((item for item in catalog if item.id == crane_id), None)
    if base is None and crane_id == BASE_LEGACY_CONFIGURATION_ID:
        base = next((item for item in catalog if item.id == BASE_V3_CONFIGURATION_ID), None)
    if base is None:
        return None, AdapterIssue(
            "CONFIGURATION_NOT_IN_V3_CATALOG",
            f"Конфигурация {crane_id} не подтверждена в каталоге V3.",
        ), None
    actual_jib = jib_length_m or base.jib_length_m
    if not any(abs(actual_jib - allowed) <= EPS for allowed in base.allowed_jib_lengths_m):
        return None, AdapterIssue(
            "JIB_LENGTH_NOT_SUPPORTED",
            f"Длина стрелы {actual_jib:g} м отсутствует в разрешённом ряду.",
        ), None
    if abs(actual_jib - base.jib_length_m) <= EPS:
        return base, None, None
    suffix = f"{actual_jib:g}"
    derived = replace(base, id=f"{base.id}@JIB-{suffix}M", jib_length_m=actual_jib)
    message = (
        f"Стрела {actual_jib:g} м проверена по консервативной грузовой характеристике "
        f"паспортной стрелы {base.jib_length_m:g} м."
    )
    return derived, None, message


def adapt_scenario_v21(
    project: ProjectInput,
    scenario: ScenarioResult,
    catalog: tuple[CraneConfigurationV3, ...],
    *,
    scenario_index: int,
    operations: tuple[OperationRequest, ...] | None = None,
    normative_sources: tuple[SourceLocator, ...] = (),
) -> AdaptedScenarioV21:
    """Convert one legacy scenario without importing or touching Tkinter."""

    issues: list[AdapterIssue] = []
    source_points: list[tuple[float, float] | None] = []
    for work_index in range(len(project.work_points)) if operations is None else ():
        source_point, logistics_issue = _logistics_source(project, scenario, work_index)
        source_points.append(source_point)
        if logistics_issue:
            issues.append(logistics_issue)
    if any(source is None for source in source_points):
        return AdaptedScenarioV21(None, (), None, tuple(issues))

    project_source = _project_source(project, "Исходные данные проекта")
    active_indices = [index for index, load in enumerate(project.loads) if load.active]
    assigned_indices = {point.load_index for point in project.work_points}
    unassigned_indices = [index for index in active_indices if index not in assigned_indices]
    requests = operations
    operations: list[LiftingOperation] = []
    for work_index, point in enumerate(project.work_points) if requests is None else ():
        source_point = source_points[work_index]
        load_indices: list[int] = []
        if point.load_index in active_indices:
            load_indices.append(point.load_index)
        load_indices.extend(index for index in unassigned_indices if index not in load_indices)
        for load_index in load_indices:
            load = project.loads[load_index]
            if project.loads_verified:
                load_sources = (
                    _project_source(
                        project,
                        f"Таблица грузов: {load.name}",
                        "Масса, оснастка и принятая высота строповки 1,5 м подтверждены пользователем.",
                    ),
                )
            else:
                load_sources = (
                    SourceLocator(
                        SourceKind.ASSUMPTION,
                        "",
                        "",
                        note=f"Типовые данные груза «{load.name}» и высота строповки 1,5 м требуют подтверждения.",
                    ),
                )
            load_spec = LoadSpec(
                id=f"LOAD-L{load_index + 1}",
                name=load.name,
                load_kg=load.load_kg,
                rigging_kg=load.rigging_kg,
                length_m=load.length_m,
                width_m=load.width_m,
                height_m=load.height_m,
                rigging_height_m=1.5,
                sources=load_sources,
            )
            operations.append(
                LiftingOperation(
                    id=f"OP-W{work_index + 1}-L{load_index + 1}",
                    name=f"{load.name} → {point.name}",
                    stage_id="MAIN_STAGE",
                    source=LiftEndpoint(source_point[0], source_point[1], 0.0),
                    destination=LiftEndpoint(point.x, point.y, point.level_m),
                    load=load_spec,
                    count=load.lifts,
                    sources=(_project_source(project, f"Точка подачи: {point.name}"),),
                )
            )

    request_work_indices: dict[str, int] = {}
    request_legacy_ids: dict[str, str] = {}
    if requests is not None:
        library = {}
        for index, load in enumerate(project.loads):
            verified = project.loads_verified and load.rigging_verified and bool(load.rigging_evidence.strip())
            evidence = (_project_source(project, f"Load {index + 1}: {load.rigging_evidence}"),) if verified else (
                SourceLocator(SourceKind.ASSUMPTION, "", "", note="Load or rigging evidence requires confirmation."),
            )
            library[f"LOAD-L{index + 1}"] = LoadSpec(
                id=f"LOAD-L{index + 1}", name=load.name, load_kg=load.load_kg,
                rigging_kg=load.rigging_kg, length_m=load.length_m, width_m=load.width_m,
                height_m=load.height_m, rigging_height_m=load.rigging_height_m, sources=evidence,
            )
        operations = list(build_operations(requests, library))
        for request, operation in zip(requests, operations):
            match = re.match(r"W(\d+)-L(\d+)-", request.request_id)
            if not match or not 1 <= int(match.group(1)) <= len(project.work_points):
                raise ValueError(f"Invalid stage 1 request identity: {request.request_id}")
            request_work_indices[operation.id] = int(match.group(1)) - 1
            request_legacy_ids[operation.id] = f"OP-W{match.group(1)}-L{match.group(2)}"

    mounting_level = max((point.level_m for point in project.work_points), default=0.0)
    duration = max(1, int(ceil(scenario.calendar_days or 1)))
    stage = ConstructionStage(
        "MAIN_STAGE",
        "Основной этап",
        1,
        duration,
        mounting_level,
        (_project_source(project, "Монтажный горизонт"),),
    )
    project_v3 = ProjectV3(
        project_id=_project_id(project),
        name=project.name,
        city=project.city,
        stages=(stage,),
        site=SiteGeometry(
            boundary=tuple(project.site.boundary),
            building=tuple(project.site.building),
            restricted_zones=tuple(
                RestrictedZoneV3(
                    zone.id,
                    zone.name,
                    RestrictedZoneTypeV3(zone.kind.value),
                    tuple(zone.polygon),
                    zone.height_m,
                    zone.horizontal_clearance_m,
                    tuple(buffered_zone_polygon(zone)),
                )
                for zone in project.site.restricted_zones
            ),
            min_crane_to_building_m=project.site.min_crane_to_building_m,
            max_crane_to_building_m=project.site.max_crane_to_building_m,
            sources=(_project_source(project, "План: границы площадки, здания и запретных зон"),) + normative_sources,
        ),
        operations=tuple(operations),
        normative_profile_id="RF-2026",
        catalog_version="3.0.0-2026-10-20",
        route_settings=RoutePlanningSettingsV3(
            project.route_angle_step_deg,
            project.route_radius_step_m,
            project.vertical_clearance_m,
            "SOZR-1.0",
        ),
    )

    protective_measures = ("PROTECTIVE_SCREEN",) if project.protective_screen_possible else ()
    placement_rows: list[CranePlacementV3] = []
    configurations: dict[str, CraneConfigurationV3] = {}
    work_to_placement: dict[int, str] = {}
    conditional_messages: list[str] = []
    for placement_index, legacy_placement in enumerate(scenario.placements, start=1):
        configuration, config_issue, conditional_message = _configuration_for_placement(
            legacy_placement.crane_id,
            legacy_placement.jib_length_m,
            catalog,
        )
        if config_issue:
            issues.append(config_issue)
            continue
        configurations[configuration.id] = configuration
        if conditional_message:
            conditional_messages.append(conditional_message)
        if len(legacy_placement.tie_in_levels_m) != len(legacy_placement.tie_in_stage_sections) or (
            legacy_placement.accepted_crane_height_m > configuration.max_free_standing_hook_height_m + EPS
            and not legacy_placement.tie_in_levels_m
        ):
            issues.append(AdapterIssue("TIE_INS_NOT_VERIFIED", "Tie schedule is incomplete and requires review."))
        if legacy_placement.tie_in_levels_m and not legacy_placement.tie_geometry_ok:
            issues.append(AdapterIssue("TIE_GEOMETRY_INVALID", "Tie geometry is not valid and requires review."))
        placement_id = f"SCENARIO-{scenario_index + 1}-CRANE-{placement_index}"
        placement_rows.append(CranePlacementV3(
            placement_id,
            "MAIN_STAGE",
            configuration.id,
            legacy_placement.x,
            legacy_placement.y,
            protective_measures,
            legacy_placement.jib_level_m
            if legacy_placement.jib_level_m is not None
            else (legacy_placement.accepted_crane_height_m or configuration.max_free_standing_hook_height_m) - configuration.jib_structural_height_m,
            legacy_placement.max_free_standing_height_m or configuration.max_free_standing_hook_height_m,
            legacy_placement.accepted_crane_height_m or configuration.max_free_standing_hook_height_m,
            tuple(legacy_placement.tie_in_levels_m),
            tuple(legacy_placement.tie_in_stage_sections),
        ))
        for work_index in legacy_placement.assigned_work_points:
            if work_index in work_to_placement:
                issues.append(AdapterIssue("WORK_POINT_ASSIGNED_TWICE", f"Точка подачи {work_index + 1} назначена двум кранам."))
            else:
                work_to_placement[work_index] = placement_id
    if not placement_rows:
        return AdaptedScenarioV21(project_v3, tuple(configurations.values()), None, tuple(issues))
    assignments_list: list[OperationAssignment] = []
    for operation in operations:
        match = re.match(r"OP-W(\d+)-L\d+", operation.id)
        work_index = request_work_indices.get(operation.id, int(match.group(1)) - 1 if match else -1)
        legacy_operation_id = request_legacy_ids.get(operation.id, operation.id)
        fixed_slot = scenario.operation_assignment_slots.get(legacy_operation_id)
        placement_id = (
            placement_rows[fixed_slot - 1].id
            if fixed_slot is not None and 1 <= fixed_slot <= len(placement_rows)
            else work_to_placement.get(work_index)
        )
        if fixed_slot is not None and not 1 <= fixed_slot <= len(placement_rows):
            issues.append(AdapterIssue("OPERATION_ASSIGNMENT_INVALID", f"Operation {legacy_operation_id} has invalid crane slot {fixed_slot}."))
            continue
        if placement_id is None:
            issues.append(AdapterIssue("WORK_POINT_NOT_ASSIGNED", f"Точка подачи {work_index + 1} не назначена ни одному крану."))
            continue
        assignments_list.append(OperationAssignment(operation.id, placement_id))
    assignments = tuple(assignments_list)
    operation_routes: list[OperationRouteV3] = []
    for operation in operations:
        match = re.match(r"OP-W(\d+)-L\d+", operation.id)
        if not match and operation.id not in request_work_indices:
            continue
        work_number = request_work_indices[operation.id] + 1 if operation.id in request_work_indices else int(match.group(1))
        legacy_operation_id = request_legacy_ids.get(operation.id, operation.id)
        fixed_slot = scenario.operation_assignment_slots.get(legacy_operation_id)
        placement_id = (
            placement_rows[fixed_slot - 1].id
            if fixed_slot is not None and 1 <= fixed_slot <= len(placement_rows)
            else work_to_placement.get(work_number - 1)
        )
        if placement_id is None:
            continue
        digest_id = "OP-" + operation.id.rsplit("-", 1)[-1] if operation.id in request_work_indices else None
        exact_ids = {operation.id, request_legacy_ids.get(operation.id), digest_id}
        exact = [route for route in scenario.routes if route.operation_id in exact_ids]
        generic = [route for route in scenario.routes
                   if route.operation_id.startswith(f"WP{work_number}:")
                   and route.operation_id.endswith(f"->work-{work_number}")]
        candidates = exact if exact else generic
        if len(candidates) > 1:
            issues.append(AdapterIssue("AMBIGUOUS_OPERATION_ROUTE", f"Multiple routes for operation {operation.id}."))
            continue
        selected = candidates[0] if candidates else None
        if selected is None:
            continue
        if ":" in selected.operation_id and "->" in selected.operation_id:
            route_name = selected.operation_id.split(":", 1)[1]
            source_id, destination_id = route_name.split("->", 1)
        else:
            source_id, destination_id = "selected-logistics", f"work-{work_number}"
        selected_waypoints = selected.waypoints
        transport_height = selected.transport_hook_height_m
        if requests is not None:
            exact_feeders = [
                route for route in scenario.routes
                if any(
                    route.operation_id.startswith(f"{identifier}:unloading->storage-")
                    for identifier in exact_ids if identifier
                )
            ]
            generic_feeders = [
                route for route in scenario.routes
                if route.operation_id.startswith(f"WP{work_number}:unloading->storage-")
            ] if source_id.startswith("storage-") else []
            feeders = exact_feeders if exact_feeders else generic_feeders
            if not feeders and not source_id.startswith("storage-"):
                feeders = []
            elif len(feeders) != 1:
                code = "AMBIGUOUS_FEEDER_ROUTE" if feeders else "FEEDER_ROUTE_REQUIRED"
                issues.append(AdapterIssue(code, f"Feeder route for operation {operation.id} is not unique."))
                continue
            if not feeders:
                operation_routes.append(
                    OperationRouteV3(
                        operation.id,
                        placement_id,
                        transport_height,
                        tuple(
                            RouteWaypointV3(
                                waypoint.x,
                                waypoint.y,
                                waypoint.hook_height_m,
                                waypoint.movement,
                            )
                            for waypoint in selected_waypoints
                        ),
                        source_id,
                        destination_id,
                    )
                )
                continue
            first_leg = feeders[0]
            if len(first_leg.waypoints) < 2 or len(selected.waypoints) < 2:
                issues.append(AdapterIssue("FEEDER_ROUTE_INVALID", f"Route legs for operation {operation.id} need at least two waypoints."))
                continue
            end, start = first_leg.waypoints[-1], selected.waypoints[0]
            tolerance = max(project.route_radius_step_m, 0.05) + EPS
            if hypot(end.x - start.x, end.y - start.y) > tolerance or abs(end.hook_height_m - start.hook_height_m) > EPS:
                issues.append(AdapterIssue("FEEDER_ROUTE_INVALID", f"Route legs for operation {operation.id} are not continuous."))
                continue
            selected_waypoints = first_leg.waypoints + selected.waypoints
            transport_height = max(transport_height, first_leg.transport_hook_height_m)
            source_id = "unloading"
        operation_routes.append(
            OperationRouteV3(
                operation.id,
                placement_id,
                transport_height,
                tuple(
                    RouteWaypointV3(
                        waypoint.x,
                        waypoint.y,
                        waypoint.hook_height_m,
                        waypoint.movement,
                    )
                    for waypoint in selected_waypoints
                ),
                source_id,
                destination_id,
            )
        )
    solution = ProjectSolutionV3(
        project_v3.project_id,
        (StageSolutionV3("MAIN_STAGE", tuple(placement_rows), assignments),),
        tuple(operation_routes),
    )
    return AdaptedScenarioV21(
        project_v3,
        tuple(configurations[key] for key in sorted(configurations)),
        solution,
        tuple(issues),
        tuple(conditional_messages),
    )
