from __future__ import annotations

from dataclasses import replace

import pytest

from crane_plan.calculation_models import CalculationSettings
from crane_plan.models import (
    CalculationInputMode,
    LiftRoute,
    Load,
    Placement,
    ProjectInput,
    RouteAlternative,
    RouteWaypoint,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)
from crane_plan.variant_ranking import rank_balanced, select_diverse


def _project(*, hours: float = 24.0, utilization: float = 0.5) -> ProjectInput:
    return ProjectInput(
        "Ranking", "Москва", 2026, "", "", -3.0, 30.0,
        SiteInput(
            boundary=[(-40.0, -40.0), (100.0, -40.0), (100.0, 100.0), (-40.0, 100.0)],
            building=[(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0)],
            unloading_zone=[(-20.0, -10.0), (-10.0, -10.0), (-10.0, 0.0), (-20.0, 0.0)],
        ),
        [Load("critical", 4000.0, 200.0, 2.0, 1.0, 1.0, lifts=120)],
        [WorkPoint(15.0, 10.0, 30.0, 0)],
        hours_per_day=hours,
        utilization=utilization,
    )


def _route(*, length: float, turns: int = 0, storage: bool = False) -> LiftRoute:
    points = [RouteWaypoint(0.0, 0.0, 35.0, "START")]
    step = length / (turns + 1)
    for index in range(turns):
        points.append(RouteWaypoint(step * (index + 1), float(index % 2), 35.0, "SLEW"))
    points.append(RouteWaypoint(length, 0.0, 35.0, "END"))
    return LiftRoute(
        "OP-STORAGE" if storage else "OP-DIRECT",
        tuple(points), 35.0,
        (RouteAlternative("selected", True, 3.0, length),),
        "a" * 64,
    )


def _candidate(
    x: float,
    *,
    crane_count: int = 1,
    model: str = "LIEBHERR-130-ECB-6-60",
    jib: float = 60.0,
    radius: float = 40.0,
    required_height: float = 50.0,
    accepted_height: float = 60.0,
    work_hours: float = 120.0,
    route_length: float = 20.0,
    turns: int = 0,
    storage: bool = False,
    restricted_sectors: int = 0,
    capacity_reserve: float = 0.25,
    status: str = "PASS",
    verified: bool = True,
) -> ScenarioResult:
    placements = []
    for slot in range(crane_count):
        placements.append(Placement(
            f"{model}-{slot}", model, x + slot * 20.0, 0.0, [0], radius,
            required_height, jib_length_m=jib,
            accepted_crane_height_m=accepted_height,
            tie_in_levels_m=[38.0] if accepted_height > 65 else [],
            total_additional_sections=2 if accepted_height > 65 else 0,
            allowed_sector_start_deg=0.0 if restricted_sectors else None,
            allowed_sector_end_deg=180.0 if restricted_sectors else None,
        ))
    return ScenarioResult(
        status, placements, [], [], calendar_days=99.0,
        total_active_lifts=120, accounted_lifts=120,
        crane_work_hours=[work_hours] * crane_count,
        routes=[_route(length=route_length, turns=turns, storage=storage)],
        capacity_reserve_ratio=capacity_reserve,
        stage1_release_verified=verified,
    )


@pytest.mark.parametrize(
    ("priority", "weights"),
    [
        ("balanced", (0.35, 0.35, 0.30)),
        ("speed", (0.55, 0.20, 0.25)),
        ("cost", (0.20, 0.55, 0.25)),
    ],
)
def test_ranking_uses_exact_priority_weights_and_full_breakdown(priority, weights):
    ranked = rank_balanced(
        _project(),
        (_candidate(0.0, work_hours=120.0), _candidate(20.0, work_hours=240.0)),
        CalculationSettings(priority=priority),
        commercial_costs={0: 1000.0, 1: 2000.0},
    )

    assert ranked[0].metrics.weights == weights
    for item in ranked:
        assert set(item.metrics.raw) >= {
            "duration_days", "cost_or_complexity", "technical_reserve",
            "capacity_reserve", "radius_reserve", "height_reserve",
            "route_length_m", "route_turns", "storage_transfers", "restricted_sectors",
        }
        assert set(item.metrics.normalized) == {"duration", "cost_or_complexity", "technical_route"}
        assert set(item.metrics.weighted) == {"duration", "cost_or_complexity", "technical_route"}
        assert item.metrics.total_score == pytest.approx(sum(item.metrics.weighted.values()))
        assert all(0.0 <= value <= 1.0 for value in item.metrics.normalized.values())


def test_duration_uses_operation_work_hours_workday_and_utilization():
    candidates = (_candidate(0.0, work_hours=120.0), _candidate(20.0, work_hours=240.0))
    base = rank_balanced(_project(hours=24.0, utilization=0.5), candidates, CalculationSettings())
    slower_calendar = rank_balanced(_project(hours=12.0, utilization=0.5), candidates, CalculationSettings())

    by_x = {item.candidate.placements[0].x: item for item in base}
    slow_by_x = {item.candidate.placements[0].x: item for item in slower_calendar}
    assert by_x[0.0].metrics.raw["duration_days"] == pytest.approx(10.0)
    assert by_x[20.0].metrics.raw["duration_days"] == pytest.approx(20.0)
    assert slow_by_x[0.0].metrics.raw["duration_days"] == pytest.approx(20.0)
    assert slow_by_x[20.0].metrics.raw["duration_days"] == pytest.approx(40.0)


def test_missing_commercial_cost_uses_labeled_organizational_complexity():
    simple = _candidate(0.0)
    complex_variant = _candidate(20.0, crane_count=2, accepted_height=70.0, restricted_sectors=1)

    ranked = rank_balanced(_project(), (complex_variant, simple), CalculationSettings(priority="cost"))

    assert all(not item.metrics.commercial_cost_available for item in ranked)
    assert all(item.metrics.cost_basis == "organizational_complexity" for item in ranked)
    assert all("Стоимость не рассчитана" in item.metrics.cost_note for item in ranked)
    raw = {item.candidate.placements[0].x: item.metrics.raw["cost_or_complexity"] for item in ranked}
    assert raw[20.0] > raw[0.0]


def test_route_and_inverted_technical_reserve_affect_technical_component():
    high_reserve = _candidate(0.0, jib=60.0, radius=30.0, required_height=40.0, accepted_height=60.0,
                              capacity_reserve=0.30,
                              route_length=10.0)
    low_reserve_complex_route = _candidate(20.0, jib=60.0, radius=58.0, required_height=59.0,
                                           accepted_height=60.0, capacity_reserve=0.01,
                                           route_length=80.0, turns=3,
                                           storage=True, restricted_sectors=1)

    ranked = rank_balanced(_project(), (low_reserve_complex_route, high_reserve), CalculationSettings())
    by_x = {item.candidate.placements[0].x: item for item in ranked}
    assert by_x[0.0].metrics.raw["technical_reserve"] > by_x[20.0].metrics.raw["technical_reserve"]
    assert by_x[0.0].metrics.normalized["technical_route"] == 0.0
    assert by_x[20.0].metrics.normalized["technical_route"] == 1.0


def test_ranking_excludes_unverified_candidates_and_has_stable_ties():
    first = _candidate(0.0)
    same_metrics_later_axis = _candidate(20.0)
    rejected = _candidate(40.0, status="BLOCKED")
    conditional = _candidate(60.0, status="PASS_WITH_CONDITIONS", verified=False)

    a = rank_balanced(_project(), (same_metrics_later_axis, rejected, first, conditional), CalculationSettings())
    b = rank_balanced(_project(), (conditional, first, same_metrics_later_axis, rejected), CalculationSettings())

    assert [item.candidate_id for item in a] == [item.candidate_id for item in b]
    assert all(item.candidate.stage1_release_verified for item in a)
    assert len(a) == 2


def test_verified_conditional_pair_survives_ranking_and_unverified_one_does_not():
    verified_pair = _candidate(40.0, crane_count=2, status="PASS_WITH_CONDITIONS", verified=True)
    unverified_pair = _candidate(60.0, crane_count=2, status="PASS_WITH_CONDITIONS", verified=False)
    one = _candidate(0.0, work_hours=10.0)

    ranked = rank_balanced(_project(), (one, unverified_pair, verified_pair), CalculationSettings())
    selected = select_diverse(ranked, limit=2, require_two_crane=True)

    assert verified_pair in [item.candidate for item in ranked]
    assert unverified_pair not in [item.candidate for item in ranked]
    assert any(item.candidate is verified_pair for item in selected)


def test_ranking_excludes_incomplete_lift_ledger_even_when_status_says_pass():
    complete = _candidate(0.0)
    incomplete = replace(_candidate(20.0), accounted_lifts=119)

    ranked = rank_balanced(_project(), (incomplete, complete), CalculationSettings())

    assert [item.candidate.placements[0].x for item in ranked] == [0.0]


def test_select_diverse_collapses_axes_below_five_metres_but_keeps_boundary():
    candidates = (_candidate(0.0), _candidate(4.999), _candidate(5.0), _candidate(30.0))
    ranked = rank_balanced(_project(), candidates, CalculationSettings())

    selected = select_diverse(ranked, limit=3, min_axis_shift_m=5.0, require_two_crane=False)

    axes = [item.candidate.placements[0].x for item in selected]
    assert 0.0 in axes
    assert 4.999 not in axes
    assert 5.0 in axes
    assert len(selected) == 3


def test_select_diverse_forces_best_two_crane_and_explains_short_list():
    one_a = _candidate(0.0, work_hours=10.0)
    one_b = _candidate(20.0, work_hours=20.0)
    two = _candidate(40.0, crane_count=2, work_hours=200.0)
    ranked = rank_balanced(_project(), (one_a, one_b, two), CalculationSettings(priority="speed"))

    selected = select_diverse(ranked, limit=2, require_two_crane=True)
    short = select_diverse(ranked[:1], limit=3, require_two_crane=True)

    assert len(selected) == 2
    assert any(len(item.candidate.placements) == 2 for item in selected)
    assert len(short) == 1
    assert "Доступен только 1" in short[0].selection_explanation


def test_diversity_treats_configuration_jib_and_tie_scheme_as_distinct():
    base = _candidate(0.0)
    other_model = _candidate(0.0, model="LIEBHERR-150-ECB")
    other_jib = _candidate(0.0, jib=55.0)
    other_tie = _candidate(0.0, accepted_height=70.0)
    ranked = rank_balanced(_project(), (base, other_model, other_jib, other_tie), CalculationSettings())

    selected = select_diverse(ranked, limit=4, require_two_crane=False)

    assert len(selected) == 4


def test_minimal_standard_area_ranks_without_fictitious_lifts_time_or_cost():
    project = _project()
    project.calculation_input_mode = CalculationInputMode.STANDARD_AREA
    project.standard_area_case.enabled = True
    one = replace(
        _candidate(0.0),
        calendar_days=None,
        total_active_lifts=0,
        accounted_lifts=0,
        crane_work_hours=[],
        unloading_proposal_ids=["UNLOAD-1"],
    )
    two = replace(
        _candidate(20.0, crane_count=2, route_length=1.0, capacity_reserve=0.9),
        calendar_days=None,
        total_active_lifts=0,
        accounted_lifts=0,
        crane_work_hours=[],
        unloading_proposal_ids=["UNLOAD-1", "UNLOAD-2"],
    )

    ranked = rank_balanced(project, (two, one), CalculationSettings(priority="speed"))

    assert [len(item.candidate.placements) for item in ranked] == [1, 2]
    assert all(item.metrics.raw["duration_available"] == 0.0 for item in ranked)
    assert all(not item.metrics.commercial_cost_available for item in ranked)
    assert all("не рассчитываются" in item.metrics.cost_note for item in ranked)
