"""Build one deterministic graphical SOZR model per crane."""

from __future__ import annotations

from math import atan2, degrees, hypot

from .geometry import EPS, distance, segment_circle_intersections
from .models import (
    LiftRoute,
    Point,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    SOZRContour,
    SOZRPlan,
    SOZRPoint,
    SOZRRestrictionClass,
)
from .restricted_zones import buffered_zone_polygon


ALGORITHM_VERSION = "SOZR-1.0"


def bearing_from_north_clockwise(origin: Point, point: Point) -> float:
    dx, dy = point[0] - origin[0], point[1] - origin[1]
    return round(degrees(atan2(dx, dy)) % 360.0, 9)


def _restriction(zone: RestrictedZone) -> tuple[SOZRRestrictionClass, str]:
    if zone.kind is RestrictedZoneKind.HEIGHT_OBSTACLE:
        return (
            SOZRRestrictionClass.CONDITIONAL,
            f"Проход разрешён только при нижней отметке груза и стрелы не ниже {zone.height_m + 3.0:g} м",
        )
    if zone.kind is RestrictedZoneKind.LOAD_PROHIBITED:
        return (
            SOZRRestrictionClass.PERMANENT,
            "Пронос груза запрещён; проход пустой стрелы проверяется по высоте",
        )
    return SOZRRestrictionClass.PERMANENT, "Постоянный полный запрет"


def _segment_intersection(a: Point, b: Point, c: Point, d: Point) -> Point | None:
    ab = (b[0] - a[0], b[1] - a[1])
    cd = (d[0] - c[0], d[1] - c[1])
    denominator = ab[0] * cd[1] - ab[1] * cd[0]
    if abs(denominator) <= EPS:
        return None
    ac = (c[0] - a[0], c[1] - a[1])
    t = (ac[0] * cd[1] - ac[1] * cd[0]) / denominator
    u = (ac[0] * ab[1] - ac[1] * ab[0]) / denominator
    if -EPS <= t <= 1.0 + EPS and -EPS <= u <= 1.0 + EPS:
        return (a[0] + t * ab[0], a[1] + t * ab[1])
    return None


def _prefix(crane_id: str) -> str:
    if crane_id.startswith("К"):
        return crane_id
    digits = "".join(character for character in crane_id if character.isdigit())
    return f"К{digits}" if digits else f"К{crane_id}"


def build_sozr_plan(
    crane_id: str,
    crane_point: Point,
    technical_radius_m: float,
    zones: list[RestrictedZone],
    routes: list[LiftRoute],
    project: ProjectInput,
) -> SOZRPlan:
    del project  # Reserved for site-boundary and joint-crane restrictions.
    contours: list[SOZRContour] = []
    candidates: list[tuple[Point, SOZRRestrictionClass, str, float, str]] = []
    by_class: dict[SOZRRestrictionClass, list[tuple[RestrictedZone, list[Point], str]]] = {
        SOZRRestrictionClass.PERMANENT: [],
        SOZRRestrictionClass.CONDITIONAL: [],
    }
    for zone in zones:
        polygon = buffered_zone_polygon(zone)
        restriction_class, condition = _restriction(zone)
        by_class[restriction_class].append((zone, polygon, condition))
        if any(distance(crane_point, point) <= technical_radius_m + EPS for point in polygon) or any(
            segment_circle_intersections(
                polygon[index], polygon[(index + 1) % len(polygon)], crane_point, technical_radius_m
            )
            for index in range(len(polygon))
        ):
            contours.append(
                SOZRContour(
                    zone.id,
                    tuple(polygon),
                    restriction_class,
                    zone.height_m,
                    condition,
                )
            )
        for point in polygon:
            if distance(crane_point, point) <= technical_radius_m + EPS:
                candidates.append((point, restriction_class, zone.id, zone.height_m, condition))
        for index in range(len(polygon)):
            for point in segment_circle_intersections(
                polygon[index], polygon[(index + 1) % len(polygon)], crane_point, technical_radius_m
            ):
                candidates.append((point, restriction_class, zone.id, zone.height_m, condition))

    for permanent_zone, permanent, _ in by_class[SOZRRestrictionClass.PERMANENT]:
        for conditional_zone, conditional, _ in by_class[SOZRRestrictionClass.CONDITIONAL]:
            for p_index in range(len(permanent)):
                for c_index in range(len(conditional)):
                    point = _segment_intersection(
                        permanent[p_index],
                        permanent[(p_index + 1) % len(permanent)],
                        conditional[c_index],
                        conditional[(c_index + 1) % len(conditional)],
                    )
                    if point is not None and distance(crane_point, point) <= technical_radius_m + EPS:
                        candidates.append(
                            (
                                point,
                                SOZRRestrictionClass.PERMANENT,
                                f"{permanent_zone.id}/{conditional_zone.id}",
                                max(permanent_zone.height_m, conditional_zone.height_m),
                                "Переход постоянного ограничения в условное высотное",
                            )
                        )

    unique: dict[tuple[int, int, str, str], tuple[Point, SOZRRestrictionClass, str, float, str]] = {}
    for candidate in candidates:
        point, restriction_class, zone_id, _, condition = candidate
        key = (
            round(point[0] * 1_000_000),
            round(point[1] * 1_000_000),
            zone_id,
            condition,
        )
        unique[key] = candidate
    ordered = sorted(
        unique.values(),
        key=lambda item: (
            bearing_from_north_clockwise(crane_point, item[0]),
            distance(crane_point, item[0]),
            item[1].value,
            item[2],
        ),
    )
    prefix = _prefix(crane_id)
    points = tuple(
        SOZRPoint(
            f"{prefix}-{index}",
            point[0],
            point[1],
            bearing_from_north_clockwise(crane_point, point),
            round(hypot(point[0] - crane_point[0], point[1] - crane_point[1]), 9),
            restriction_class,
            zone_id,
            zone_height,
            condition,
        )
        for index, (point, restriction_class, zone_id, zone_height, condition) in enumerate(ordered, start=1)
    )
    return SOZRPlan(
        crane_id,
        technical_radius_m,
        tuple(contour for contour in contours if contour.restriction_class is SOZRRestrictionClass.PERMANENT),
        tuple(contour for contour in contours if contour.restriction_class is SOZRRestrictionClass.CONDITIONAL),
        points,
        tuple(routes),
        ALGORITHM_VERSION,
        crane_point[0],
        crane_point[1],
    )
