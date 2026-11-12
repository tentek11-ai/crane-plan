"""Pure, deterministic ranking and engineering-diversity selection."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
from math import hypot, isfinite
from typing import Mapping, Sequence

from .calculation_models import CalculationSettings, RankedVariant, VariantMetrics
from .models import CalculationInputMode, Placement, ProjectInput, ScenarioResult


_WEIGHTS = {
    "balanced": (0.35, 0.35, 0.30),
    "speed": (0.55, 0.20, 0.25),
    "cost": (0.20, 0.55, 0.25),
}


def _candidate_key(candidate: ScenarioResult) -> tuple:
    return (
        tuple(sorted((
            placement.crane_id, placement.model, round(placement.x, 9), round(placement.y, 9),
            round(placement.jib_length_m, 9), round(placement.accepted_crane_height_m, 9),
            tuple(round(value, 9) for value in placement.tie_in_levels_m),
            tuple(placement.tie_in_stage_sections),
        ) for placement in candidate.placements)),
        tuple(sorted(candidate.operation_assignment_slots.items())),
    )


def _candidate_id(candidate: ScenarioResult) -> str:
    payload = json.dumps(_candidate_key(candidate), ensure_ascii=False, separators=(",", ":"))
    return "VAR-" + sha256(payload.encode("utf-8")).hexdigest()[:16].upper()


def _duration_days(project: ProjectInput, candidate: ScenarioResult) -> float:
    denominator = project.hours_per_day * project.utilization
    if denominator <= 0 or not isfinite(denominator):
        raise ValueError("working hours and utilization must define a positive finite workday")
    if candidate.crane_work_hours:
        hours = max(candidate.crane_work_hours)
        if not isfinite(hours) or hours < 0:
            raise ValueError("candidate work hours must be finite and non-negative")
        return hours / denominator
    if candidate.calendar_days is not None and isfinite(candidate.calendar_days) and candidate.calendar_days >= 0:
        return candidate.calendar_days
    raise ValueError("candidate has no proven operation duration")


def _route_values(candidate: ScenarioResult) -> tuple[float, int, int]:
    length = 0.0
    turns = 0
    storage = 0
    for route in candidate.routes:
        for left, right in zip(route.waypoints, route.waypoints[1:]):
            length += hypot(right.x - left.x, right.y - left.y)
        turns += max(0, len(route.waypoints) - 2)
        storage += int("STORAGE" in route.operation_id.upper())
    return length, turns, storage


def _reserves(candidate: ScenarioResult) -> tuple[float, float, float, float]:
    radius_values = [
        max(0.0, min(1.0, (item.jib_length_m - item.max_radius_m) / item.jib_length_m))
        for item in candidate.placements if item.jib_length_m > 0
    ]
    height_values = [
        max(0.0, min(1.0, (item.accepted_crane_height_m - item.required_hook_height_m)
                         / item.accepted_crane_height_m))
        for item in candidate.placements if item.accepted_crane_height_m > 0
    ]
    radius = min(radius_values) if radius_values else 0.0
    height = min(height_values) if height_values else 0.0
    capacity = candidate.capacity_reserve_ratio
    capacity = max(0.0, min(1.0, capacity)) if capacity is not None and isfinite(capacity) else 0.0
    return capacity, radius, height, min(capacity, radius, height)


def _restricted_sector_count(candidate: ScenarioResult) -> int:
    return sum(
        int(item.allowed_sector_start_deg is not None or item.allowed_sector_end_deg is not None)
        + len(item.radial_limits_m)
        for item in candidate.placements
    )


def _organizational_complexity(candidate: ScenarioResult, restricted: int) -> float:
    configurations = {(item.crane_id, item.jib_length_m, item.accepted_crane_height_m)
                      for item in candidate.placements}
    return (
        float(len(candidate.placements))
        + 0.20 * sum(item.total_additional_sections for item in candidate.placements)
        + 0.50 * sum(len(item.tie_in_levels_m) for item in candidate.placements)
        + 0.25 * len(configurations)
        + 0.50 * restricted
    )


def _normalize(values: Sequence[float]) -> list[float]:
    low, high = min(values), max(values)
    if high - low <= 1e-12:
        return [0.0 for _ in values]
    return [(value - low) / (high - low) for value in values]


def rank_balanced(
    project: ProjectInput,
    candidates: Sequence[ScenarioResult],
    settings: CalculationSettings,
    commercial_costs: Mapping[object, float] | None = None,
) -> tuple[RankedVariant, ...]:
    """Rank fully feasible candidates; lower total score is always better."""
    if settings.priority not in _WEIGHTS:
        raise ValueError(f"unsupported ranking priority: {settings.priority}")
    minimal_mode = (
        project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
        and project.standard_area_case.enabled
    )
    feasible = sorted((
        item for item in candidates
        if item.status in {"PASS", "PASS_WITH_CONDITIONS"}
        and item.stage1_release_verified
        and (
            minimal_mode
            or (
                item.total_active_lifts > 0
                and item.accounted_lifts == item.total_active_lifts
                and bool(item.crane_work_hours)
            )
        )
        and not item.route_failures
    ), key=_candidate_key)
    if not feasible:
        return ()
    if minimal_mode:
        return _rank_minimal_standard_area(feasible, settings)
    identities = [_candidate_id(item) for item in feasible]
    raw_rows: list[dict[str, float]] = []
    cost_available = commercial_costs is not None
    for index, (candidate, identity) in enumerate(zip(feasible, identities)):
        route_length, turns, storage = _route_values(candidate)
        restricted = _restricted_sector_count(candidate)
        capacity, radius, height, reserve = _reserves(candidate)
        if cost_available:
            value = commercial_costs.get(identity, commercial_costs.get(index))
            if value is None or not isfinite(float(value)) or float(value) < 0:
                raise ValueError(f"commercial cost is missing or invalid for {identity}")
            cost_or_complexity = float(value)
        else:
            cost_or_complexity = _organizational_complexity(candidate, restricted)
        route_penalty = route_length / 100.0 + turns * 0.25 + storage + restricted * 0.50
        raw_rows.append({
            "duration_days": _duration_days(project, candidate),
            "total_active_lifts": float(candidate.total_active_lifts),
            "accounted_lifts": float(candidate.accounted_lifts),
            "max_crane_work_hours": max(candidate.crane_work_hours),
            "cost_or_complexity": cost_or_complexity,
            "capacity_reserve": capacity,
            "radius_reserve": radius,
            "height_reserve": height,
            "technical_reserve": reserve,
            "route_length_m": route_length,
            "route_turns": float(turns),
            "storage_transfers": float(storage),
            "restricted_sectors": float(restricted),
            "technical_route": (1.0 - reserve) + route_penalty,
        })
    normalized_columns = {
        "duration": _normalize([row["duration_days"] for row in raw_rows]),
        "cost_or_complexity": _normalize([row["cost_or_complexity"] for row in raw_rows]),
        "technical_route": _normalize([row["technical_route"] for row in raw_rows]),
    }
    weights = _WEIGHTS[settings.priority]
    ranked: list[RankedVariant] = []
    for index, (candidate, identity, raw) in enumerate(zip(feasible, identities, raw_rows)):
        normalized = {name: values[index] for name, values in normalized_columns.items()}
        weighted = {
            "duration": normalized["duration"] * weights[0],
            "cost_or_complexity": normalized["cost_or_complexity"] * weights[1],
            "technical_route": normalized["technical_route"] * weights[2],
        }
        metrics = VariantMetrics(
            settings.priority, weights, raw, normalized, weighted, sum(weighted.values()),
            cost_available, "commercial_cost" if cost_available else "organizational_complexity",
            "Коммерческая стоимость рассчитана." if cost_available
            else "Стоимость не рассчитана: применяется индекс организационной сложности.",
        )
        ranked.append(RankedVariant(identity, candidate, metrics, 0))
    ranked.sort(key=lambda item: (item.metrics.total_score, item.candidate_id))
    return tuple(replace(item, rank=index) for index, item in enumerate(ranked, start=1))


def _rank_minimal_standard_area(
    feasible: Sequence[ScenarioResult],
    settings: CalculationSettings,
) -> tuple[RankedVariant, ...]:
    """Rank geometric arrangements without inventing productivity or cost data."""
    identities = [_candidate_id(item) for item in feasible]
    ranked: list[RankedVariant] = []
    for candidate, identity in zip(feasible, identities):
        route_length, turns, storage = _route_values(candidate)
        restricted = _restricted_sector_count(candidate)
        capacity, radius, height, reserve = _reserves(candidate)
        crane_count = len(candidate.placements)
        unloading_count = len(set(candidate.unloading_proposal_ids))
        total_jib = sum(item.jib_length_m for item in candidate.placements)
        complexity = _organizational_complexity(candidate, restricted)
        raw = {
            "duration_available": 0.0,
            "duration_days": 0.0,
            "total_active_lifts": 0.0,
            "accounted_lifts": 0.0,
            "max_crane_work_hours": 0.0,
            "crane_count": float(crane_count),
            "unloading_zone_count": float(unloading_count),
            "cost_or_complexity": complexity,
            "capacity_reserve": capacity,
            "radius_reserve": radius,
            "height_reserve": height,
            "technical_reserve": reserve,
            "total_jib_length_m": total_jib,
            "route_length_m": route_length,
            "route_turns": float(turns),
            "storage_transfers": float(storage),
            "restricted_sectors": float(restricted),
            "technical_route": (1.0 - reserve) + route_length / 100.0 + restricted * 0.5,
        }
        normalized = {
            "crane_count": float(max(0, crane_count - 1)),
            "unloading_zone_count": float(max(0, unloading_count - 1)),
            "technical_route": raw["technical_route"],
        }
        weighted = {
            "crane_count": normalized["crane_count"],
            "unloading_zone_count": normalized["unloading_zone_count"] * 0.25,
            "technical_route": normalized["technical_route"] * 0.10,
        }
        metrics = VariantMetrics(
            settings.priority,
            (0.0, 0.0, 1.0),
            raw,
            normalized,
            weighted,
            sum(weighted.values()),
            False,
            "organizational_complexity",
            "Календарная продолжительность и стоимость на этапе расстановки не рассчитываются: отсутствует ведомость подъёмов.",
        )
        ranked.append(RankedVariant(identity, candidate, metrics, 0))
    ranked.sort(key=lambda item: (
        len(item.candidate.placements),
        len(set(item.candidate.unloading_proposal_ids)),
        -item.metrics.raw["technical_reserve"],
        item.metrics.raw["total_jib_length_m"],
        item.metrics.raw["route_length_m"],
        item.candidate_id,
    ))
    return tuple(replace(item, rank=index) for index, item in enumerate(ranked, start=1))


def _configuration_signature(candidate: ScenarioResult) -> tuple:
    return tuple(sorted((
        item.crane_id, item.model, round(item.jib_length_m, 9),
        round(item.accepted_crane_height_m, 9), tuple(round(value, 9) for value in item.tie_in_levels_m),
        tuple(item.tie_in_stage_sections),
    ) for item in candidate.placements))


def _axes(candidate: ScenarioResult) -> tuple[tuple[float, float], ...]:
    placements = sorted(candidate.placements, key=lambda item: (
        item.crane_id, item.model, item.jib_length_m, item.accepted_crane_height_m, item.x, item.y,
    ))
    return tuple((item.x, item.y) for item in placements)


def _distinct(left: ScenarioResult, right: ScenarioResult, threshold: float) -> bool:
    if len(left.placements) != len(right.placements):
        return True
    if _configuration_signature(left) != _configuration_signature(right):
        return True
    return any(hypot(ax - bx, ay - by) + 1e-12 >= threshold
               for (ax, ay), (bx, by) in zip(_axes(left), _axes(right)))


def select_diverse(
    ranked: Sequence[RankedVariant],
    limit: int = 3,
    min_axis_shift_m: float = 5.0,
    require_two_crane: bool = True,
) -> tuple[RankedVariant, ...]:
    if limit < 1:
        return ()
    if min_axis_shift_m < 0:
        raise ValueError("minimum axis shift cannot be negative")
    selected: list[RankedVariant] = []
    for item in ranked:
        if all(_distinct(item.candidate, kept.candidate, min_axis_shift_m) for kept in selected):
            selected.append(item)
            if len(selected) == limit:
                break
    if require_two_crane and not any(len(item.candidate.placements) == 2 for item in selected):
        pair = next((item for item in ranked if len(item.candidate.placements) == 2
                     and all(_distinct(item.candidate, kept.candidate, min_axis_shift_m)
                             for kept in selected[:-1] if selected)), None)
        if pair is not None:
            if len(selected) >= limit:
                selected[-1] = pair
            else:
                selected.append(pair)
    selected = sorted({item.candidate_id: item for item in selected}.values(),
                      key=lambda item: (item.metrics.total_score, item.candidate_id))[:limit]
    if selected and len(selected) < limit:
        note = f"Доступен только {len(selected)} инженерно уникальный вариант из {limit}."
        selected = [replace(item, selection_explanation=note) for item in selected]
    return tuple(selected)
