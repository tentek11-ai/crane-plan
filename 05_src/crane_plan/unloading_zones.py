"""Deterministic entrance-based unloading-zone proposals."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import cos, degrees, hypot, radians, sin

from .geometry import (
    EPS,
    distance_point_to_segment,
    point_in_polygon,
    polygon_inside_polygon,
    segments_intersect,
    validate_polygon,
)
from .calculation_models import Stage1Issue
from .models import (
    AccessCheckStatus,
    Point,
    ProposalOrigin,
    ProjectInput,
    RestrictedZoneKind,
    SiteEntrance,
    SiteInput,
    UnloadingZoneProposal,
    UnloadingMode,
)


@dataclass(frozen=True)
class VehicleProfile:
    id: str
    name: str
    vehicle_length_m: float
    vehicle_width_m: float
    working_length_m: float
    working_width_m: float


DEFAULT_VEHICLE_PROFILES = (
    VehicleProfile("A20", "Автопоезд 20 м", 20.0, 2.6, 22.0, 7.0),
    VehicleProfile("A16", "Автопоезд 16,5 м", 16.5, 2.6, 19.0, 7.0),
    VehicleProfile("RIGID", "Одиночный грузовик", 12.0, 2.6, 14.0, 6.0),
)


@dataclass(frozen=True)
class ProposalGenerationSettings:
    longitudinal_offsets_m: tuple[float, ...] = (-10.0, -5.0, 0.0, 5.0, 10.0)
    angle_offsets_deg: tuple[float, ...] = (-15.0, 0.0, 15.0)
    boundary_clearance_m: float = 0.5
    max_proposals_per_profile: int = 30


@dataclass(frozen=True)
class ProposalRejection:
    code: str
    entrance_id: str
    profile_id: str
    pose_id: str
    message: str


@dataclass(frozen=True)
class ProposalGenerationResult:
    proposals: tuple[UnloadingZoneProposal, ...]
    rejections: tuple[ProposalRejection, ...]


def resolve_unloading_sources(project: ProjectInput) -> tuple[UnloadingZoneProposal, ...]:
    site = project.site
    if site.unloading_mode is UnloadingMode.MANUAL:
        if len(site.unloading_zone) < 3:
            return ()
        xs = [point[0] for point in site.unloading_zone]
        ys = [point[1] for point in site.unloading_zone]
        length = max(max(xs) - min(xs), EPS)
        width = max(max(ys) - min(ys), EPS)
        return (UnloadingZoneProposal(
            "UNLOAD-MANUAL-LEGACY",
            "MANUAL",
            "MANUAL",
            list(site.unloading_zone),
            list(site.unloading_zone),
            [],
            0.0,
            length,
            width,
            length,
            width,
            origin=ProposalOrigin.MANUAL_LEGACY,
        ),)
    selected = set(site.unloading_selection.selected_proposal_ids)
    if selected and site.unloading_selection.accepted:
        return tuple(item for item in site.unloading_proposals if item.id in selected)
    if site.unloading_proposals:
        return tuple(site.unloading_proposals)
    proposals: list[UnloadingZoneProposal] = []
    for entrance in site.entrances:
        if entrance.enabled:
            proposals.extend(generate_unloading_proposals(site, entrance).proposals)
    return tuple(proposals)


def snap_entrance_to_boundary(
    point: Point,
    boundary: list[Point],
    entrance_id: str,
    opening_width_m: float = 6.0,
) -> SiteEntrance:
    if validate_polygon(boundary, "Граница площадки"):
        raise ValueError("Для привязки въезда нужна корректная граница площадки")
    best = None
    for index, (start, end) in enumerate(zip(boundary, boundary[1:] + boundary[:1])):
        dx, dy = end[0] - start[0], end[1] - start[1]
        length_sq = dx * dx + dy * dy
        ratio = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_sq))
        snapped = (start[0] + ratio * dx, start[1] + ratio * dy)
        distance = hypot(point[0] - snapped[0], point[1] - snapped[1])
        candidate = (round(distance, 12), index, snapped)
        if best is None or candidate[:2] < best[:2]:
            best = candidate
    return SiteEntrance(entrance_id, best[2], best[1], opening_width_m)


def proposal_contains_vehicle(
    proposal: UnloadingZoneProposal,
    tolerance_m: float = 1e-6,
) -> bool:
    del tolerance_m
    return polygon_inside_polygon(proposal.vehicle_polygon, proposal.working_polygon)


def validate_adjusted_proposal(
    proposal: UnloadingZoneProposal,
) -> tuple[Stage1Issue, ...]:
    issues = [
        Stage1Issue("UNLOAD_ZONE_INVALID", message, f"unloading_proposal[{proposal.id}]")
        for message in validate_polygon(proposal.working_polygon, "Зона разгрузки")
    ]
    if not proposal_contains_vehicle(proposal):
        issues.append(Stage1Issue(
            "UNLOAD_VEHICLE_NO_FIT",
            "Зона разгрузки не вмещает габарит автомобиля.",
            f"unloading_proposal[{proposal.id}]",
        ))
    return tuple(issues)


def adjust_proposal(
    proposal: UnloadingZoneProposal,
    working_polygon: list[Point],
    orientation_deg: float,
    *,
    site: SiteInput | None = None,
    entrance: SiteEntrance | None = None,
) -> UnloadingZoneProposal:
    """Return an atomically adjusted proposal while preserving the vehicle footprint."""
    errors = validate_polygon(working_polygon, "Зона разгрузки")
    if errors:
        raise ValueError(errors[0])
    if not (-3600.0 <= orientation_deg <= 3600.0):
        raise ValueError("Угол зоны разгрузки должен быть конечным")
    center = (
        sum(point[0] for point in working_polygon) / len(working_polygon),
        sum(point[1] for point in working_polygon) / len(working_polygon),
    )
    angle = radians(orientation_deg)
    long_axis = (cos(angle), sin(angle))
    short_axis = (-sin(angle), cos(angle))

    def span(axis: Point) -> float:
        values = [point[0] * axis[0] + point[1] * axis[1] for point in working_polygon]
        return max(values) - min(values)

    working_length = span(long_axis)
    working_width = span(short_axis)
    if (
        working_length + EPS < proposal.vehicle_length_m
        or working_width + EPS < proposal.vehicle_width_m
    ):
        raise ValueError("Зона разгрузки не вмещает габарит автомобиля")
    vehicle = _rectangle(
        center,
        long_axis,
        short_axis,
        proposal.vehicle_length_m,
        proposal.vehicle_width_m,
    )
    corridor = (
        _entrance_corridor(site, entrance, center)
        if entrance is not None and site is not None
        else _corridor(entrance.point, center, entrance.opening_width_m)
        if entrance is not None
        else list(proposal.access_corridor)
    )
    adjusted = replace(
        proposal,
        working_polygon=list(working_polygon),
        vehicle_polygon=vehicle,
        access_corridor=corridor,
        orientation_deg=orientation_deg,
        working_length_m=working_length,
        working_width_m=working_width,
        origin=ProposalOrigin.USER_ADJUSTED,
        diagnostics=list(proposal.diagnostics),
    )
    if validate_adjusted_proposal(adjusted):
        raise ValueError("Зона разгрузки не вмещает габарит автомобиля")
    if site is not None:
        code = _rejection_code(site, adjusted.working_polygon, adjusted.access_corridor)
        messages = {
            "UNLOAD_ZONE_OUTSIDE_SITE": "Зона разгрузки должна находиться внутри площадки",
            "UNLOAD_ZONE_BUILDING": "Зона разгрузки пересекает здание",
            "UNLOAD_ZONE_RESTRICTED": "Зона разгрузки пересекает запретную зону",
            "UNLOAD_ACCESS_PRECHECK_FAILED": "Коридор доступа к зоне разгрузки недопустим",
        }
        if code:
            raise ValueError(messages.get(code, "Недопустимая зона разгрузки"))
    return adjusted


def generate_unloading_proposals(
    site: SiteInput,
    entrance: SiteEntrance,
    profiles: tuple[VehicleProfile, ...] = DEFAULT_VEHICLE_PROFILES,
    settings: ProposalGenerationSettings = ProposalGenerationSettings(),
) -> ProposalGenerationResult:
    if not entrance.enabled:
        return ProposalGenerationResult((), ())
    if not 0 <= entrance.boundary_segment_index < len(site.boundary):
        raise ValueError("Въезд ссылается на отсутствующий сегмент границы")
    start = site.boundary[entrance.boundary_segment_index]
    end = site.boundary[(entrance.boundary_segment_index + 1) % len(site.boundary)]
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = hypot(dx, dy)
    if length <= EPS:
        raise ValueError("Сегмент границы въезда имеет нулевую длину")
    tangent = (dx / length, dy / length)
    normals = ((-tangent[1], tangent[0]), (tangent[1], -tangent[0]))
    inward = next(
        (
            normal for normal in normals
            if point_in_polygon(
                (entrance.point[0] + normal[0] * 0.01, entrance.point[1] + normal[1] * 0.01),
                site.boundary,
                include_boundary=False,
            )
        ),
        None,
    )
    if inward is None:
        raise ValueError("Не удалось определить внутреннее направление от границы площадки")

    proposals: list[UnloadingZoneProposal] = []
    rejections: list[ProposalRejection] = []
    for profile in profiles:
        accepted_for_profile = 0
        for offset in settings.longitudinal_offsets_m:
            for angle_offset in settings.angle_offsets_deg:
                pose_id = f"{offset:+g}/{angle_offset:+g}"
                angle = degrees(radians(angle_offset))
                long_axis = _rotate(tangent, angle_offset)
                short_axis = (-long_axis[1], long_axis[0])
                if short_axis[0] * inward[0] + short_axis[1] * inward[1] < 0:
                    short_axis = (-short_axis[0], -short_axis[1])
                center = (
                    entrance.point[0] + tangent[0] * offset
                    + inward[0] * (profile.working_width_m / 2.0 + settings.boundary_clearance_m),
                    entrance.point[1] + tangent[1] * offset
                    + inward[1] * (profile.working_width_m / 2.0 + settings.boundary_clearance_m),
                )
                working = _rectangle(center, long_axis, short_axis, profile.working_length_m, profile.working_width_m)
                vehicle = _rectangle(center, long_axis, short_axis, profile.vehicle_length_m, profile.vehicle_width_m)
                corridor = _corridor(entrance.point, center, entrance.opening_width_m)
                code = _rejection_code(site, working, corridor)
                if code:
                    rejections.append(ProposalRejection(code, entrance.id, profile.id, pose_id, code))
                    continue
                accepted_for_profile += 1
                proposal = UnloadingZoneProposal(
                    id=f"UNLOAD-{entrance.id}-{profile.id}-{accepted_for_profile:03d}",
                    entrance_id=entrance.id,
                    profile_id=profile.id,
                    working_polygon=working,
                    vehicle_polygon=vehicle,
                    access_corridor=corridor,
                    orientation_deg=degrees(radians(angle_offset)),
                    vehicle_length_m=profile.vehicle_length_m,
                    vehicle_width_m=profile.vehicle_width_m,
                    working_length_m=profile.working_length_m,
                    working_width_m=profile.working_width_m,
                    access_status=AccessCheckStatus.PRELIMINARY,
                    origin=ProposalOrigin.GENERATED,
                    diagnostics=["Коридор подъезда предварительный; проверка траектории не выполнена"],
                )
                if proposal_contains_vehicle(proposal):
                    proposals.append(proposal)
                if accepted_for_profile >= settings.max_proposals_per_profile:
                    break
            if accepted_for_profile >= settings.max_proposals_per_profile:
                break
    return ProposalGenerationResult(tuple(proposals), tuple(rejections))


def _rotate(vector: Point, angle_deg: float) -> Point:
    angle = radians(angle_deg)
    return (
        vector[0] * cos(angle) - vector[1] * sin(angle),
        vector[0] * sin(angle) + vector[1] * cos(angle),
    )


def _rectangle(center, long_axis, short_axis, length, width):
    return [
        (
            center[0] + sx * long_axis[0] * length / 2 + sy * short_axis[0] * width / 2,
            center[1] + sx * long_axis[1] * length / 2 + sy * short_axis[1] * width / 2,
        )
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]


def _corridor(start: Point, end: Point, width: float) -> list[Point]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = max(hypot(dx, dy), EPS)
    normal = (-dy / length, dx / length)
    return [
        (start[0] + normal[0] * width / 2, start[1] + normal[1] * width / 2),
        (end[0] + normal[0] * width / 2, end[1] + normal[1] * width / 2),
        (end[0] - normal[0] * width / 2, end[1] - normal[1] * width / 2),
        (start[0] - normal[0] * width / 2, start[1] - normal[1] * width / 2),
    ]


def _entrance_corridor(site: SiteInput, entrance: SiteEntrance, end: Point) -> list[Point]:
    """Connect the boundary opening to the moved zone without spilling outside at the gate."""
    start = site.boundary[entrance.boundary_segment_index]
    finish = site.boundary[(entrance.boundary_segment_index + 1) % len(site.boundary)]
    edge_dx, edge_dy = finish[0] - start[0], finish[1] - start[1]
    edge_length = max(hypot(edge_dx, edge_dy), EPS)
    tangent = (edge_dx / edge_length, edge_dy / edge_length)
    dx, dy = end[0] - entrance.point[0], end[1] - entrance.point[1]
    route_length = max(hypot(dx, dy), EPS)
    normal = (-dy / route_length, dx / route_length)
    half = entrance.opening_width_m / 2.0
    return [
        (entrance.point[0] - tangent[0] * half, entrance.point[1] - tangent[1] * half),
        (end[0] + normal[0] * half, end[1] + normal[1] * half),
        (end[0] - normal[0] * half, end[1] - normal[1] * half),
        (entrance.point[0] + tangent[0] * half, entrance.point[1] + tangent[1] * half),
    ]


def _polygons_overlap(first: list[Point], second: list[Point]) -> bool:
    if any(point_in_polygon(point, second) for point in first):
        return True
    if any(point_in_polygon(point, first) for point in second):
        return True
    return any(
        segments_intersect(a, b, c, d)
        for a, b in zip(first, first[1:] + first[:1])
        for c, d in zip(second, second[1:] + second[:1])
    )


def _rejection_code(site: SiteInput, working: list[Point], corridor: list[Point]) -> str:
    if not polygon_inside_polygon(working, site.boundary):
        return "UNLOAD_ZONE_OUTSIDE_SITE"
    if _polygons_overlap(working, site.building):
        return "UNLOAD_ZONE_BUILDING"
    if any(_polygons_overlap(working, zone.polygon) for zone in site.restricted_zones):
        return "UNLOAD_ZONE_RESTRICTED"
    if not polygon_inside_polygon(corridor, site.boundary):
        return "UNLOAD_ACCESS_PRECHECK_FAILED"
    if _polygons_overlap(corridor, site.building):
        return "UNLOAD_ACCESS_PRECHECK_FAILED"
    if any(
        zone.kind is not RestrictedZoneKind.LOAD_PROHIBITED
        and _polygons_overlap(corridor, zone.polygon)
        for zone in site.restricted_zones
    ):
        return "UNLOAD_ACCESS_PRECHECK_FAILED"
    return ""
