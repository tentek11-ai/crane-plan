"""Connected safe service-region proof for standard-area crane work."""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, pi, sin

from .area_coverage import AreaCoverageProof, CoverageWitness
from .geometry import (
    EPS,
    normalize_angular_sector,
    point_in_polygon,
    polygon_centroid,
    segment_intersects_polygon_exact,
    segments_intersect,
)
from .models import AreaCoverageRequirement, Point, ProjectInput, ScenarioResult
from .restricted_zones import buffered_zone_polygon, load_may_overfly


ALGORITHM_VERSION = "CONNECTED-VISIBILITY-REGION-V1"


@dataclass(frozen=True)
class ServiceRegionProof:
    covered: bool
    preliminary: bool
    crane_region_contours: tuple[tuple[Point, ...], ...]
    uncovered_witnesses: tuple[CoverageWitness, ...]
    warning_codes: tuple[str, ...]
    algorithm_version: str = ALGORITHM_VERSION


def verify_service_region_coverage(
    project: ProjectInput,
    requirement: AreaCoverageRequirement,
    scenario: ScenarioResult,
    capacity_proof: AreaCoverageProof,
    unloading_sources: tuple[Point, ...],
) -> ServiceRegionProof:
    preliminary = not project.restricted_zones_confirmed
    warning_codes = ("RESTRICTED_ZONES_UNCONFIRMED",) if preliminary else ()
    contours = tuple(_circle(region.center, region.radius_m) for region in capacity_proof.regions)
    if not capacity_proof.covered:
        return ServiceRegionProof(
            False, preliminary, contours, capacity_proof.uncovered_witnesses, warning_codes
        )
    if not unloading_sources:
        return ServiceRegionProof(
            False,
            preliminary,
            contours,
            (CoverageWitness(requirement.polygon[0], "UNLOADING_SOURCE_MISSING"),),
            warning_codes,
        )

    load_bottom_m = (
        requirement.level_m
        - project.standard_area_case.rigging_height_m
        - project.standard_area_case.element_height_m
    )
    obstacles = tuple(
        tuple(buffered_zone_polygon(zone))
        for zone in project.site.restricted_zones
        if not load_may_overfly(zone, load_bottom_m, project.vertical_clearance_m)
    )
    for obstacle in obstacles:
        if _polygons_intersect(requirement.polygon, obstacle):
            return ServiceRegionProof(
                False,
                preliminary,
                contours,
                (CoverageWitness(requirement.polygon[0], "BUILDING_INTERSECTS_RESTRICTED_ZONE"),),
                warning_codes,
            )

    targets = list(requirement.polygon)
    centroid = polygon_centroid(list(requirement.polygon))
    if point_in_polygon(centroid, list(requirement.polygon)):
        targets.append(centroid)
    placements = scenario.placements
    for target in targets:
        target_reachable = False
        for region in capacity_proof.regions:
            placement = placements[region.crane_slot - 1]
            if not _inside_crane_region(target, region.center, region.radius_m, placement):
                continue
            for source in unloading_sources:
                if not _inside_crane_region(source, region.center, region.radius_m, placement):
                    continue
                if _visible_path_exists(
                    source,
                    target,
                    region.center,
                    region.radius_m,
                    tuple(project.site.boundary),
                    obstacles,
                    placement,
                ):
                    target_reachable = True
                    break
            if target_reachable:
                break
        if not target_reachable:
            return ServiceRegionProof(
                False,
                preliminary,
                contours,
                (CoverageWitness(target, "DISCONNECTED_FROM_UNLOADING"),),
                warning_codes,
            )
    return ServiceRegionProof(True, preliminary, contours, (), warning_codes)


def _inside_crane_region(point, center, radius, placement) -> bool:
    if hypot(point[0] - center[0], point[1] - center[1]) > radius + EPS:
        return False
    if placement.allowed_sector_start_deg is None or placement.allowed_sector_end_deg is None:
        return True
    start, _, sweep = normalize_angular_sector(
        placement.allowed_sector_start_deg, placement.allowed_sector_end_deg
    )
    angle = degrees(atan2(point[1] - center[1], point[0] - center[0])) % 360.0
    return sweep >= 360.0 - EPS or (angle - start) % 360.0 <= sweep + EPS


def _visible_path_exists(source, target, center, radius, site, obstacles, placement) -> bool:
    if not point_in_polygon(source, list(site)) or not point_in_polygon(target, list(site)):
        return False
    if any(point_in_polygon(source, list(item)) or point_in_polygon(target, list(item)) for item in obstacles):
        return False
    nodes = [source, target]
    for obstacle in obstacles:
        nodes.extend(
            point
            for point in obstacle
            if point_in_polygon(point, list(site))
            and _inside_crane_region(point, center, radius, placement)
        )
    adjacency = [[] for _ in nodes]
    for left in range(len(nodes)):
        for right in range(left + 1, len(nodes)):
            if _segment_is_free(nodes[left], nodes[right], center, radius, site, obstacles, placement):
                adjacency[left].append(right)
                adjacency[right].append(left)
    pending = [0]
    visited = {0}
    while pending:
        current = pending.pop()
        if current == 1:
            return True
        for neighbor in adjacency[current]:
            if neighbor not in visited:
                visited.add(neighbor)
                pending.append(neighbor)
    return False


def _segment_is_free(start, end, center, radius, site, obstacles, placement) -> bool:
    if not _inside_crane_region(start, center, radius, placement):
        return False
    if not _inside_crane_region(end, center, radius, placement):
        return False
    midpoint = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    if not point_in_polygon(midpoint, list(site)):
        return False
    for obstacle in obstacles:
        if segment_intersects_polygon_exact(start, end, list(obstacle), boundary_is_collision=False):
            return False
    return True


def _polygons_intersect(first, second) -> bool:
    if any(point_in_polygon(point, list(second)) for point in first):
        return True
    if any(point_in_polygon(point, list(first)) for point in second):
        return True
    return any(
        segments_intersect(a, b, c, d)
        for a, b in zip(first, first[1:] + first[:1])
        for c, d in zip(second, second[1:] + second[:1])
    )


def _circle(center: Point, radius: float, sides: int = 72) -> tuple[Point, ...]:
    return tuple(
        (
            center[0] + radius * cos(2.0 * pi * index / sides),
            center[1] + radius * sin(2.0 * pi * index / sides),
        )
        for index in range(sides)
    )
