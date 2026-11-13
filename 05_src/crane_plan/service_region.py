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


ALGORITHM_VERSION = "CONNECTED-VISIBILITY-REGION-V2"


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
    warning_codes = ["RESTRICTED_ZONES_UNCONFIRMED"] if preliminary else []
    contours = tuple(_circle(region.center, region.radius_m) for region in capacity_proof.regions)
    if not capacity_proof.covered:
        return ServiceRegionProof(
            False, preliminary, contours, capacity_proof.uncovered_witnesses, tuple(warning_codes)
        )
    if not unloading_sources:
        return ServiceRegionProof(
            False,
            preliminary,
            contours,
            (CoverageWitness(requirement.polygon[0], "UNLOADING_SOURCE_MISSING"),),
            tuple(warning_codes),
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
                tuple(warning_codes),
            )

    targets = list(requirement.polygon)
    for region in capacity_proof.regions:
        placement = scenario.placements[region.crane_slot - 1]
        targets.extend(
            _boundary_witnesses(
                requirement.polygon, region.center, region.radius_m, placement,
            )
        )
    centroid = polygon_centroid(list(requirement.polygon))
    if point_in_polygon(centroid, list(requirement.polygon)):
        targets.append(centroid)
    placements = scenario.placements
    transfer_used = False
    for target in targets:
        target_reachable, target_uses_transfer = _target_reachable_through_regions(
            target,
            unloading_sources,
            capacity_proof.regions,
            placements,
            tuple(project.site.boundary),
            obstacles,
        )
        if not target_reachable:
            return ServiceRegionProof(
                False,
                preliminary,
                contours,
                (CoverageWitness(target, "DISCONNECTED_FROM_UNLOADING"),),
                tuple(warning_codes),
            )
        transfer_used = transfer_used or target_uses_transfer
    if transfer_used:
        warning_codes.append("MULTI_CRANE_TRANSFER_REQUIRED")
    return ServiceRegionProof(True, preliminary, contours, (), tuple(warning_codes))


def _target_reachable_through_regions(
    target: Point,
    sources: tuple[Point, ...],
    regions,
    placements,
    site: tuple[Point, ...],
    obstacles,
) -> tuple[bool, bool]:
    pending: list[tuple[int, Point, bool]] = []
    visited: set[tuple[int, float, float]] = set()
    for source in sources:
        for index, region in enumerate(regions):
            placement = placements[region.crane_slot - 1]
            if _inside_crane_region(source, region.center, region.radius_m, placement):
                pending.append((index, source, False))
    while pending:
        region_index, entry, used_transfer = pending.pop()
        key = (region_index, round(entry[0], 6), round(entry[1], 6))
        if key in visited:
            continue
        visited.add(key)
        region = regions[region_index]
        placement = placements[region.crane_slot - 1]
        if (
            _inside_crane_region(target, region.center, region.radius_m, placement)
            and _visible_path_exists(
                entry, target, region.center, region.radius_m,
                site, obstacles, placement,
            )
        ):
            return True, used_transfer
        for other_index, other in enumerate(regions):
            if other_index == region_index:
                continue
            other_placement = placements[other.crane_slot - 1]
            for transfer in _region_transfer_points(
                region, placement, other, other_placement,
            ):
                if _visible_path_exists(
                    entry, transfer, region.center, region.radius_m,
                    site, obstacles, placement,
                ):
                    pending.append((other_index, transfer, True))
    return False, False


def _region_transfer_points(first, first_placement, second, second_placement) -> tuple[Point, ...]:
    dx = second.center[0] - first.center[0]
    dy = second.center[1] - first.center[1]
    distance = hypot(dx, dy)
    candidates: list[Point] = []
    if distance <= EPS:
        candidates.append(first.center)
    elif distance <= first.radius_m + second.radius_m + EPS:
        start = max(0.0, (distance - second.radius_m) / distance)
        end = min(1.0, first.radius_m / distance)
        if start <= end + EPS:
            ratio = (start + end) / 2.0
            candidates.append((first.center[0] + dx * ratio, first.center[1] + dy * ratio))
        along = (
            first.radius_m**2 - second.radius_m**2 + distance**2
        ) / (2.0 * distance)
        height_squared = first.radius_m**2 - along**2
        if height_squared >= -EPS:
            height = max(0.0, height_squared) ** 0.5
            base = (
                first.center[0] + dx * along / distance,
                first.center[1] + dy * along / distance,
            )
            offset = (-dy * height / distance, dx * height / distance)
            candidates.extend((
                (base[0] + offset[0], base[1] + offset[1]),
                (base[0] - offset[0], base[1] - offset[1]),
            ))
    return tuple(
        point for point in candidates
        if _inside_crane_region(point, first.center, first.radius_m, first_placement)
        and _inside_crane_region(point, second.center, second.radius_m, second_placement)
    )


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
    nodes.extend(
        point for point in site
        if _inside_crane_region(point, center, radius, placement)
    )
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
    parameters = {0.0, 1.0}
    for left, right in zip(site, site[1:] + site[:1]):
        value = _segment_intersection_parameter(start, end, left, right)
        if value is not None:
            parameters.add(value)
    parameters.update(_sector_ray_parameters(start, end, center, placement))
    ordered = sorted(parameters)
    for left, right in zip(ordered, ordered[1:]):
        ratio = (left + right) / 2.0
        witness = _interpolate(start, end, ratio)
        if not point_in_polygon(witness, list(site)):
            return False
        if not _inside_crane_region(witness, center, radius, placement):
            return False
    for obstacle in obstacles:
        if segment_intersects_polygon_exact(start, end, list(obstacle), boundary_is_collision=False):
            return False
    return True


def _boundary_witnesses(polygon, center, radius, placement) -> tuple[Point, ...]:
    """Partition every building edge where crane-region membership can change."""
    result: list[Point] = []
    for start, end in zip(polygon, polygon[1:] + polygon[:1]):
        parameters = {0.0, 1.0}
        parameters.update(_circle_parameters(start, end, center, radius))
        parameters.update(_sector_ray_parameters(start, end, center, placement))
        ordered = sorted(parameters)
        result.extend(_interpolate(start, end, value) for value in ordered)
        result.extend(
            _interpolate(start, end, (left + right) / 2.0)
            for left, right in zip(ordered, ordered[1:])
            if right - left > EPS
        )
    return tuple(result)


def _interpolate(start: Point, end: Point, ratio: float) -> Point:
    return (
        start[0] + (end[0] - start[0]) * ratio,
        start[1] + (end[1] - start[1]) * ratio,
    )


def _circle_parameters(start: Point, end: Point, center: Point, radius: float) -> tuple[float, ...]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    fx, fy = start[0] - center[0], start[1] - center[1]
    a = dx * dx + dy * dy
    if a <= EPS:
        return ()
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - radius * radius
    discriminant = b * b - 4.0 * a * c
    if discriminant < -EPS:
        return ()
    root = max(discriminant, 0.0) ** 0.5
    return tuple(
        value for value in ((-b - root) / (2.0 * a), (-b + root) / (2.0 * a))
        if EPS < value < 1.0 - EPS
    )


def _sector_ray_parameters(start: Point, end: Point, center: Point, placement) -> tuple[float, ...]:
    if placement.allowed_sector_start_deg is None or placement.allowed_sector_end_deg is None:
        return ()
    first, second, sweep = normalize_angular_sector(
        placement.allowed_sector_start_deg, placement.allowed_sector_end_deg,
    )
    if sweep >= 360.0 - EPS:
        return ()
    return tuple(
        value
        for angle in (first, second)
        for value in (_segment_ray_parameter(start, end, center, angle),)
        if value is not None
    )


def _segment_ray_parameter(start: Point, end: Point, origin: Point, angle_deg: float) -> float | None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    ray_x, ray_y = cos(angle_deg * pi / 180.0), sin(angle_deg * pi / 180.0)
    denominator = dx * ray_y - dy * ray_x
    if abs(denominator) <= EPS:
        return None
    ox, oy = origin[0] - start[0], origin[1] - start[1]
    segment_ratio = (ox * ray_y - oy * ray_x) / denominator
    ray_ratio = (ox * dy - oy * dx) / denominator
    if EPS < segment_ratio < 1.0 - EPS and ray_ratio >= -EPS:
        return segment_ratio
    return None


def _segment_intersection_parameter(
    start: Point, end: Point, left: Point, right: Point,
) -> float | None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    ex, ey = right[0] - left[0], right[1] - left[1]
    denominator = dx * ey - dy * ex
    if abs(denominator) <= EPS:
        return None
    ox, oy = left[0] - start[0], left[1] - start[1]
    segment_ratio = (ox * ey - oy * ex) / denominator
    edge_ratio = (ox * dy - oy * dx) / denominator
    if EPS < segment_ratio < 1.0 - EPS and -EPS <= edge_ratio <= 1.0 + EPS:
        return segment_ratio
    return None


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
