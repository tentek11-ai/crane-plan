"""Детерминированный поиск до трёх вариантов установки одного/двух кранов."""

from __future__ import annotations

from dataclasses import replace
from itertools import combinations
from math import acos, asin, atan2, ceil, cos, degrees, pi, radians, sin, sqrt

from .area_coverage import verify_capacity_coverage
from .catalog import allowed_capacity_kg
from .geometry import (
    candidate_grid, distance, distance_point_to_segment, distance_to_polygon, point_in_polygon,
    polygon_centroid, polygon_inside_polygon, segment_intersects_polygon, validate_polygon,
)
from .models import (
    AreaCoverageRequirement,
    CalculationInputMode,
    ChainPlanResult,
    CraneConfiguration,
    JointCranePlan,
    LogisticsLeg,
    Placement,
    Point,
    ProjectInput,
    RouteEndpoint,
    RouteFailure,
    RouteFailureCode,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)
from .normative import NormativeInputError, danger_zone_offset_from_outer_edge, required_hook_height
from .restricted_zones import buffered_zone_polygon, jib_may_overfly, load_may_overfly, tower_is_allowed, validate_zone
from .route_planner import OtherCraneConstraint, RoutePlannerSettings, plan_lift_route
from .service_region import verify_service_region_coverage
from .sozr import build_sozr_plan
from .tieins import calculate_tie_in_plan


JIB_STRUCTURAL_HEIGHT_M = 2.0
VERTICAL_FREE_CLEARANCE_M = 1.0
TOWER_PROTECTION_RADIUS_M = 2.0
COMBINED_TOWER_ENVELOPE_M = 2.0 + 2.0
JIB_SECTION_STEP_M = 5.0


def _valid_base(point: Point, project: ProjectInput, tower_radius_m: float = TOWER_PROTECTION_RADIUS_M) -> bool:
    site = project.site
    if not point_in_polygon(point, site.boundary):
        return False
    if point_in_polygon(point, site.building):
        return False
    # Проверяем не только ось, но и принятый защитный габарит башни.
    if distance_to_polygon(point, site.boundary) + 1e-6 < tower_radius_m:
        return False
    if any(not tower_is_allowed(zone, point, tower_radius_m) for zone in site.restricted_zones):
        return False
    d = distance_to_polygon(point, site.building)
    return max(site.min_crane_to_building_m, tower_radius_m) <= d <= site.max_crane_to_building_m


def _ray_is_clear(origin: Point, target: Point, project: ProjectInput) -> bool:
    return not any(segment_intersects_polygon(origin, target, zone) for zone in project.site.restricted_zones)


def _route_is_safe(start: Point, end: Point, project: ProjectInput, danger_offset: float) -> bool:
    if not _ray_is_clear(start,end,project):
        return False
    for index in range(31):
        ratio=index/30; point=(start[0]+(end[0]-start[0])*ratio,start[1]+(end[1]-start[1])*ratio)
        if not point_in_polygon(point,project.site.boundary):
            return False
        if not project.protective_screen_possible and distance_to_polygon(point,project.site.boundary)<danger_offset:
            return False
    return True


def _assigned_load(project: ProjectInput, wp_index: int):
    wp = project.work_points[wp_index]
    if wp.load_index < 0 or wp.load_index >= len(project.loads):
        return None
    return project.loads[wp.load_index]


def _unassigned_active_load_indices(project: ProjectInput) -> list[int]:
    assigned={
        load_index
        for wp in project.work_points
        for load_index in wp.assigned_load_indices()
        if 0 <= load_index < len(project.loads)
    }
    return [index for index,load in enumerate(project.loads) if load.active and index not in assigned]


def _loads_for_work_point(project: ProjectInput, wp_index: int):
    """Назначенный груз и консервативно все активные грузы без своей точки."""
    point = project.work_points[wp_index]
    indices = [
        index for index in point.assigned_load_indices()
        if 0 <= index < len(project.loads) and project.loads[index].active
    ]
    indices.extend(index for index in _unassigned_active_load_indices(project) if index not in indices)
    return [project.loads[index] for index in indices]


def _coverage(point: Point, config: CraneConfiguration, project: ProjectInput,
              jib_structural_height_m: float = JIB_STRUCTURAL_HEIGHT_M) -> tuple[list[int], float, float, list[str]]:
    covered: list[int] = []
    max_radius = 0.0
    max_height = 0.0
    warnings: list[str] = []
    for index, wp in enumerate(project.work_points):
        radius = distance(point, wp.point)
        if radius > config.jib_length_m:
            continue
        point_hook_height = 0.0
        point_ok = True
        point_danger_warning = False
        loads = _loads_for_work_point(project, index)
        if not loads:
            continue
        for load in loads:
            hook_height = required_hook_height(wp.level_m, load.height_m, 1.5, True)
            load_bottom = hook_height - load.rigging_height_m - load.height_m
            angle = atan2(wp.y - point[1], wp.x - point[0])
            jib_tip = (
                point[0] + config.jib_length_m * cos(angle),
                point[1] + config.jib_length_m * sin(angle),
            )
            zone_conflict = False
            for zone in project.site.restricted_zones:
                polygon = buffered_zone_polygon(zone)
                if (
                    not load_may_overfly(zone, load_bottom, project.vertical_clearance_m)
                    and point_in_polygon(wp.point, polygon)
                ) or (
                    not jib_may_overfly(
                        zone,
                        config.max_free_standing_hook_height_m - jib_structural_height_m,
                        project.vertical_clearance_m,
                    )
                    and segment_intersects_polygon(point, jib_tip, polygon)
                ):
                    zone_conflict = True
                    break
            if zone_conflict:
                point_ok = False
                break
            if allowed_capacity_kg(config, radius) + 1e-6 < load.total_kg:
                point_ok = False
                break
            if hook_height > config.max_free_standing_hook_height_m and not project.tie_ins_possible:
                point_ok = False
                warnings.append(f"{wp.name}: требуется пристёжка, но её применение не разрешено")
                break
            try:
                danger = danger_zone_offset_from_outer_edge(wp.level_m, load.largest_dimension_m)
            except NormativeInputError:
                point_ok = False
                break
            if distance_to_polygon(wp.point, project.site.boundary) < danger:
                if not project.protective_screen_possible:
                    point_ok = False
                    break
                point_danger_warning = True
            point_hook_height = max(point_hook_height, hook_height)
        if not point_ok:
            continue
        if point_danger_warning:
            warnings.append(f"{wp.name}: опасная зона выходит за площадку; требуется проект защитного ограждения")
        if point_hook_height > config.max_free_standing_hook_height_m:
            warnings.append(f"{wp.name}: высота обеспечивается пристёжками и пятиметровыми секциями башни")
        covered.append(index)
        max_radius = max(max_radius, radius)
        max_height = max(max_height, point_hook_height)
    return covered, max_radius, max_height, warnings


def _logistics_zones(project: ProjectInput) -> list[tuple[str,list[Point]]]:
    zones: list[tuple[str, list[Point]]] = []
    if project.site.unloading_zone:
        zones.append(("зона разгрузки", project.site.unloading_zone))
    zones.extend((f"зона складирования {i}", zone) for i, zone in enumerate(project.site.storage_zones, 1))
    return zones


def build_logistics_chains(
    site: SiteInput,
    work_point: WorkPoint,
    *,
    work_index: int,
) -> list[list[LogisticsLeg]]:
    work_id = f"work-{work_index + 1}"
    destination = RouteEndpoint(work_id, work_point.point, work_point.level_m, "work")
    unloading = (
        RouteEndpoint("unloading", polygon_centroid(site.unloading_zone), 0.0, "unloading")
        if site.unloading_zone
        else None
    )
    chains: list[list[LogisticsLeg]] = []
    for storage_index, polygon in enumerate(site.storage_zones, start=1):
        storage_id = f"storage-{storage_index}"
        storage = RouteEndpoint(storage_id, polygon_centroid(polygon), 0.0, "storage")
        legs: list[LogisticsLeg] = []
        if unloading is not None:
            legs.append(
                LogisticsLeg(
                    f"WP{work_index + 1}:unloading->{storage_id}",
                    "unloading",
                    "unloading",
                    "storage",
                    storage_id,
                    unloading,
                    storage,
                    work_point.load_index,
                )
            )
        legs.append(
            LogisticsLeg(
                f"WP{work_index + 1}:{storage_id}->{work_id}",
                "storage",
                storage_id,
                "work",
                work_id,
                storage,
                destination,
                work_point.load_index,
            )
        )
        chains.append(legs)
    if not site.storage_zones and unloading is not None:
        chains.append(
            [
                LogisticsLeg(
                    f"WP{work_index + 1}:unloading->{work_id}",
                    "unloading",
                    "unloading",
                    "work",
                    work_id,
                    unloading,
                    destination,
                    work_point.load_index,
                )
            ]
        )
    return chains


def evaluate_logistics_chain(
    placement: Placement,
    chain: list[LogisticsLeg],
    project: ProjectInput,
    settings: RoutePlannerSettings,
    configuration: CraneConfiguration,
    other_cranes: tuple[OtherCraneConstraint, ...] = (),
) -> ChainPlanResult:
    routes = []
    crane_point = (placement.x, placement.y)
    jib_length = placement.jib_length_m or configuration.jib_length_m
    max_hook_height = placement.accepted_crane_height_m or configuration.max_free_standing_hook_height_m
    jib_bottom = (
        placement.jib_level_m
        if placement.jib_level_m is not None
        else max_hook_height - JIB_STRUCTURAL_HEIGHT_M
    )
    for leg in chain:
        if leg.load_index < 0 or leg.load_index >= len(project.loads):
            failure = RouteFailure(RouteFailureCode.NO_PATH, "Для логистической операции не найден груз")
            return ChainPlanResult(False, routes, [failure], leg)
        load = project.loads[leg.load_index]
        for zone in project.site.restricted_zones:
            polygon = buffered_zone_polygon(zone)
            if point_in_polygon(leg.source.point, polygon) and not load_may_overfly(
                zone, leg.source.level_m, settings.vertical_clearance_m
            ):
                failure = RouteFailure(
                    RouteFailureCode.SOURCE_BLOCKED,
                    f"Центр зоны «{leg.source_id}» находится внутри опасной зоны «{zone.name}»",
                    zone_id=zone.id,
                    required_m=zone.height_m + settings.vertical_clearance_m,
                    actual_m=leg.source.level_m,
                )
                return ChainPlanResult(False, routes, [failure], leg)
            if point_in_polygon(leg.destination.point, polygon) and not load_may_overfly(
                zone, leg.destination.level_m, settings.vertical_clearance_m
            ):
                failure = RouteFailure(
                    RouteFailureCode.DESTINATION_BLOCKED,
                    f"Точка «{leg.destination_id}» находится внутри опасной зоны «{zone.name}»",
                    zone_id=zone.id,
                    required_m=zone.height_m + settings.vertical_clearance_m,
                    actual_m=leg.destination.level_m,
                )
                return ChainPlanResult(False, routes, [failure], leg)
        planned = plan_lift_route(
            crane_point,
            jib_length,
            jib_bottom,
            max_hook_height,
            load,
            leg.source,
            leg.destination,
            project,
            lambda radius: allowed_capacity_kg(configuration, radius),
            settings,
            other_cranes,
        )
        if planned.route is None:
            return ChainPlanResult(False, routes, planned.failures, leg)
        routes.append(replace(planned.route, operation_id=leg.operation_id))
    return ChainPlanResult(True, routes, [], None)


def _logistics_reach_sufficient(covered: set[int], project: ProjectInput) -> bool:
    if not project.site.unloading_zone and not project.site.storage_zones:
        return True
    storage_offset = 1 if project.site.unloading_zone else 0
    if project.site.unloading_zone and 0 not in covered:
        return False
    if project.site.storage_zones:
        return any(storage_offset + index in covered for index in range(len(project.site.storage_zones)))
    return True


def _plan_logistics_for_placement(
    placement: Placement,
    configuration: CraneConfiguration,
    project: ProjectInput,
    other_cranes: tuple[OtherCraneConstraint, ...] = (),
) -> ChainPlanResult:
    selected_routes = []
    all_failures: list[RouteFailure] = []
    failed_leg = None
    settings = RoutePlannerSettings(
        angle_step_deg=project.route_angle_step_deg,
        radius_step_m=project.route_radius_step_m,
        vertical_clearance_m=project.vertical_clearance_m,
    )
    unassigned = _unassigned_active_load_indices(project)
    for work_index in placement.assigned_work_points:
        work_point = project.work_points[work_index]
        chains = build_logistics_chains(project.site, work_point, work_index=work_index)
        if not chains:
            continue
        load_indices = [
            index for index in work_point.assigned_load_indices()
            if 0 <= index < len(project.loads) and project.loads[index].active
        ]
        load_indices.extend(index for index in unassigned if index not in load_indices)
        for load_index in load_indices:
            chain_results: list[ChainPlanResult] = []
            for chain in chains:
                operation_id = f"OP-W{work_index + 1}-L{load_index + 1}"
                load_chain = [
                    replace(
                        leg,
                        load_index=load_index,
                        operation_id=(
                            operation_id
                            if leg_index == len(chain) - 1
                            else f"{operation_id}:{leg.source_id}->{leg.destination_id}"
                        ),
                    )
                    for leg_index, leg in enumerate(chain)
                ]
                chain_results.append(
                    evaluate_logistics_chain(placement, load_chain, project, settings, configuration, other_cranes)
                )
            safe_results = [result for result in chain_results if result.safe]
            if safe_results:
                def quality(result: ChainPlanResult) -> tuple[float, float]:
                    accepted = [
                        alternative
                        for route in result.routes
                        for alternative in route.alternatives
                        if alternative.accepted
                    ]
                    clearance = min((item.min_clearance_m for item in accepted), default=0.0)
                    length = sum(item.path_length_m for item in accepted)
                    return (-clearance, length)

                selected_routes.extend(min(safe_results, key=quality).routes)
                continue
            for chain, result in zip(chains, chain_results):
                chain_name = " → ".join([chain[0].source_id] + [leg.destination_id for leg in chain])
                for failure in result.failures:
                    zone_suffix = f"; зона={failure.zone_id}" if failure.zone_id else ""
                    all_failures.append(
                        replace(
                            failure,
                            message=f"{chain_name}: {failure.message}{zone_suffix}",
                        )
                    )
                if failed_leg is None:
                    failed_leg = result.failed_leg
            return ChainPlanResult(False, selected_routes, all_failures, failed_leg)
    return ChainPlanResult(True, selected_routes, [], None)


def _other_crane_constraint(placement: Placement, routes=(), dimensions=None) -> OtherCraneConstraint:
    tower_width, jib_height = (dimensions or {}).get(
        placement.crane_id, (TOWER_PROTECTION_RADIUS_M * 2.0, JIB_STRUCTURAL_HEIGHT_M)
    )
    sectors=((placement.allowed_sector_start_deg,placement.allowed_sector_end_deg),) if placement.allowed_sector_start_deg is not None and placement.allowed_sector_end_deg is not None else ((0.0,360.0),)
    return OtherCraneConstraint(
        placement.crane_id,
        (placement.x,placement.y),
        tower_width / 2.0,
        placement.jib_level_m or placement.required_hook_height_m,
        jib_height,
        tuple(routes),
        sectors,
        placement.jib_length_m,
    )


def _logistics_coverage(point: Point, config: CraneConfiguration, project: ProjectInput) -> tuple[set[int], list[str]]:
    """Вернуть доступные данному крану узлы грузового потока."""
    zones=_logistics_zones(project); covered: set[int]=set()
    warnings: list[str] = []
    standard_mode = (
        project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
    )
    for zone_index,(name, polygon) in enumerate(zones):
        target = polygon_centroid(polygon)
        radius = distance(point, target)
        if radius > config.jib_length_m:
            continue
        zone_ok=True; zone_warnings=[]
        payloads = (
            ((project.standard_area_case.total_kg, project.standard_area_case.element_height_m),)
            if standard_mode
            else tuple(
                (load.total_kg, load.largest_dimension_m)
                for load in project.loads if load.active
            )
        )
        for payload_kg, largest_dimension_m in payloads:
            if allowed_capacity_kg(config, radius) + 1e-6 < payload_kg:
                zone_ok=False; break
            # The automatic Stage 1 unloading rectangle is intentionally
            # placed next to the site entrance.  The building-wide standard
            # case uses it only as a lifting source; applying the destination
            # danger-zone setback to that source would reject every normal
            # gate-side proposal.  Capacity at the source remains mandatory.
            if standard_mode:
                continue
            try:
                danger = danger_zone_offset_from_outer_edge(1.0, largest_dimension_m)
            except NormativeInputError:
                zone_ok=False; break
            if distance_to_polygon(target, project.site.boundary) < danger:
                if not project.protective_screen_possible:
                    zone_ok=False; break
                zone_warnings.append(f"{name}: требуется подтверждённое защитное решение по границе площадки")
        if zone_ok:
            covered.add(zone_index); warnings+=zone_warnings
    return covered, warnings


def _sample_building_contour(polygon: list[Point], spacing_m: float = 5.0) -> list[Point]:
    """Разбить весь контур здания на контрольные точки с заданным шагом."""
    if len(polygon) < 2:
        return list(polygon)
    samples: list[Point] = []
    for start, end in zip(polygon, polygon[1:] + polygon[:1]):
        edge_length = distance(start, end)
        parts = max(1, ceil(edge_length / spacing_m))
        for index in range(parts):
            ratio = index / parts
            samples.append((start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio))
    return samples


def _contour_coverage(point: Point, config: CraneConfiguration, contour: list[Point], project: ProjectInput) -> set[int]:
    standard_payload = (
        project.standard_area_case.total_kg
        if project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
        else None
    )
    covered = set()
    for index, target in enumerate(contour):
        radius = distance(point, target)
        if radius > config.jib_length_m + 1e-6:
            continue
        if standard_payload is not None and allowed_capacity_kg(config, radius) + 1e-6 < standard_payload:
            continue
        covered.add(index)
    return covered


def _standard_capacity_witness(
    project: ProjectInput,
    configs: list[CraneConfiguration],
    contour: list[Point],
    step_m: float,
    candidate_points,
    passport_dimensions,
) -> Point | None:
    """Return an uncovered contour point only when at least one legal crane base exists."""
    points = candidate_grid(project.site.boundary, step_m) if candidate_points is None else candidate_points
    dimensions = passport_dimensions or {}
    legal_base_exists = False
    covered_by_any: set[int] = set()
    for point in points:
        for config in configs:
            tower_width, _ = dimensions.get(
                config.id, (TOWER_PROTECTION_RADIUS_M * 2.0, JIB_STRUCTURAL_HEIGHT_M)
            )
            if not _valid_base(point, project, tower_width / 2.0):
                continue
            legal_base_exists = True
            covered_by_any.update(_contour_coverage(point, config, contour, project))
    if not legal_base_exists:
        return None
    uncovered = sorted(set(range(len(contour))) - covered_by_any)
    return contour[uncovered[0]] if uncovered else None


def _mounted_jib_length(required_radius_m: float, maximum_jib_m: float) -> float | None:
    """Pick the shortest erectable jib, normally in 5 m increments."""
    if required_radius_m < 0 or maximum_jib_m <= 0 or required_radius_m > maximum_jib_m + 1e-6:
        return None
    rounded = max(JIB_SECTION_STEP_M, ceil((required_radius_m - 1e-9) / JIB_SECTION_STEP_M) * JIB_SECTION_STEP_M)
    if rounded <= maximum_jib_m + 1e-6:
        return min(rounded, maximum_jib_m)
    # Some catalogues have a non-multiple full-jib length (for example 62.5 m).
    # It is retained as the passport terminal configuration.
    return maximum_jib_m


def _required_jib_length(origin: Point, targets: list[Point], config: CraneConfiguration) -> float | None:
    required = max((distance(origin, target) for target in targets), default=0.0)
    return _mounted_jib_length(required, config.jib_length_m)


def _with_tie_in_plan(placement: Placement, config: CraneConfiguration, project: ProjectInput, required_height_m: float | None = None) -> tuple[Placement | None,list[str]]:
    required=max(required_height_m or 0.0,placement.required_hook_height_m)
    if required <= 0:
        return replace(placement,max_free_standing_height_m=config.max_free_standing_hook_height_m,accepted_crane_height_m=config.max_free_standing_hook_height_m),[]
    plan=calculate_tie_in_plan(
        required,config.max_free_standing_hook_height_m,project.parapet_m-project.pit_bottom_m,project.floors,
        project.tie_length_m,project.tie_angle_deg,distance_to_polygon((placement.x,placement.y),project.site.building),
        project.section_building_contour,project.tie_ins_possible,
    )
    if plan.reasons:
        return None,plan.reasons
    enriched=replace(
        placement,max_free_standing_height_m=config.max_free_standing_hook_height_m,
        accepted_crane_height_m=plan.accepted_height_m,tie_in_levels_m=[stage.level_m for stage in plan.stages],
        tie_in_stage_sections=[stage.sections_this_stage for stage in plan.stages],total_additional_sections=plan.total_sections,
        required_tie_length_m=plan.required_tie_length_m,tie_geometry_ok=plan.geometry_ok,
        tie_nearest_floors=[stage.nearest_floor for stage in plan.stages],
    )
    warnings=[]
    if plan.stages:
        warnings.append(f"{placement.model}: {len(plan.stages)} пристёжк., {plan.total_sections} доп. секц. по 5 м; принятая высота {plan.accepted_height_m:.1f} м")
    return enriched,warnings


def _candidate_placements(project: ProjectInput, configs: list[CraneConfiguration], step_m: float,
                          candidate_points=None, passport_dimensions=None, checkpoint=None, on_evaluated=None) -> list[tuple[Placement, list[str], set[int], set[int]]]:
    result: list[tuple[Placement, list[str], set[int], set[int]]] = []
    contour = _sample_building_contour(project.site.building)
    points = candidate_grid(project.site.boundary, step_m) if candidate_points is None else candidate_points
    dimensions = passport_dimensions or {}
    for point in points:
        if checkpoint is not None and checkpoint():
            break
        for config in configs:
            if on_evaluated is not None:
                on_evaluated()
            tower_width, jib_height = dimensions.get(
                config.id, (TOWER_PROTECTION_RADIUS_M * 2.0, JIB_STRUCTURAL_HEIGHT_M)
            )
            if not _valid_base(point, project, tower_width / 2.0):
                continue
            covered, max_radius, max_height, warnings = _coverage(point, config, project, jib_height)
            if (
                project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
                and project.standard_area_case.enabled
            ):
                max_height = max(
                    max_height,
                    project.parapet_m
                    - project.pit_bottom_m
                    + project.standard_area_case.hook_allowance_m,
                )
            logistics_covered, logistics_warnings = _logistics_coverage(point, config, project)
            warnings += logistics_warnings
            contour_covered = _contour_coverage(point, config, contour, project)
            if covered or contour_covered or logistics_covered:
                if contour_covered:
                    max_radius = max(max_radius, max(distance(point, contour[index]) for index in contour_covered))
                placement=Placement(config.id, config.model, point[0], point[1], covered, max_radius, max_height, config.jib_length_m)
                placement,tie_warnings=_with_tie_in_plan(placement,config,project)
                if placement is not None:
                    result.append((placement, warnings+tie_warnings, contour_covered, logistics_covered))
    return result


def _compress_candidates(candidates):
    """Сохранить геометрически разные позиции для одинакового покрытия."""
    groups={}
    for item in candidates:
        placement,_,contour,logistics=item
        key=(placement.crane_id,tuple(placement.assigned_work_points),tuple(sorted(contour)),tuple(sorted(logistics)))
        groups.setdefault(key,[]).append(item)
    result=[]
    for items in groups.values():
        if len(items)<=12:
            result.extend(items); continue
        chosen=[]
        orders=(lambda x:x[0].x,lambda x:-x[0].x,lambda x:x[0].y,lambda x:-x[0].y,lambda x:x[0].max_radius_m)
        for key in orders:
            for item in sorted(items,key=key):
                if item not in chosen:
                    chosen.append(item); break
        stride=max(1,len(items)//7)
        for item in items[::stride]:
            if item not in chosen: chosen.append(item)
            if len(chosen)>=12: break
        result.extend(chosen)
    return result


def _pair_frontier(candidates, limit: int = 1024):
    """Small deterministic spatially diverse frontier for quadratic pairing."""
    groups = {}
    for item in _compress_candidates(candidates):
        placement = item[0]
        contour_coverage = tuple(sorted(item[2]))
        logistics_coverage = tuple(sorted(item[3]))
        groups.setdefault(
            (
                placement.crane_id,
                tuple(placement.assigned_work_points),
                contour_coverage,
                logistics_coverage,
            ),
            [],
        ).append(item)
    chosen = []
    orders = (
        lambda item: item[0].x,
        lambda item: -item[0].x,
        lambda item: item[0].y,
        lambda item: -item[0].y,
        lambda item: item[0].max_radius_m,
    )
    for key in sorted(groups):
        items = groups[key]
        for order in orders:
            item = min(items, key=order)
            if item not in chosen:
                chosen.append(item)
    chosen.sort(key=lambda item: (
        -(len(item[0].assigned_work_points) + len(item[2]) + len(item[3])),
        item[0].crane_id, item[0].x, item[0].y,
    ))
    return chosen[:limit]


def _minimal_covering_sector(origin: Point, targets: list[Point], padding_deg: float = 10.0) -> tuple[float, float]:
    """Минимальный циклический сектор, содержащий цели, с технологическим запасом."""
    if not targets:
        return 0.0, 360.0
    angles=sorted((degrees(atan2(y-origin[1],x-origin[0]))%360.0) for x,y in targets)
    if len(angles)==1:
        return (angles[0]-max(15.0,padding_deg))%360.0, (angles[0]-max(15.0,padding_deg))%360.0+2*max(15.0,padding_deg)
    gaps=[((angles[(index+1)%len(angles)]-angles[index])%360.0,index) for index in range(len(angles))]
    largest_gap,gap_index=max(gaps)
    start=angles[(gap_index+1)%len(angles)]; span=360.0-largest_gap
    if span+2*padding_deg>=360.0:
        return 0.0,360.0
    padded_start=(start-padding_deg)%360.0
    return padded_start,padded_start+span+2*padding_deg


def _radial_work_envelope(placement: Placement, project: ProjectInput, angular_step_deg: float = 5.0) -> list[tuple[float,float]]:
    """Допустимый вылет крюка зависит от направления, а не только от сектора."""
    active=[load for load in project.loads if load.active]
    max_level=max((wp.level_m for wp in project.work_points),default=max(0.0,project.parapet_m-project.pit_bottom_m))
    clearance=0.0
    if active and not project.protective_screen_possible:
        for load in active:
            try: clearance=max(clearance,danger_zone_offset_from_outer_edge(max_level,load.largest_dimension_m))
            except NormativeInputError: pass
    limit=placement.jib_length_m or placement.max_radius_m; result=[]; angle=0.0
    while angle<360.0-1e-9:
        direction=(cos(radians(angle)),sin(radians(angle))); accepted=0.0; radius=0.0
        while radius<=limit+1e-9:
            point=(placement.x+direction[0]*radius,placement.y+direction[1]*radius)
            if not point_in_polygon(point,project.site.boundary) or distance_to_polygon(point,project.site.boundary)+1e-6<clearance:
                break
            if any(point_in_polygon(point,zone) for zone in project.site.restricted_zones):
                break
            accepted=radius; radius+=0.5
        result.append((angle,min(limit,accepted))); angle+=angular_step_deg
    return result


def _circle_overlap(c1: Point, r1: float, c2: Point, r2: float, segments: int = 36) -> tuple[float,list[Point]]:
    """Площадь и полигон линзы пересечения рабочих окружностей."""
    d=distance(c1,c2)
    if d>=r1+r2 or r1<=0 or r2<=0:
        return 0.0,[]
    if d<=abs(r1-r2):
        center,radius=(c1,r1) if r1<=r2 else (c2,r2)
        polygon=[(center[0]+radius*cos(2*pi*i/segments),center[1]+radius*sin(2*pi*i/segments)) for i in range(segments)]
        return pi*radius*radius,polygon
    alpha=acos((d*d+r1*r1-r2*r2)/(2*d*r1)); beta=acos((d*d+r2*r2-r1*r1)/(2*d*r2)); theta=atan2(c2[1]-c1[1],c2[0]-c1[0])
    area=r1*r1*alpha+r2*r2*beta-.5*sqrt(max(0.0,(-d+r1+r2)*(d+r1-r2)*(d-r1+r2)*(d+r1+r2)))
    first=[(c1[0]+r1*cos(theta-alpha+2*alpha*i/segments),c1[1]+r1*sin(theta-alpha+2*alpha*i/segments)) for i in range(segments+1)]
    second=[(c2[0]+r2*cos(theta+pi-beta+2*beta*i/segments),c2[1]+r2*sin(theta+pi-beta+2*beta*i/segments)) for i in range(segments+1)]
    return area,first+second


def _prepare_joint_plan(a: Placement, b: Placement, ca: set[int], cb: set[int], la: set[int], lb: set[int], project: ProjectInput, contour: list[Point], configs: dict[str,CraneConfiguration], passport_dimensions=None, *, defer_logistics: bool = False) -> tuple[Placement,Placement,JointCranePlan] | None:
    """Разделить фронт работ и назначить предварительную противоколлизионную схему."""
    centers=[(a.x,a.y),(b.x,b.y)]
    axis_distance=distance(centers[0],centers[1]); tower_exclusions=[]
    dimensions = passport_dimensions or {}
    tower_radii = [dimensions.get(p.crane_id, (TOWER_PROTECTION_RADIUS_M * 2.0, JIB_STRUCTURAL_HEIGHT_M))[0] / 2.0 for p in (a, b)]
    jib_heights = [dimensions.get(p.crane_id, (TOWER_PROTECTION_RADIUS_M * 2.0, JIB_STRUCTURAL_HEIGHT_M))[1] for p in (a, b)]
    def direction_allowed(crane: int, target: Point) -> bool:
        other=centers[1-crane]
        return distance_point_to_segment(other,centers[crane],target) >= 5.0 + tower_radii[1-crane] - 1e-6
    # Переназначаем цели с учётом запрещённого коридора, а не только по
    # ближайшему вылету. Если оба крана заблокированы, пара недопустима.
    work_assignments=[[],[]]; contour_assignments=[[],[]]; logistics_assignments=[[],[]]
    for index,wp in enumerate(project.work_points):
        eligible=[crane for crane,placement in enumerate((a,b)) if index in placement.assigned_work_points and direction_allowed(crane,wp.point)]
        if not eligible: return None
        selected=min(eligible,key=lambda crane:distance(centers[crane],wp.point)); work_assignments[selected].append(index)
    for index,target in enumerate(contour):
        eligible=[crane for crane,covered in enumerate((ca,cb)) if index in covered and direction_allowed(crane,target)]
        if not eligible: return None
        selected=min(eligible,key=lambda crane:distance(centers[crane],target)); contour_assignments[selected].append(index)
    logistics_targets=(
        []
        if defer_logistics
        else [polygon_centroid(polygon) for _,polygon in _logistics_zones(project)]
    )
    for index,target in enumerate(logistics_targets):
        eligible=[crane for crane,covered in enumerate((la,lb)) if index in covered and direction_allowed(crane,target)]
        if not eligible: return None
        selected=min(eligible,key=lambda crane:distance(centers[crane],target)); logistics_assignments[selected].append(index)
    assigned_targets=[]
    for crane in range(2):
        assigned_targets.append(
            [project.work_points[index].point for index in work_assignments[crane]]
            +[contour[index] for index in contour_assignments[crane]]
            +[logistics_targets[index] for index in logistics_assignments[crane]]
        )
    required_radii=[max((distance(centers[index],target) for target in assigned_targets[index]),default=0.0) for index in range(2)]
    mounted_jibs=[_mounted_jib_length(required_radii[index],configs[placement.crane_id].jib_length_m) for index,placement in enumerate((a,b))]
    if any(length is None for length in mounted_jibs):
        return None
    # The lower jib must end before the 5 m working clearance around the
    # neighbouring 2 m tower envelope. If only one crane satisfies this
    # condition, that crane is assigned the lower level.
    lower_candidates=[index for index,length in enumerate(mounted_jibs) if length <= axis_distance - (5.0 + tower_radii[1-index]) + 1e-6]
    if not lower_candidates:
        return None
    lower_index=min(lower_candidates,key=lambda index:(mounted_jibs[index],index))
    higher_index=1-lower_index
    for index,(placement,other) in enumerate(((a,b),(b,a))):
        angle=degrees(atan2(other.y-placement.y,other.x-placement.x))%360.0; jib=mounted_jibs[index]
        approach_clearance = 5.0 + tower_radii[1-index]
        if jib+approach_clearance>=axis_distance:
            half=degrees(asin(min(1.0,approach_clearance/max(axis_distance,approach_clearance))))+3.0; start=(angle-half)%360.0; tower_exclusions.append((start,start+2*half))
        else:
            tower_exclusions.append((None,None))
    sectors=[_minimal_covering_sector(centers[index],assigned_targets[index]) for index in range(2)]
    active_loads=[load for load in project.loads if load.active]
    representative_height=max((load.height_m for load in active_loads),default=1.0)
    building_service_height=required_hook_height(project.parapet_m-project.pit_bottom_m,representative_height,1.5,True)
    required_heights=[]
    for crane,original in enumerate((a,b)):
        task_height=max((required_hook_height(project.work_points[index].level_m,load.height_m,1.5,True) for index in work_assignments[crane] for load in _loads_for_work_point(project,index)),default=0.0)
        if contour_assignments[crane] or logistics_assignments[crane]:
            task_height=max(task_height,building_service_height)
        required_heights.append(max(task_height,original.required_hook_height_m if work_assignments[crane] else 0.0))
    base_level=max(required_heights)+3.0
    vertical_centerline_separation=max(jib_heights)+VERTICAL_FREE_CLEARANCE_M
    levels=[0.0,0.0]
    levels[lower_index]=base_level
    levels[higher_index]=base_level+vertical_centerline_separation
    pa=replace(a,assigned_work_points=work_assignments[0],assigned_contour_points=contour_assignments[0],assigned_logistics_zones=logistics_assignments[0],max_radius_m=required_radii[0],required_hook_height_m=required_heights[0],jib_length_m=mounted_jibs[0],jib_level_m=levels[0],allowed_sector_start_deg=sectors[0][0],allowed_sector_end_deg=sectors[0][1],tower_exclusion_start_deg=tower_exclusions[0][0],tower_exclusion_end_deg=tower_exclusions[0][1])
    pb=replace(b,assigned_work_points=work_assignments[1],assigned_contour_points=contour_assignments[1],assigned_logistics_zones=logistics_assignments[1],max_radius_m=required_radii[1],required_hook_height_m=required_heights[1],jib_length_m=mounted_jibs[1],jib_level_m=levels[1],allowed_sector_start_deg=sectors[1][0],allowed_sector_end_deg=sectors[1][1],tower_exclusion_start_deg=tower_exclusions[1][0],tower_exclusion_end_deg=tower_exclusions[1][1])
    # The tie planner accepts hook heights, while ``jib_level_m`` is the
    # underside of the structural jib. Select actual supported mast heights
    # first, then separate the upper jib from the complete lower jib envelope.
    placements = [pa, pb]
    tie_warnings = [[], []]
    lower = placements[lower_index]
    lower, tie_warnings[lower_index] = _with_tie_in_plan(
        lower, configs[lower.crane_id], project,
        levels[lower_index] + jib_heights[lower_index],
    )
    if lower is None:
        return None
    placements[lower_index] = lower
    levels[lower_index] = lower.accepted_crane_height_m - jib_heights[lower_index]
    upper = placements[higher_index]
    upper, tie_warnings[higher_index] = _with_tie_in_plan(
        upper, configs[upper.crane_id], project,
        levels[lower_index] + jib_heights[lower_index]
        + VERTICAL_FREE_CLEARANCE_M + jib_heights[higher_index],
    )
    if upper is None:
        return None
    placements[higher_index] = upper
    levels[higher_index] = upper.accepted_crane_height_m - jib_heights[higher_index]
    pa, pb = [replace(placement, jib_level_m=level)
              for placement, level in zip(placements, levels)]
    wa, wb = tie_warnings
    overlap_area,overlap_polygon=_circle_overlap(centers[0],mounted_jibs[0],centers[1],mounted_jibs[1])
    vertical_separation = round(levels[higher_index] - levels[lower_index], 6)
    plan=JointCranePlan(axis_distance,5.0,sum(tower_radii),vertical_separation,higher_index+1,higher_index+1,bool(overlap_polygon),overlap_area,overlap_polygon,[
        f"К{higher_index+1} является высотным и операционным приоритетом в общей зоне.",
        f"Стрела нижнего К{lower_index+1} смонтирована длиной {mounted_jibs[lower_index]:.1f} м и не достигает защитного коридора башни К{higher_index+1}.",
        "Одновременное нахождение двух грузов в общей противоколлизионной зоне запрещено.",
        "Координатная защита блокирует запретные секторы и подход стрелы к защитному габариту соседней башни.",
        "В нерабочем положении обеспечить не менее 2 м по горизонтали и 1 м по вертикали.",
        "Предварительные отметки стрел, секций и пристёжек уточняются по башенным комбинациям и паспортам выбранных кранов.",
        *wa,*wb,
    ],max(jib_heights),max(tower_radii),sum(tower_radii),[
        f"К{lower_index+1} работает в своём секторе; К{higher_index+1} ожидает вне общей зоны.",
        f"К{lower_index+1} выходит из общей зоны и подтверждает её освобождение по радиосвязи.",
        f"К{higher_index+1} по приоритету входит в общую зону; движение К{lower_index+1} в неё заблокировано.",
        f"К{higher_index+1} выходит; ответственное лицо подтверждает освобождение и разрешает следующий цикл К{lower_index+1}.",
    ])
    return pa,pb,plan


def _operation_ledger(
    project: ProjectInput,
    placements: list[Placement],
    operation_assignment_slots: dict[str, int] | None = None,
    configurations: dict[str, CraneConfiguration] | None = None,
) -> tuple[float, int, int, list[float], float | None]:
    if not placements:
        return 0.0, 0, 0, [], None
    operation_assignment_slots = operation_assignment_slots or {}
    work_hours = [0.0 for _ in placements]
    total_lifts=0
    accounted_lifts=0
    capacity_margins: list[float] = []
    for load_index, load in enumerate(project.loads):
        if not load.active:
            continue
        explicit_points = [
            point_index for point_index, point in enumerate(project.work_points)
            if load_index in point.assigned_load_indices()
        ]
        points = explicit_points or list(range(len(project.work_points)))
        if not points:
            continue
        operation_count = len(explicit_points) if explicit_points else 1
        total_lifts += load.lifts * operation_count
        accounted_lifts += load.lifts * operation_count
        per_point_lifts = load.lifts if explicit_points else load.lifts / len(points)
        for point_index in points:
            operation_id = f"OP-W{point_index + 1}-L{load_index + 1}"
            explicit_slot = operation_assignment_slots.get(operation_id)
            if explicit_slot is not None and 1 <= explicit_slot <= len(placements):
                owner = explicit_slot - 1
            else:
                owner = next((i for i, placement in enumerate(placements)
                              if point_index in placement.assigned_work_points), 0)
            placement = placements[owner]
            wp = project.work_points[point_index]
            radius = distance((placement.x, placement.y), wp.point)
            cycle_minutes = max(8.0, 6.0 + 0.18 * radius + 0.12 * max(0.0, wp.level_m))
            work_hours[owner] += per_point_lifts * cycle_minutes / 60.0
            if configurations is not None:
                configuration = configurations.get(placement.crane_id)
                if configuration is not None:
                    allowed = allowed_capacity_kg(configuration, radius)
                    if allowed > 0:
                        capacity_margins.append(max(0.0, (allowed - load.total_kg) / allowed))
    capacity_reserve = min(capacity_margins) if capacity_margins else None
    return (max(work_hours) / (project.hours_per_day * project.utilization), total_lifts,
            accounted_lifts, work_hours, capacity_reserve)


def _duration_ledger(project: ProjectInput, placements: list[Placement],
                     operation_assignment_slots: dict[str, int] | None = None) -> tuple[float, int, int, list[float]]:
    duration, total, accounted, hours, _ = _operation_ledger(
        project, placements, operation_assignment_slots,
    )
    return duration, total, accounted, hours


def _duration(project: ProjectInput, placements: list[Placement]) -> float:
    return _duration_ledger(project,placements)[0]


def _capacity_reserve(project: ProjectInput, placements: list[Placement],
                      configurations: dict[str, CraneConfiguration],
                      operation_assignment_slots: dict[str, int] | None = None) -> float | None:
    """Return the worst proven relative Q(R) reserve for assigned operations."""
    return _operation_ledger(
        project, placements, operation_assignment_slots, configurations,
    )[4]


def recalculate_operation_metrics(
    project: ProjectInput,
    scenario: ScenarioResult,
    configurations: dict[str, CraneConfiguration],
) -> ScenarioResult:
    """Recompute duration and Q(R) evidence from final operation ownership."""
    duration, total, accounted, hours, capacity = _operation_ledger(
        project, scenario.placements, scenario.operation_assignment_slots, configurations,
    )
    return replace(
        scenario, calendar_days=duration, total_active_lifts=total,
        accounted_lifts=accounted, crane_work_hours=hours,
        capacity_reserve_ratio=capacity,
    )


def diagnose_no_solution(project: ProjectInput, configs: list[CraneConfiguration], step_m: float = 2.0) -> list[str]:
    """Объяснить пользователю, почему поиск не дал допустимого размещения."""
    reasons: list[str] = []
    if not configs:
        return ["Локальный каталог кранов пуст: добавьте проверенные конфигурации и грузовые характеристики."]
    grid = list(candidate_grid(project.site.boundary, step_m))
    valid_bases = [point for point in grid if _valid_base(point, project)]
    if not valid_bases:
        return [
            "Внутри площадки не найдено ни одной допустимой точки установки крана.",
            f"Проверьте расстояние от здания ({project.site.min_crane_to_building_m:g}-{project.site.max_crane_to_building_m:g} м), границу площадки и запретные зоны.",
        ]
    max_jib = max(config.jib_length_m for config in configs)
    max_hook = max(config.max_free_standing_hook_height_m for config in configs)
    for point_index, wp in enumerate(project.work_points, 1):
        name = wp.name or f"Точка подачи груза {point_index}"
        min_radius = min(distance(base, wp.point) for base in valid_bases)
        if min_radius > max_jib:
            reasons.append(f"{name}: минимальный достижимый вылет {min_radius:.1f} м больше максимальной стрелы в каталоге {max_jib:.1f} м.")
            continue
        for load in _loads_for_work_point(project, point_index - 1):
            hook_height = required_hook_height(wp.level_m, load.height_m, 1.5, True)
            if hook_height > max_hook and not project.tie_ins_possible:
                reasons.append(f"{name}: для груза «{load.name}» нужна высота крюка {hook_height:.1f} м, а максимум свободностоящих конфигураций {max_hook:.1f} м. Нужна пристёжка или другая башенная конфигурация.")
                continue
            best_capacity = 0.0
            best_radius = None
            for base in valid_bases:
                radius = distance(base, wp.point)
                for config in configs:
                    if radius <= config.jib_length_m and hook_height <= config.max_free_standing_hook_height_m:
                        capacity = allowed_capacity_kg(config, radius)
                        if capacity > best_capacity:
                            best_capacity, best_radius = capacity, radius
            if best_capacity + 1e-6 < load.total_kg:
                radius_text = f" при вылете {best_radius:.1f} м" if best_radius is not None else ""
                reasons.append(f"{name}: груз «{load.name}» требует {load.total_kg:.0f} кг, доступно не более {best_capacity:.0f} кг{radius_text}. Уменьшите вылет, массу/оснастку или выберите более грузоподъёмную конфигурацию.")
            try:
                danger = danger_zone_offset_from_outer_edge(wp.level_m, load.largest_dimension_m)
                available = distance_to_polygon(wp.point, project.site.boundary)
                if available < danger and not project.protective_screen_possible:
                    reasons.append(f"{name}: для груза «{load.name}» опасная зона требует {danger:.1f} м до границы, доступно {available:.1f} м. Уточните границу либо подтвердите возможность защитного ограждения.")
            except NormativeInputError as exc:
                reasons.append(f"{name}: нельзя определить опасную зону для груза «{load.name}»: {exc}")
    if not reasons:
        reasons.append("Отдельные точки подачи достижимы, но одним или двумя кранами нельзя одновременно покрыть все точки подачи и весь контур здания при текущих границах, запретах и расстояниях установки.")
        reasons.append("Попробуйте расширить допустимую зону установки, скорректировать запретные зоны или добавить другую проверенную конфигурацию крана.")
    return list(dict.fromkeys(reasons))


def optimize(project: ProjectInput, configs: list[CraneConfiguration], max_variants: int = 3, step_m: float = 2.0,
             *, candidate_points=None, passport_dimensions=None, checkpoint=None, progress=None,
             allowed_crane_counts: tuple[int, ...] = (1, 2),
             defer_logistics: bool = False) -> list[ScenarioResult]:
    if not allowed_crane_counts or len(set(allowed_crane_counts)) != len(allowed_crane_counts) or not set(allowed_crane_counts) <= {1, 2}:
        raise ValueError("allowed_crane_counts must be a non-empty unique subset of (1, 2)")
    evaluated = 0
    interrupted = False
    def notify(phase: str) -> None:
        nonlocal evaluated
        evaluated += 1
        if progress is not None:
            progress(phase, evaluated)
    def is_stopped() -> bool:
        nonlocal interrupted
        if checkpoint is not None and checkpoint():
            interrupted = True
            return True
        return False
    geometry_issues=validate_polygon(project.site.boundary,"Граница площадки")+validate_polygon(project.site.building,"Контур здания")
    # Stage 1 conservatively enforces the migrated contour geometrically, but
    # confirmation itself belongs to the strict PPRk release gate.
    for zone in project.site.restricted_zones:
        geometry_issues += validate_zone(zone, require_verified=False)
    if geometry_issues:
        return [ScenarioResult("BLOCKED",[],geometry_issues,[])]
    if not polygon_inside_polygon(project.site.building,project.site.boundary):
        return [ScenarioResult("BLOCKED",[],["Контур здания должен полностью находиться внутри границы площадки"],[])]
    if candidate_points is not None and not isinstance(candidate_points, (list, tuple)):
        candidate_points = tuple(candidate_points)
    standard_mode = (
        project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
    )
    if not standard_mode and not project.work_points:
        return [ScenarioResult("BLOCKED", [], ["Не заданы точки подачи грузов на здание"], [])]
    if not standard_mode and not project.loads:
        return [ScenarioResult("BLOCKED",[],["Не задан ни один груз"],[])]
    if not standard_mode and not any(load.active for load in project.loads):
        return [ScenarioResult("BLOCKED",[],["Ни один груз не включён в проект. Отметьте минимум один груз как используемый."],[])]
    building_height=project.parapet_m-project.pit_bottom_m
    unassigned=[project.loads[index].name for index in _unassigned_active_load_indices(project)]
    fallback_warning=("Активные грузы без отдельной точки подачи: " + ", ".join(unassigned) +
                      ". Для консервативной проверки они рассчитаны на всех нанесённых точках подачи.") if unassigned else ""
    for wp in project.work_points:
        if not point_in_polygon(wp.point,project.site.building):
            return [ScenarioResult("BLOCKED",[],[f"{wp.name}: точка подачи находится вне здания"],[])]
        if wp.load_index<0 or wp.load_index>=len(project.loads):
            return [ScenarioResult("BLOCKED",[],[f"{wp.name}: назначенный груз отсутствует"],[])]
        if not project.loads[wp.load_index].active:
            return [ScenarioResult("BLOCKED",[],[f"{wp.name}: назначен груз, исключённый из проекта. Выберите активный груз либо удалите точку подачи."],[])]
        if wp.level_m > building_height + 0.5 and not wp.special_roof_load:
            return [ScenarioResult("BLOCKED",[],[f"{wp.name}: отметка {wp.level_m:.1f} м выше верха парапета {building_height:.1f} м. Исправьте отметку либо явно отметьте специальный подъём на кровлю."],[])]
    # Граница версии 1.x: в автоматическом подборе используются башенные краны
    # Liebherr EC-B. EC-H остаются в справочнике для будущего расширения.
    ec_b_configs=[config for config in configs if "EC-B" in config.model]
    if ec_b_configs:
        configs=ec_b_configs
    candidates = _candidate_placements(project, configs, step_m, candidate_points, passport_dimensions, is_stopped,
                                       lambda: notify("placement"))
    candidate_models={placement.crane_id for placement,_,_,_ in candidates}
    all_points = set(range(len(project.work_points)))
    contour = _sample_building_contour(project.site.building)
    all_contour = set(range(len(contour)))
    all_logistics=set(range(len(_logistics_zones(project))))
    configs_by_id={config.id:config for config in configs}
    scenarios: list[ScenarioResult] = []
    route_diagnostics: list[RouteFailure] = []

    for placement, warnings, contour_covered, logistics_covered in (
        _compress_candidates(candidates) if 1 in allowed_crane_counts else ()
    ):
        if is_stopped():
            break
        if (
            set(placement.assigned_work_points) == all_points
            and contour_covered == all_contour
            and (defer_logistics or _logistics_reach_sufficient(logistics_covered, project))
        ):
            configuration = configs_by_id[placement.crane_id]
            placement=replace(
                placement,
                assigned_contour_points=sorted(all_contour),
                assigned_logistics_zones=sorted(logistics_covered),
                jib_length_m=configuration.jib_length_m,
            )
            planned = (
                ChainPlanResult(True)
                if defer_logistics
                else _plan_logistics_for_placement(placement, configuration, project)
            )
            if not planned.safe:
                route_diagnostics.extend(planned.failures)
                continue
            targets=[wp.point for wp in project.work_points]+contour+[waypoint.point for route in planned.routes for waypoint in route.waypoints]
            required_radius=max((distance((placement.x,placement.y),target) for target in targets),default=0.0)
            mounted=_mounted_jib_length(required_radius,configuration.jib_length_m)
            if mounted is not None:
                sozr_plan = build_sozr_plan(
                    "K1",
                    (placement.x, placement.y),
                    mounted,
                    project.site.restricted_zones,
                    planned.routes,
                    project,
                    (placement.allowed_sector_start_deg, placement.allowed_sector_end_deg)
                    if placement.allowed_sector_start_deg is not None and placement.allowed_sector_end_deg is not None else None,
                )
                placement=replace(
                    placement,
                    max_radius_m=required_radius,
                    jib_length_m=mounted,
                    sozr_plan=sozr_plan,
                )
                scenarios.append(ScenarioResult(
                    "PASS_WITH_CONDITIONS" if warnings else "PASS",
                    [placement],
                    [],
                    sorted(set(
                        warnings + (["Подробные маршруты подачи будут разработаны на этапе 2."] if defer_logistics else [])
                    )),
                    _duration(project, [placement]),
                    routes=planned.routes,
                ))

    # A full one-crane result set must never suppress the required two-crane
    # alternative search. The pair loop has its own deterministic bound.
    if 2 in allowed_crane_counts:
        # Pairing all grid placements is quadratic. Keep a deterministic,
        # coverage-first frontier large enough for engineering diversity.
        best_candidates = _pair_frontier(candidates)
        pair_checks = 0
        pair_limit = 5_000_000
        for (a, wa, ca, la), (b, wb, cb, lb) in combinations(best_candidates, 2):
            notify("pair")
            if is_stopped():
                break
            pair_checks += 1
            if pair_checks > pair_limit:
                if not scenarios:
                    raise ValueError("Область поиска двух кранов слишком велика для доказательного перебора. Увеличьте шаг сетки или уменьшите границу площадки; программа не выдаёт ложный отказ.")
                break
            if distance((a.x, a.y), (b.x, b.y)) < 5.0:
                continue
            if set(a.assigned_work_points) | set(b.assigned_work_points) != all_points:
                continue
            if ca | cb != all_contour:
                continue
            if not defer_logistics and la | lb != all_logistics:
                continue
            prepared=_prepare_joint_plan(
                a, b, ca, cb, la, lb, project, contour, configs_by_id,
                passport_dimensions, defer_logistics=defer_logistics,
            )
            if prepared is None:
                continue
            pa,pb,joint_plan=prepared
            if defer_logistics:
                planned_a = planned_b = ChainPlanResult(True)
            else:
                planned_a = _plan_logistics_for_placement(pa, configs_by_id[pa.crane_id], project, (_other_crane_constraint(pb, dimensions=passport_dimensions),))
                planned_b = _plan_logistics_for_placement(pb, configs_by_id[pb.crane_id], project, (_other_crane_constraint(pa,planned_a.routes,passport_dimensions),))
                if planned_b.safe:
                    planned_a = _plan_logistics_for_placement(pa, configs_by_id[pa.crane_id], project, (_other_crane_constraint(pb,planned_b.routes,passport_dimensions),))
            if not planned_a.safe or not planned_b.safe:
                route_diagnostics.extend(planned_a.failures)
                route_diagnostics.extend(planned_b.failures)
                continue
            pa = replace(
                pa,
                sozr_plan=build_sozr_plan(
                    "K1", (pa.x, pa.y), pa.jib_length_m, project.site.restricted_zones, planned_a.routes, project,
                    (pa.allowed_sector_start_deg, pa.allowed_sector_end_deg)
                    if pa.allowed_sector_start_deg is not None and pa.allowed_sector_end_deg is not None else None,
                ),
            )
            pb = replace(
                pb,
                sozr_plan=build_sozr_plan(
                    "K2", (pb.x, pb.y), pb.jib_length_m, project.site.restricted_zones, planned_b.routes, project,
                    (pb.allowed_sector_start_deg, pb.allowed_sector_end_deg)
                    if pb.allowed_sector_start_deg is not None and pb.allowed_sector_end_deg is not None else None,
                ),
            )
            warnings = sorted(set(wa + wb + [
                "Совместная работа допускается только по рассчитанным секторам, с разными уровнями стрел, координатной защитой и запретом одновременного входа двух грузов в общую зону",
                *(["Подробные маршруты подачи будут разработаны на этапе 2."] if defer_logistics else []),
            ]))
            scenarios.append(ScenarioResult(
                "PASS_WITH_CONDITIONS",
                [pa, pb],
                [],
                warnings,
                _duration(project, [pa, pb]),
                joint_plan=joint_plan,
                routes=planned_a.routes + planned_b.routes,
            ))
            if len(scenarios)>=max(24,max_variants*8):
                break

    coverage_reasons: list[str] = []
    if (
        project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
    ):
        requirement = AreaCoverageRequirement(
            id="standard-building-area",
            polygon=tuple(project.site.building),
            level_m=(
                project.parapet_m
                - project.pit_bottom_m
                + project.standard_area_case.hook_allowance_m
            ),
            total_kg=project.standard_area_case.total_kg,
            source_version=project.standard_area_case.version,
        )
        accepted_scenarios: list[ScenarioResult] = []
        unloading_sources = (
            (polygon_centroid(project.site.unloading_zone),)
            if project.site.unloading_zone
            else ()
        )
        for scenario in scenarios:
            proof = verify_capacity_coverage(requirement, scenario, configs)
            if not proof.covered:
                witness = proof.uncovered_witnesses[0]
                coverage_reasons.append(
                    "Контур здания непрерывно не покрыт по грузовой характеристике "
                    f"для {requirement.total_kg:.0f} кг; контрольная точка "
                    f"({witness.point[0]:.2f}; {witness.point[1]:.2f})."
                )
                continue
            # A source-to-building service proof only exists once an
            # unloading source has been defined.  Keep the optimizer usable
            # for the earlier geometry-only stage and let Stage 1 validation
            # require the source before release.
            if not unloading_sources:
                accepted_scenarios.append(scenario)
                continue
            service = verify_service_region_coverage(
                project, requirement, scenario, proof, unloading_sources,
            )
            if service.covered:
                accepted_scenarios.append(scenario)
                continue
            witness = service.uncovered_witnesses[0]
            coverage_reasons.append(
                "Рабочая область не соединяет зону разгрузки со всем контуром "
                f"здания; контрольная точка ({witness.point[0]:.2f}; "
                f"{witness.point[1]:.2f}), причина {witness.reason}."
            )
        scenarios = accepted_scenarios

    crane_penalty = 1000.0 if project.priority == "cost" else 20.0
    model_priority = {config.id: config.priority for config in configs}
    for scenario in scenarios:
        if fallback_warning:
            scenario.warnings.append(fallback_warning)
            scenario.status="PASS_WITH_CONDITIONS"
        duration,total_lifts,accounted_lifts,work_hours=_duration_ledger(
            project, scenario.placements, scenario.operation_assignment_slots,
        )
        scenario.calendar_days=duration
        scenario.total_active_lifts=total_lifts
        scenario.accounted_lifts=accounted_lifts
        scenario.crane_work_hours=work_hours
        scenario.capacity_reserve_ratio=_capacity_reserve(
            project, scenario.placements, configs_by_id, scenario.operation_assignment_slots,
        )
        scenario.placements=[replace(p,radial_limits_m=_radial_work_envelope(p,project)) for p in scenario.placements]
        chosen={p.crane_id for p in scenario.placements}; audit=[]
        for config in sorted(configs,key=lambda item:(item.priority,item.model)):
            if config.id in chosen: audit.append(f"{config.model}: выбран в варианте.")
            elif config.id not in candidate_models: audit.append(f"{config.model}: отклонён — нет допустимой позиции, одновременно удовлетворяющей вылету, Q(R), высоте и ограничениям.")
            else: audit.append(f"{config.model}: допустимые частичные позиции есть, но итоговый вариант уступил по полноте покрытия или целевой функции.")
        scenario.selection_audit=audit
        if project.commercial_offer_present and project.commercial_offer_daily_cost > 0:
            scenario.estimated_cost = len(scenario.placements) * (scenario.calendar_days or 0) * project.commercial_offer_daily_cost
        scenario.score = ((scenario.estimated_cost if scenario.estimated_cost is not None else len(scenario.placements) * crane_penalty) + (scenario.calendar_days or 0)
                          + sum(p.max_radius_m for p in scenario.placements) / 100.0
                          + sum(p.jib_length_m for p in scenario.placements) / 1000.0
                          + sum(model_priority[p.crane_id] for p in scenario.placements) / 100.0
                          + ((scenario.joint_plan.overlap_area_m2 / 1000.0 + 20.0 / max(scenario.joint_plan.axis_distance_m,5.0)) if scenario.joint_plan else 0.0))
    scenarios.sort(key=lambda s: s.score if s.score is not None else float("inf"))

    unique_pool: list[ScenarioResult] = []
    seen = set()
    for scenario in scenarios:
        key = tuple((p.crane_id, round(p.x, 1), round(p.y, 1)) for p in scenario.placements)
        if key not in seen:
            seen.add(key)
            unique_pool.append(scenario)
    unique = unique_pool[:max_variants]
    best_pair = next((scenario for scenario in unique_pool if len(scenario.placements) == 2), None)
    if best_pair is not None and unique and not any(len(scenario.placements) == 2 for scenario in unique):
        unique[-1] = best_pair
    reserve = next((config for config in configs if config.model.startswith("130 EC-B 8")), None)
    if reserve:
        for scenario in unique:
            if len(scenario.placements) == 1 and scenario.placements[0].model == "130 EC-B 6":
                placement = scenario.placements[0]
                covered, _, _, _ = _coverage((placement.x, placement.y), reserve, project)
                contour_covered = _contour_coverage((placement.x, placement.y), reserve, contour, project)
                logistics_covered,_=_logistics_coverage((placement.x,placement.y),reserve,project)
                if (
                    set(covered) == all_points
                    and contour_covered == all_contour
                    and (defer_logistics or _logistics_reach_sufficient(logistics_covered, project))
                ):
                    scenario.warnings.append("130 EC-B 8 также подходит в этой позиции и может быть принят как резервная 8-тонная модель")
    if not unique:
        if interrupted:
            return []
        if coverage_reasons:
            return [ScenarioResult("BLOCKED", [], list(dict.fromkeys(coverage_reasons)), [])]
        if standard_mode:
            witness = _standard_capacity_witness(
                project, configs, contour, step_m, candidate_points, passport_dimensions,
            )
            if witness is not None:
                return [ScenarioResult(
                    "BLOCKED",
                    [],
                    [
                        "Контур здания не покрыт по грузовой характеристике "
                        f"для {project.standard_area_case.total_kg:.0f} кг; контрольная точка "
                        f"({witness[0]:.2f}; {witness[1]:.2f})."
                    ],
                    [],
                )]
        if route_diagnostics:
            unique_failures = list({(item.code, item.message, item.zone_id): item for item in route_diagnostics}.values())
            return [ScenarioResult(
                "BLOCKED",
                [],
                [item.message for item in unique_failures],
                [],
                route_failures=unique_failures,
            )]
        if getattr(project, "_suppress_no_solution_diagnostics", False):
            return [ScenarioResult(
                "BLOCKED", [],
                ["Однокрановая схема проверена; допустимый вариант не найден."],
                [],
            )]
        return [ScenarioResult("BLOCKED", [], diagnose_no_solution(project, configs, step_m), [])]
    return unique
