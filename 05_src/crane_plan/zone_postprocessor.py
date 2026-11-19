"""Deterministic Stage 2 logistics proposals after technical crane placement."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from math import atan2, cos, degrees, hypot, sin

from .geometry import (
    distance,
    distance_to_polygon,
    point_in_polygon,
    polygon_centroid,
    polygon_inside_polygon,
    segments_intersect,
)
from .logistics_zones import sync_legacy_logistics
from .models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    Point,
    ProjectInput,
    ScenarioResult,
)


@dataclass(frozen=True)
class LogisticsSuggestionSettings:
    unloading_profiles: tuple[tuple[float, float, str], ...] = (
        (22.0, 7.0, "A20"),
        (19.0, 7.0, "A16"),
        (14.0, 6.0, "RIGID"),
    )
    storage_profiles: tuple[tuple[float, float, str], ...] = (
        (12.0, 6.0, "STORE-12X6"),
        (8.0, 6.0, "STORE-8X6"),
    )
    sampling_step_m: float = 2.0
    building_offset_m: float = 2.0
    tower_protection_radius_m: float = 3.0


DEFAULT_LOGISTICS_SETTINGS = LogisticsSuggestionSettings()


def _rectangle(center: Point, length: float, width: float, angle_deg: float) -> list[Point]:
    angle = angle_deg * 3.141592653589793 / 180.0
    along = (cos(angle), sin(angle))
    across = (-along[1], along[0])
    return [
        (
            center[0] + along[0] * sx * length / 2 + across[0] * sy * width / 2,
            center[1] + along[1] * sx * length / 2 + across[1] * sy * width / 2,
        )
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]


def _polygons_overlap(first: list[Point], second: list[Point]) -> bool:
    if not first or not second:
        return False
    for index, a in enumerate(first):
        b = first[(index + 1) % len(first)]
        for other_index, c in enumerate(second):
            d = second[(other_index + 1) % len(second)]
            if segments_intersect(a, b, c, d):
                return True
    return point_in_polygon(first[0], second) or point_in_polygon(second[0], first)


def _zone_identity(prefix: str, variant_id: str, kind: LogisticsZoneKind,
                   slots: tuple[int, ...], profile_id: str, polygon: list[Point]) -> str:
    payload = json.dumps({
        "variant": variant_id,
        "kind": kind.value,
        "slots": list(slots),
        "profile": profile_id,
        "polygon": [[round(x, 6), round(y, 6)] for x, y in polygon],
    }, sort_keys=True, separators=(",", ":"))
    digest = sha256(payload.encode("utf-8")).hexdigest()[:16].upper()
    return f"{prefix}-{kind.value}-{digest}"


def _valid_candidate(project: ProjectInput, scenario: ScenarioResult, polygon: list[Point],
                     slots: tuple[int, ...], settings: LogisticsSuggestionSettings) -> bool:
    if not polygon_inside_polygon(polygon, project.site.boundary):
        return False
    if _polygons_overlap(polygon, project.site.building):
        return False
    if any(_polygons_overlap(polygon, zone.polygon) for zone in project.site.restricted_zones):
        return False
    for slot in slots:
        placement = scenario.placements[slot - 1]
        center = (placement.x, placement.y)
        if any(distance(center, point) > placement.jib_length_m + 1e-9 for point in polygon):
            return False
        protection = settings.tower_protection_radius_m
        if scenario.joint_plan is not None:
            protection = max(protection, scenario.joint_plan.tower_protection_radius_m)
        if point_in_polygon(center, polygon) or distance_to_polygon(center, polygon) < protection - 1e-9:
            return False
    return True


def _edge_candidates(project: ProjectInput, scenario: ScenarioResult, *, length: float,
                     width: float, slots: tuple[int, ...], settings: LogisticsSuggestionSettings):
    building = project.site.building
    for edge_index, start in enumerate(building):
        end = building[(edge_index + 1) % len(building)]
        dx, dy = end[0] - start[0], end[1] - start[1]
        edge_length = hypot(dx, dy)
        if edge_length <= 1e-9:
            continue
        ux, uy = dx / edge_length, dy / edge_length
        angle = degrees(atan2(uy, ux))
        positions: list[float]
        if edge_length <= length:
            positions = [edge_length / 2]
        else:
            start_offset = length / 2
            count = int((edge_length - length) // settings.sampling_step_m)
            positions = [start_offset + index * settings.sampling_step_m for index in range(count + 1)]
            if positions[-1] < edge_length - start_offset - 1e-9:
                positions.append(edge_length - start_offset)
        for side in (-1.0, 1.0):
            nx, ny = -uy * side, ux * side
            for along in positions:
                edge_point = (start[0] + ux * along, start[1] + uy * along)
                center = (
                    edge_point[0] + nx * (width / 2 + settings.building_offset_m),
                    edge_point[1] + ny * (width / 2 + settings.building_offset_m),
                )
                polygon = _rectangle(center, length, width, angle)
                if _valid_candidate(project, scenario, polygon, slots, settings):
                    yield polygon, center, angle, edge_index


def _target_point(project: ProjectInput, scenario: ScenarioResult, slots: tuple[int, ...]) -> Point:
    points = []
    for slot in slots:
        placement = scenario.placements[slot - 1]
        points.extend(
            project.work_points[index].point
            for index in placement.assigned_work_points
            if 0 <= index < len(project.work_points)
        )
    return polygon_centroid(points or project.site.building)


def _best_zone(project: ProjectInput, variant_id: str, scenario: ScenarioResult,
               kind: LogisticsZoneKind, slots: tuple[int, ...], profiles,
               occupied: list[list[Point]], settings: LogisticsSuggestionSettings) -> LogisticsZone | None:
    target = _target_point(project, scenario, slots)
    entrances = [item.point for item in project.site.entrances if item.enabled]
    ranked = []
    for profile_index, (length, width, profile_id) in enumerate(profiles):
        for polygon, center, angle, edge_index in _edge_candidates(
            project, scenario, length=length, width=width, slots=slots, settings=settings,
        ):
            overlaps_existing = any(_polygons_overlap(polygon, other) for other in occupied)
            entrance_distance = min((distance(center, point) for point in entrances), default=0.0)
            identity = _zone_identity(
                "PREVIEW", variant_id, kind, slots, profile_id, polygon,
            )
            rank = (
                overlaps_existing,
                distance(center, target), entrance_distance,
                profile_index, edge_index, identity,
            )
            vehicle_polygon = []
            if kind is LogisticsZoneKind.UNLOADING:
                vehicle_length = {"A20": 20.0, "A16": 16.0, "RIGID": 12.0}[profile_id]
                vehicle_polygon = _rectangle(center, vehicle_length, 2.6, angle)
            ranked.append((rank, LogisticsZone(
                identity, kind, polygon, slots, variant_id,
                LogisticsZoneOrigin.GENERATED, profile_id, vehicle_polygon, angle,
                LogisticsZoneState.PREVIEW,
                ["LOGISTICS_ZONE_OVERLAP"] if overlaps_existing else [],
            )))
    return min(ranked, key=lambda item: item[0])[1] if ranked else None


def suggest_logistics_zones(
    project: ProjectInput,
    variant_id: str,
    scenario: ScenarioResult,
    settings: LogisticsSuggestionSettings = DEFAULT_LOGISTICS_SETTINGS,
) -> tuple[LogisticsZone, ...]:
    """Suggest zones without changing Stage 1 project or scenario state."""
    if not scenario.placements:
        return ()
    result: list[LogisticsZone] = []
    occupied: list[list[Point]] = []
    all_slots = tuple(range(1, len(scenario.placements) + 1))
    for kind, profiles in (
        (LogisticsZoneKind.UNLOADING, settings.unloading_profiles),
        (LogisticsZoneKind.STORAGE, settings.storage_profiles),
    ):
        common = _best_zone(
            project, variant_id, scenario, kind, all_slots, profiles, occupied, settings,
        )
        if common is not None:
            result.append(common)
            occupied.append(common.polygon)
            continue
        if len(all_slots) == 1:
            continue
        for slot in all_slots:
            zone = _best_zone(
                project, variant_id, scenario, kind, (slot,), profiles, occupied, settings,
            )
            if zone is not None:
                result.append(zone)
                occupied.append(zone.polygon)
    return tuple(result)


def attach_logistics_suggestions(
    project: ProjectInput,
    variant_id: str,
    scenario: ScenarioResult,
    settings: LogisticsSuggestionSettings = DEFAULT_LOGISTICS_SETTINGS,
) -> ScenarioResult:
    clone = deepcopy(scenario)
    clone.suggested_logistics_zones = list(
        suggest_logistics_zones(project, variant_id, clone, settings)
    )
    return clone


def accept_logistics_suggestions(
    project: ProjectInput,
    variant_id: str,
    scenario: ScenarioResult,
) -> tuple[LogisticsZone, ...]:
    """Persist only the selected variant's previews, leaving Stage 1 evidence untouched."""
    accepted = []
    for proposal in scenario.suggested_logistics_zones:
        if proposal.stage1_variant_id != variant_id:
            continue
        zone = deepcopy(proposal)
        zone.id = _zone_identity(
            "ZONE", variant_id, zone.kind, zone.assigned_crane_slots,
            zone.profile_id, zone.polygon,
        )
        zone.state = (
            LogisticsZoneState.WARNING if zone.warnings else LogisticsZoneState.VALID
        )
        accepted.append(zone)
    project.site.logistics_zones = accepted
    sync_legacy_logistics(project.site)
    return tuple(accepted)
