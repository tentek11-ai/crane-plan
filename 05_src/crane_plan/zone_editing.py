"""Pure metre-space editing and validation for logistics zones."""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin

from .geometry import (
    EPS,
    distance,
    distance_to_polygon,
    point_in_polygon,
    polygon_area,
    polygon_inside_polygon,
    polygon_self_intersects,
    segments_intersect,
)
from .models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    Point,
    ProjectInput,
    ScenarioResult,
)


@dataclass(frozen=True)
class ZoneEditFrame:
    center: Point
    axis_x: Point
    axis_y: Point
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    corners: tuple[Point, Point, Point, Point]
    orientation_deg: float


@dataclass(frozen=True)
class ZoneEditValidation:
    hard_errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.hard_errors


def _dot(point: Point, axis: Point) -> float:
    return point[0] * axis[0] + point[1] * axis[1]


def _world(axis_x: Point, axis_y: Point, x: float, y: float) -> Point:
    return axis_x[0] * x + axis_y[0] * y, axis_x[1] * x + axis_y[1] * y


def _orientation(zone: LogisticsZone) -> float:
    if (
        zone.profile_id
        and zone.origin is not LogisticsZoneOrigin.LEGACY
    ):
        return float(zone.orientation_deg)
    if len(zone.polygon) < 2:
        return float(zone.orientation_deg)
    start, end = max(
        zip(zone.polygon, zone.polygon[1:] + zone.polygon[:1]),
        key=lambda edge: distance(edge[0], edge[1]),
    )
    return degrees(atan2(end[1] - start[1], end[0] - start[0]))


def editing_frame(zone: LogisticsZone) -> ZoneEditFrame:
    """Return an oriented bounding frame and four zoom-independent handles."""
    if not zone.polygon:
        raise ValueError("Логистическая зона не содержит геометрию")
    angle = _orientation(zone)
    value = radians(angle)
    axis_x = (cos(value), sin(value))
    axis_y = (-axis_x[1], axis_x[0])
    local_x = [_dot(point, axis_x) for point in zone.polygon]
    local_y = [_dot(point, axis_y) for point in zone.polygon]
    min_x, max_x = min(local_x), max(local_x)
    min_y, max_y = min(local_y), max(local_y)
    corners = tuple(
        _world(axis_x, axis_y, x, y)
        for x, y in (
            (min_x, min_y), (max_x, min_y),
            (max_x, max_y), (min_x, max_y),
        )
    )
    center = _world(axis_x, axis_y, (min_x + max_x) / 2, (min_y + max_y) / 2)
    return ZoneEditFrame(
        center, axis_x, axis_y, min_x, max_x, min_y, max_y,
        corners, angle,
    )


def translate_polygon(polygon: list[Point], delta: Point) -> list[Point]:
    return [(x + delta[0], y + delta[1]) for x, y in polygon]


def resize_zone_from_corner(
    zone: LogisticsZone,
    corner_index: int,
    target: Point,
) -> list[Point]:
    """Scale in the oriented frame while the opposite handle remains fixed."""
    if corner_index not in range(4):
        raise ValueError("Индекс углового маркера должен быть от 0 до 3")
    frame = editing_frame(zone)
    opposite_index = (corner_index + 2) % 4
    handle = frame.corners[corner_index]
    opposite = frame.corners[opposite_index]
    handle_local = (_dot(handle, frame.axis_x), _dot(handle, frame.axis_y))
    opposite_local = (_dot(opposite, frame.axis_x), _dot(opposite, frame.axis_y))
    target_local = (_dot(target, frame.axis_x), _dot(target, frame.axis_y))
    denominators = (
        handle_local[0] - opposite_local[0],
        handle_local[1] - opposite_local[1],
    )
    if abs(denominators[0]) <= EPS or abs(denominators[1]) <= EPS:
        raise ValueError("Зона имеет нулевой размер")
    scales = (
        (target_local[0] - opposite_local[0]) / denominators[0],
        (target_local[1] - opposite_local[1]) / denominators[1],
    )
    if scales[0] <= EPS or scales[1] <= EPS:
        raise ValueError("Угловой маркер нельзя переносить через противоположный угол")
    result = []
    for point in zone.polygon:
        local = (_dot(point, frame.axis_x), _dot(point, frame.axis_y))
        x = opposite_local[0] + (local[0] - opposite_local[0]) * scales[0]
        y = opposite_local[1] + (local[1] - opposite_local[1]) * scales[1]
        result.append(_world(frame.axis_x, frame.axis_y, x, y))
    return result


def _polygons_overlap(first: list[Point], second: list[Point]) -> bool:
    if len(first) < 3 or len(second) < 3:
        return False
    for index, start in enumerate(first):
        end = first[(index + 1) % len(first)]
        for other_index, other_start in enumerate(second):
            other_end = second[(other_index + 1) % len(second)]
            if segments_intersect(start, end, other_start, other_end):
                return True
    return point_in_polygon(first[0], second) or point_in_polygon(second[0], first)


def _dimensions(polygon: list[Point], orientation_deg: float) -> tuple[float, float]:
    value = radians(orientation_deg)
    axis_x = (cos(value), sin(value))
    axis_y = (-axis_x[1], axis_x[0])
    xs = [_dot(point, axis_x) for point in polygon]
    ys = [_dot(point, axis_y) for point in polygon]
    return max(xs) - min(xs), max(ys) - min(ys)


def validate_zone_edit(
    project: ProjectInput,
    zone: LogisticsZone,
    polygon: list[Point],
    scenario: ScenarioResult,
) -> ZoneEditValidation:
    """Classify hard geometry errors separately from editable Stage 2 warnings."""
    hard: list[str] = []
    warnings: list[str] = []
    geometry_invalid = (
        len(polygon) < 3
        or len(set(polygon)) < 3
        or polygon_area(polygon) <= EPS
        or polygon_self_intersects(polygon)
    )
    if geometry_invalid:
        hard.append("ZONE_GEOMETRY_INVALID")
    if not geometry_invalid and not polygon_inside_polygon(polygon, project.site.boundary):
        hard.append("ZONE_OUTSIDE_SITE")
    if not geometry_invalid and _polygons_overlap(polygon, project.site.building):
        hard.append("ZONE_INTERSECTS_BUILDING")
    if not geometry_invalid and any(
        _polygons_overlap(polygon, item.polygon)
        for item in project.site.restricted_zones
    ):
        hard.append("ZONE_INTERSECTS_RESTRICTION")

    protection = (
        scenario.joint_plan.tower_protection_radius_m
        if scenario.joint_plan is not None else 2.0
    )
    if not geometry_invalid and any(
        point_in_polygon((placement.x, placement.y), polygon)
        or distance_to_polygon((placement.x, placement.y), polygon) < protection - EPS
        for placement in scenario.placements
    ):
        hard.append("ZONE_INTERSECTS_TOWER")

    if (
        not geometry_invalid
        and zone.kind is LogisticsZoneKind.UNLOADING
        and zone.vehicle_polygon
    ):
        working = _dimensions(polygon, zone.orientation_deg)
        vehicle = _dimensions(zone.vehicle_polygon, zone.orientation_deg)
        if working[0] + EPS < vehicle[0] or working[1] + EPS < vehicle[1]:
            hard.append("UNLOADING_VEHICLE_DOES_NOT_FIT")

    assigned = [
        scenario.placements[slot - 1]
        for slot in zone.assigned_crane_slots
        if 1 <= slot <= len(scenario.placements)
    ]
    if assigned and any(
        any(distance((placement.x, placement.y), point) > placement.jib_length_m + EPS
            for point in polygon)
        for placement in assigned
    ):
        warnings.append("ZONE_OUTSIDE_ASSIGNED_RADIUS")
    if not geometry_invalid and any(
        item.id != zone.id and _polygons_overlap(polygon, item.polygon)
        for item in project.site.logistics_zones
    ):
        warnings.append("LOGISTICS_ZONE_OVERLAP")
    if zone.kind is LogisticsZoneKind.UNLOADING and not scenario.routes:
        warnings.append("LOGISTICS_ROUTE_UNCONFIRMED")
    return ZoneEditValidation(tuple(hard), tuple(warnings))

