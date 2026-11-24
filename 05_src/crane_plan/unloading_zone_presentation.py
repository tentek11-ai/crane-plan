"""User-facing unloading-zone choices independent from persisted identifiers."""

from __future__ import annotations

from dataclasses import dataclass

from .models import Point, ProposalOrigin, SiteEntrance, UnloadingZoneProposal
from .unloading_zones import DEFAULT_VEHICLE_PROFILES


@dataclass(frozen=True)
class UnloadingZoneChoice:
    key: str
    label: str
    proposal_id: str | None
    polygon: tuple[Point, ...]
    origin: ProposalOrigin


def _dimensions(polygon: tuple[Point, ...]) -> tuple[float, float]:
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    return max(xs) - min(xs), max(ys) - min(ys)


def build_unloading_zone_choices(
    proposals: tuple[UnloadingZoneProposal, ...] | list[UnloadingZoneProposal],
    manual_polygon: tuple[Point, ...] | list[Point],
    entrances: tuple[SiteEntrance, ...] | list[SiteEntrance],
) -> tuple[UnloadingZoneChoice, ...]:
    """Build readable choices while keeping proposal IDs as opaque persistence keys."""

    profile_names = {profile.id: profile.name for profile in DEFAULT_VEHICLE_PROFILES}
    entrance_names = {
        entrance.id: (
            f"Въезд {index}: {entrance.label.strip()}"
            if entrance.label.strip()
            else f"Въезд {index}"
        )
        for index, entrance in enumerate(entrances, 1)
    }
    counters: dict[tuple[str, str], int] = {}
    visible_counters: dict[tuple[str, str], int] = {}
    choices = []
    for proposal in proposals:
        counter_key = (proposal.entrance_id, proposal.profile_id)
        counters[counter_key] = counters.get(counter_key, 0) + 1
        origin = (
            "Изменённая пользователем"
            if proposal.origin is ProposalOrigin.USER_ADJUSTED
            else "Автоматическая зона"
        )
        profile = profile_names.get(proposal.profile_id, "Транспортная зона")
        entrance = entrance_names.get(proposal.entrance_id, "Въезд")
        visible_key = (entrance, profile)
        visible_counters[visible_key] = visible_counters.get(visible_key, 0) + 1
        label = (
            f"{origin} — {profile} — {entrance} — вариант {visible_counters[visible_key]} — "
            f"{proposal.working_length_m:g} × {proposal.working_width_m:g} м"
        )
        choices.append(UnloadingZoneChoice(
            f"proposal:{proposal.id}",
            label,
            proposal.id,
            tuple(proposal.working_polygon),
            proposal.origin,
        ))

    manual = tuple(tuple(point) for point in manual_polygon)
    if len(manual) >= 3:
        length, width = _dimensions(manual)
        choices.append(UnloadingZoneChoice(
            "manual",
            f"Ручная зона — {length:g} × {width:g} м",
            None,
            manual,
            ProposalOrigin.MANUAL_LEGACY,
        ))
    return tuple(choices)

