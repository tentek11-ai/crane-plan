"""Базовая 2D-геометрия для расчёта площадки."""

from __future__ import annotations

from math import hypot

from .models import Point


EPS = 1e-9


def distance(a: Point, b: Point) -> float:
    return hypot(a[0] - b[0], a[1] - b[1])


def point_in_polygon(point: Point, polygon: list[Point], include_boundary: bool = True) -> bool:
    if len(polygon) < 3:
        return False
    x, y = point
    inside = False
    for i, a in enumerate(polygon):
        b = polygon[(i + 1) % len(polygon)]
        if distance_point_to_segment(point, a, b) <= EPS:
            return include_boundary
        if (a[1] > y) != (b[1] > y):
            x_cross = (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]
            if x < x_cross:
                inside = not inside
    return inside


def distance_point_to_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if length_sq <= EPS:
        return distance(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_sq))
    return distance(p, (a[0] + t * dx, a[1] + t * dy))


def distance_to_polygon(point: Point, polygon: list[Point]) -> float:
    if len(polygon) < 2:
        return float("inf")
    return min(distance_point_to_segment(point, polygon[i], polygon[(i + 1) % len(polygon)]) for i in range(len(polygon)))


def polygon_bounds(polygon: list[Point]) -> tuple[float, float, float, float]:
    return min(x for x, _ in polygon), min(y for _, y in polygon), max(x for x, _ in polygon), max(y for _, y in polygon)


def polygon_centroid(polygon: list[Point]) -> Point:
    if not polygon:
        raise ValueError("Пустой полигон")
    return sum(x for x, _ in polygon) / len(polygon), sum(y for _, y in polygon) / len(polygon)


def circle_inside_polygon(center: Point, radius: float, polygon: list[Point]) -> bool:
    return point_in_polygon(center, polygon) and distance_to_polygon(center, polygon) + EPS >= radius


def candidate_grid(boundary: list[Point], step_m: float = 2.0) -> list[Point]:
    min_x, min_y, max_x, max_y = polygon_bounds(boundary)
    result: list[Point] = []
    y = min_y
    while y <= max_y + EPS:
        x = min_x
        while x <= max_x + EPS:
            p = (round(x, 6), round(y, 6))
            if point_in_polygon(p, boundary):
                result.append(p)
            x += step_m
        y += step_m
    return result
