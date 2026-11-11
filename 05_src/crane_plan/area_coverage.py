"""Analytic continuous capacity coverage for the standard-area load case."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot

from .geometry import EPS, point_in_polygon
from .models import AreaCoverageRequirement, CraneConfiguration, Point, ScenarioResult


ALGORITHM_VERSION = "POWER-DIAGRAM-COVERAGE-V1"


@dataclass(frozen=True)
class CapacityRegion:
    crane_slot: int
    center: Point
    radius_m: float


@dataclass(frozen=True)
class CoverageWitness:
    point: Point
    reason: str
    source_edge_index: int | None = None


@dataclass(frozen=True)
class AreaCoverageProof:
    covered: bool
    regions: tuple[CapacityRegion, ...]
    uncovered_witnesses: tuple[CoverageWitness, ...]
    algorithm_version: str = ALGORITHM_VERSION


def maximum_verified_radius(
    configuration: CraneConfiguration,
    total_kg: float,
) -> float | None:
    """Return the furthest chart radius whose interpolated capacity meets the load."""
    if total_kg < 0 or not configuration.capacity_curve:
        return None
    curve = sorted(configuration.capacity_curve)
    best: float | None = None
    first_radius, first_capacity = curve[0]
    if min(configuration.max_capacity_kg, first_capacity) + EPS >= total_kg:
        best = max(0.0, first_radius)
    for (r1, q1), (r2, q2) in zip(curve, curve[1:]):
        q1 = min(configuration.max_capacity_kg, q1)
        q2 = min(configuration.max_capacity_kg, q2)
        if q2 + EPS >= total_kg:
            best = r2
            continue
        if q1 + EPS >= total_kg and q2 < total_kg and abs(q2 - q1) > EPS:
            ratio = (total_kg - q1) / (q2 - q1)
            best = r1 + ratio * (r2 - r1)
    if best is None:
        return None
    return min(float(best), float(configuration.jib_length_m))


def verify_capacity_coverage(
    requirement: AreaCoverageRequirement,
    scenario: ScenarioResult,
    verified_catalog: list[CraneConfiguration] | tuple[CraneConfiguration, ...],
) -> AreaCoverageProof:
    """Prove that every point of the polygon belongs to at least one capacity disk.

    On each power-diagram cell the active squared-distance function is convex.
    Its maximum over a polygonal cell is therefore attained at a cell vertex.
    Polygon vertices, polygon/radical-axis intersections and radical-axis
    intersections form the complete deterministic witness set.
    """
    configurations = {item.id: item for item in verified_catalog}
    regions: list[CapacityRegion] = []
    missing_witnesses: list[CoverageWitness] = []
    for slot, placement in enumerate(scenario.placements, start=1):
        configuration = configurations.get(placement.crane_id)
        if configuration is None:
            missing_witnesses.append(
                CoverageWitness(requirement.polygon[0], "MISSING_CRANE_CONFIGURATION")
            )
            continue
        chart_radius = maximum_verified_radius(configuration, requirement.total_kg)
        if chart_radius is None:
            missing_witnesses.append(
                CoverageWitness(requirement.polygon[0], "CAPACITY_EXCEEDED")
            )
            continue
        erected_jib = placement.jib_length_m if placement.jib_length_m > 0 else configuration.jib_length_m
        regions.append(
            CapacityRegion(
                crane_slot=slot,
                center=(placement.x, placement.y),
                radius_m=min(chart_radius, erected_jib),
            )
        )
    if missing_witnesses or not regions:
        witnesses = missing_witnesses or [
            CoverageWitness(requirement.polygon[0], "NO_CAPACITY_REGION")
        ]
        return AreaCoverageProof(False, tuple(regions), tuple(witnesses))

    polygon = requirement.polygon
    candidates: list[tuple[Point, int | None]] = [(point, None) for point in polygon]
    axes = [_radical_axis(left, right) for index, left in enumerate(regions) for right in regions[index + 1 :]]
    axes = [axis for axis in axes if axis is not None]
    for axis in axes:
        for edge_index, (start, end) in enumerate(zip(polygon, polygon[1:] + polygon[:1])):
            intersection = _line_segment_intersection(axis, start, end)
            if intersection is not None:
                candidates.append((intersection, edge_index))
    for index, first in enumerate(axes):
        for second in axes[index + 1 :]:
            intersection = _line_intersection(first, second)
            if intersection is not None and point_in_polygon(intersection, list(polygon)):
                candidates.append((intersection, None))

    uncovered: list[CoverageWitness] = []
    seen: set[tuple[float, float]] = set()
    for point, edge_index in candidates:
        key = (round(point[0], 9), round(point[1], 9))
        if key in seen:
            continue
        seen.add(key)
        if not any(hypot(point[0] - region.center[0], point[1] - region.center[1]) <= region.radius_m + EPS for region in regions):
            uncovered.append(CoverageWitness(point, "OUTSIDE_CAPACITY_REGION", edge_index))
    return AreaCoverageProof(not uncovered, tuple(regions), tuple(uncovered))


def _radical_axis(
    first: CapacityRegion,
    second: CapacityRegion,
) -> tuple[float, float, float] | None:
    a = 2.0 * (second.center[0] - first.center[0])
    b = 2.0 * (second.center[1] - first.center[1])
    c = (
        second.center[0] ** 2
        + second.center[1] ** 2
        - second.radius_m**2
        - first.center[0] ** 2
        - first.center[1] ** 2
        + first.radius_m**2
    )
    if abs(a) <= EPS and abs(b) <= EPS:
        return None
    return a, b, c


def _line_segment_intersection(
    line: tuple[float, float, float],
    start: Point,
    end: Point,
) -> Point | None:
    a, b, c = line
    start_value = a * start[0] + b * start[1] - c
    end_value = a * end[0] + b * end[1] - c
    if abs(start_value) <= EPS:
        return start
    if abs(end_value) <= EPS:
        return end
    if start_value * end_value > 0:
        return None
    ratio = start_value / (start_value - end_value)
    return (
        start[0] + ratio * (end[0] - start[0]),
        start[1] + ratio * (end[1] - start[1]),
    )


def _line_intersection(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> Point | None:
    a1, b1, c1 = first
    a2, b2, c2 = second
    determinant = a1 * b2 - a2 * b1
    if abs(determinant) <= EPS:
        return None
    return (
        (c1 * b2 - c2 * b1) / determinant,
        (a1 * c2 - a2 * c1) / determinant,
    )
