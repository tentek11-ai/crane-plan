from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from crane_plan.calculation_models import CatalogBundle, CalculationSettings, SearchProgress
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import CraneConfiguration, Load, Placement, ProjectInput, ScenarioResult, SiteInput, WorkPoint
from crane_plan.optimizer import optimize
from crane_plan.stage1_search import SearchStatus, search_candidates
from crane_plan.variant_ranking import rank_balanced, select_diverse
import crane_plan.stage1_search as search_module
import crane_plan.optimizer as optimizer_module


def test_capacity_diagnostic_classifies_russian_load_chart_message():
    assert search_module._diagnostic_code(
        "Контур здания не покрыт по грузовой характеристике для 1800 кг"
    ) == "SEARCH_CAPACITY"


def test_evidence_only_review_is_technically_feasible():
    check = SimpleNamespace(code="SOURCE_EVIDENCE", passed=True, review_required=True)
    verification = SimpleNamespace(
        engine_result=SimpleNamespace(
            verification=SimpleNamespace(checks=(check,)),
        ),
    )

    readiness = search_module.classify_stage1_readiness(verification)

    assert readiness.technical_feasible
    assert not readiness.evidence_ok


def test_evidence_only_review_keeps_preliminary_candidate(monkeypatch):
    candidate = scenario(0.0)
    check = SimpleNamespace(code="SOURCE_EVIDENCE", passed=True, review_required=True)
    verification = SimpleNamespace(
        release_allowed=False,
        messages=("SOURCE_EVIDENCE: требуется подтверждение",),
        engine_result=SimpleNamespace(verification=SimpleNamespace(checks=(check,))),
    )
    monkeypatch.setattr(
        search_module,
        "_run_optimizer_batch",
        lambda *args, **kwargs: [candidate],
    )
    monkeypatch.setattr(search_module, "verify_candidate", lambda *args, **kwargs: verification)
    monkeypatch.setattr(search_module, "recalculate_operation_metrics", lambda _p, item, _c: item)
    monkeypatch.setattr(search_module, "_passport_jibs_match", lambda *args: True)

    outcome = search_module._search_fixed_unloading(
        project(), bundle(), CalculationSettings(time_limit_s=5), allowed_crane_counts=(1,)
    )

    assert outcome.status is SearchStatus.COMPLETE
    assert len(outcome.candidates) == 1
    assert outcome.candidates[0].status == "PASS_WITH_CONDITIONS"
    assert outcome.candidates[0].stage1_release_verified


@pytest.mark.parametrize("code", ["CAPACITY", "HEIGHT", "CONTINUOUS_SERVICE_REGION"])
def test_capacity_height_or_continuous_coverage_failure_is_not_technically_feasible(code):
    check = SimpleNamespace(code=code, passed=False, review_required=False)
    verification = SimpleNamespace(
        engine_result=SimpleNamespace(
            verification=SimpleNamespace(checks=(check,)),
        ),
    )

    assert not search_module.classify_stage1_readiness(verification).technical_feasible


@pytest.mark.parametrize("code", ["FEEDER_ROUTE_INVALID", "ROUTE_CLEAR"])
def test_incomplete_logistics_route_is_conditional_for_preliminary_arrangement(code):
    check = SimpleNamespace(code=code, passed=False, review_required=True)
    verification = SimpleNamespace(
        engine_result=SimpleNamespace(
            verification=SimpleNamespace(checks=(check,)),
        ),
    )

    readiness = search_module.classify_stage1_readiness(verification)

    assert readiness.technical_feasible
    assert not readiness.evidence_ok


def test_route_only_review_keeps_preliminary_candidate(monkeypatch):
    candidate = scenario(0.0)
    check = SimpleNamespace(code="FEEDER_ROUTE_INVALID", passed=False, review_required=True)
    verification = SimpleNamespace(
        release_allowed=False,
        messages=("FEEDER_ROUTE_INVALID: требуется назначить зону разгрузки",),
        engine_result=SimpleNamespace(verification=SimpleNamespace(checks=(check,))),
    )
    monkeypatch.setattr(search_module, "_run_optimizer_batch", lambda *args, **kwargs: [candidate])
    monkeypatch.setattr(search_module, "verify_candidate", lambda *args, **kwargs: verification)
    monkeypatch.setattr(search_module, "recalculate_operation_metrics", lambda _p, item, _c: item)
    monkeypatch.setattr(search_module, "_passport_jibs_match", lambda *args: True)

    outcome = search_module._search_fixed_unloading(
        project(), bundle(), CalculationSettings(time_limit_s=5), allowed_crane_counts=(1,)
    )

    assert outcome.status is SearchStatus.COMPLETE
    assert len(outcome.candidates) == 1
    assert outcome.candidates[0].status == "PASS_WITH_CONDITIONS"
    assert "FEEDER_ROUTE_INVALID" in " ".join(outcome.candidates[0].warnings)


SOURCE = SourceLocator(SourceKind.PASSPORT, "TEST-PASSPORT", "p. 1", sha256="a" * 64)
NORM = SourceLocator(SourceKind.NORMATIVE, "TEST-RULE", "clause 1", sha256="b" * 64)


def project() -> ProjectInput:
    return ProjectInput(
        "Test", "Moscow", 2026, "", "", 0, 20,
        SiteInput(
            [(-20, -20), (20, -20), (20, 20), (-20, 20)],
            [(-3, -3), (3, -3), (3, 3), (-3, 3)],
            unloading_zone=[(-12, -2), (-10, -2), (-10, 2), (-12, 2)],
            min_crane_to_building_m=1,
            max_crane_to_building_m=15,
        ),
        [Load("Load", 500, 50, 1, 1, 1, 10, rigging_verified=True, rigging_evidence="passport")],
        [WorkPoint(0, 0, 10, 0, "P1")],
        loads_verified=True,
        protective_screen_possible=True,
    )


def bundle() -> CatalogBundle:
    optimizer = CraneConfiguration("CFG", "130 EC-B 6", 1, 20, 6000, 44.4, ((0, 6000), (20, 3000)), "passport")
    verified = CraneConfigurationV3(
        "CFG", "Liebherr", "130 EC-B 6", 1, 20, 44.4,
        (CapacityPoint(0, 6000), CapacityPoint(20, 3000)),
        (10, 15, 20), (5,), SOURCE,
        tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "digest", (NORM,))


def scenario(x: float, *, cranes: int = 1, jib: float = 15, assigned: bool = True) -> ScenarioResult:
    placements = [Placement("CFG", "130 EC-B 6", x, 8, [0] if assigned else [], 8, 15, jib,
                            max_free_standing_height_m=44.4, accepted_crane_height_m=44.4)]
    if cranes == 2:
        placements.append(Placement("CFG", "130 EC-B 6", x, -8, [] if assigned else [0], 8, 15, 10,
                                    max_free_standing_height_m=44.4, accepted_crane_height_m=44.4))
    return ScenarioResult("PASS", placements, [], [], score=x)


def install_batches(monkeypatch, batches):
    calls = []
    def run(
        project, configs, *, max_variants, step_m, candidate_points,
        passport_dimensions, checkpoint, progress, allowed_crane_counts=(1, 2),
    ):
        calls.append((step_m, candidate_points, passport_dimensions, allowed_crane_counts))
        return list(batches[len(calls) - 1])
    monkeypatch.setattr(search_module, "_run_optimizer_batch", run)
    monkeypatch.setattr(search_module, "verify_candidate", lambda *args, **kwargs: SimpleNamespace(release_allowed=True))
    return calls


def test_search_uses_settings_priority_without_mutating_project(monkeypatch):
    original = project()
    seen = []
    def run(
        candidate_project, configs, *, max_variants, step_m, candidate_points,
        passport_dimensions, checkpoint, progress, allowed_crane_counts=(1, 2),
    ):
        seen.append(candidate_project.priority)
        return []
    monkeypatch.setattr(search_module, "_run_optimizer_batch", run)

    search_candidates(original, bundle(), CalculationSettings(priority="speed"))

    assert seen == ["speed", "speed"]
    assert original.priority != "speed"


def test_cancel_callback_is_forwarded_into_the_optimizer_batch(monkeypatch):
    observed = []
    def run(
        project, configs, *, max_variants, step_m, candidate_points,
        passport_dimensions, checkpoint, progress, allowed_crane_counts=(1, 2),
    ):
        observed.append(checkpoint())
        return []
    monkeypatch.setattr(search_module, "_run_optimizer_batch", run)

    outcome = search_candidates(project(), bundle(), CalculationSettings(), cancelled=lambda: True)

    assert observed == [True]
    assert outcome.status is SearchStatus.CANCELLED


def test_settings_defaults_are_the_agreed_reproducible_values():
    settings = CalculationSettings()
    assert (settings.grid_step_m, settings.local_step_m, settings.jib_step_m) == (1.0, 0.25, 5.0)
    assert (settings.time_limit_s, settings.seed, settings.priority) == (120.0, 0, "balanced")
    assert settings.fixed_assignments == ()


def test_search_is_deterministic_stops_after_verified_one_crane_and_refines(monkeypatch):
    global_batch = (scenario(2), scenario(1))
    local_batch = (scenario(0.75),)
    calls = install_batches(monkeypatch, (global_batch, local_batch, global_batch, local_batch))

    first = search_candidates(project(), bundle(), CalculationSettings())
    second = search_candidates(project(), bundle(), CalculationSettings())

    assert first.status is SearchStatus.COMPLETE
    assert [item.to_dict() for item in first.candidates] == [item.to_dict() for item in second.candidates]
    assert {len(item.placements) for item in first.candidates} == {1}
    assert [call[0] for call in calls] == [1.0, 0.25, 1.0, 0.25]
    assert [call[3] for call in calls] == [(1,), (1,), (1,), (1,)]
    assert calls[1][1] and all(point[0] % 0.25 == 0 and point[1] % 0.25 == 0 for point in calls[1][1])


def test_legacy_candidate_hints_are_verified_before_global_grid_and_short_circuit_it(monkeypatch):
    legacy = project()
    legacy._legacy_candidate_points = ((0.0, 8.0),)
    calls = []

    def run(_project, _configs, *, max_variants, step_m, candidate_points,
            passport_dimensions, checkpoint, progress, allowed_crane_counts=(1, 2)):
        calls.append(candidate_points)
        return [scenario(0.0)] if len(calls) == 1 else []

    monkeypatch.setattr(search_module, "_run_optimizer_batch", run)
    monkeypatch.setattr(
        search_module, "verify_candidate", lambda *args, **kwargs: SimpleNamespace(release_allowed=True)
    )

    outcome = search_module._search_fixed_unloading(
        legacy, bundle(), CalculationSettings(time_limit_s=5), allowed_crane_counts=(1,)
    )

    assert outcome.status is SearchStatus.COMPLETE
    assert calls[0] == legacy._legacy_candidate_points
    assert None not in calls


def test_preliminary_optimizer_can_defer_detailed_logistics_without_skipping_engineering(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("detailed route planner must belong to Stage 2")

    monkeypatch.setattr(optimizer_module, "_plan_logistics_for_placement", forbidden)

    results = optimize(
        project(),
        list(bundle().optimizer),
        max_variants=3,
        step_m=1.0,
        candidate_points=((0.0, 8.0),),
        passport_dimensions={"CFG": (1.8, 2.1)},
        allowed_crane_counts=(1,),
        defer_logistics=True,
    )

    assert results and results[0].status in {"PASS", "PASS_WITH_CONDITIONS"}
    assert results[0].routes == []


def test_search_filters_non_passport_jibs_and_unverified_results(monkeypatch):
    batches = ((scenario(0, jib=12), scenario(1, jib=15), scenario(2, jib=20)), ())
    calls = install_batches(monkeypatch, batches)
    monkeypatch.setattr(
        search_module,
        "verify_candidate",
        lambda project, candidate, operations, catalog: SimpleNamespace(release_allowed=candidate.placements[0].jib_length_m == 15),
    )

    result = search_candidates(project(), bundle(), CalculationSettings())

    assert [item.placements[0].jib_length_m for item in result.candidates] == [15]
    assert calls[0][2] == {"CFG": (1.8, 2.1)}


def test_progress_is_monotonic_and_fixed_assignment_is_honoured(monkeypatch):
    batches = ((scenario(0, cranes=2), scenario(1, cranes=2, assigned=False)), ())
    install_batches(monkeypatch, ((), *batches))
    progress: list[SearchProgress] = []

    result = search_candidates(
        project(), bundle(),
        CalculationSettings(fixed_assignments=((0, 0, 1),)),
        progress=progress.append,
    )

    assert len(result.candidates) == 2
    assert all(item.operation_assignment_slots["OP-W1-L1"] == 1 for item in result.candidates)
    assert [(item.checked, item.feasible) for item in progress] == sorted(
        (item.checked, item.feasible) for item in progress
    )
    assert {item.phase for item in progress} >= {"global", "local", "complete"}


def test_fixed_assignments_bind_two_load_operations_at_one_point_to_different_cranes(monkeypatch):
    p = project()
    p.loads.append(replace(p.loads[0], name="Load 2"))
    p.work_points[0].critical_load_indices = [0, 1]
    candidate = scenario(0, cranes=2)
    install_batches(monkeypatch, ((), (candidate,), ()))
    seen = []
    def verify(project, mapped, operations, catalog):
        seen.append(dict(mapped.operation_assignment_slots))
        return SimpleNamespace(release_allowed=mapped.operation_assignment_slots == {"OP-W1-L1": 1, "OP-W1-L2": 2})
    monkeypatch.setattr(search_module, "verify_candidate", verify)

    result = search_candidates(
        p, bundle(), CalculationSettings(fixed_assignments=((0, 0, 1), (0, 1, 2))),
    )

    assert seen == [{"OP-W1-L1": 1, "OP-W1-L2": 2}]
    assert len(result.candidates) == 1
    assert result.candidates[0].operation_assignment_slots["OP-W1-L2"] == 2


def test_fixed_load_assignments_recompute_each_cranes_hours_and_capacity_reserve(monkeypatch):
    p = project()
    p.loads[0] = replace(p.loads[0], lifts=60, load_kg=500, rigging_kg=50)
    p.loads.append(replace(p.loads[0], name="Heavy", lifts=20, load_kg=3000, rigging_kg=50))
    p.work_points[0].critical_load_indices = [0, 1]
    a = CraneConfiguration("CFG-A", "130 EC-B 6 A", 1, 20, 6000, 44.4, ((0, 6000), (20, 6000)), "passport")
    b = CraneConfiguration("CFG-B", "130 EC-B 6 B", 2, 20, 4000, 44.4, ((0, 4000), (20, 4000)), "passport")
    va = replace(bundle().verified[0], id="CFG-A", model="130 EC-B 6 A",
                 capacity_curve=(CapacityPoint(0, 6000), CapacityPoint(20, 6000)))
    vb = replace(bundle().verified[0], id="CFG-B", model="130 EC-B 6 B",
                 capacity_curve=(CapacityPoint(0, 4000), CapacityPoint(20, 4000)))
    catalog = CatalogBundle((a, b), (va, vb), "digest", (NORM,))
    candidate = ScenarioResult("PASS_WITH_CONDITIONS", [
        Placement("CFG-A", "130 EC-B 6 A", 0, 8, [0], 8, 15, 15,
                  max_free_standing_height_m=44.4, accepted_crane_height_m=44.4),
        Placement("CFG-B", "130 EC-B 6 B", 0, -8, [0], 8, 15, 15,
                  max_free_standing_height_m=44.4, accepted_crane_height_m=44.4),
    ], [], ["joint work"])
    install_batches(monkeypatch, ((), (candidate,), ()))

    result = search_candidates(
        p, catalog, CalculationSettings(fixed_assignments=((0, 0, 1), (0, 1, 2))),
    )

    saved, = result.candidates
    cycle_minutes = max(8.0, 6.0 + 0.18 * 8.0 + 0.12 * 10.0)
    assert saved.crane_work_hours == pytest.approx([60 * cycle_minutes / 60, 20 * cycle_minutes / 60])
    assert saved.capacity_reserve_ratio == pytest.approx((4000 - 3050) / 4000)
    assert saved.stage1_release_verified is True
    ranked = rank_balanced(p, result.candidates, CalculationSettings())
    selected = select_diverse(ranked, limit=3, require_two_crane=True)
    assert [item.candidate for item in selected] == [saved]


def test_real_optimizer_reports_active_progress_and_honours_cancel_before_return():
    events: list[SearchProgress] = []
    result = search_candidates(
        project(), bundle(), CalculationSettings(grid_step_m=2.0),
        progress=events.append,
        cancelled=lambda: bool(events),
    )
    assert result.status is SearchStatus.CANCELLED
    assert events
    assert events[0].phase == "global-placement"
    assert events[0].checked > 0


def test_cancelled_search_does_not_run_exhaustive_no_solution_diagnostics(monkeypatch):
    monkeypatch.setattr(
        optimizer_module, "diagnose_no_solution",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("diagnostics ran after cancellation")),
    )
    events = []
    result = search_candidates(
        project(), bundle(), CalculationSettings(grid_step_m=2.0),
        progress=events.append, cancelled=lambda: bool(events),
    )
    assert result.status is SearchStatus.CANCELLED


def test_timed_out_search_does_not_run_exhaustive_no_solution_diagnostics(monkeypatch):
    monkeypatch.setattr(
        optimizer_module, "diagnose_no_solution",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("diagnostics ran after timeout")),
    )
    ticks = iter((0.0, 0.0, 2.0, 2.0, 2.0, 2.0))
    monkeypatch.setattr(search_module, "monotonic", lambda: next(ticks, 2.0))
    result = search_candidates(project(), bundle(), CalculationSettings(grid_step_m=2.0, time_limit_s=1.0))
    assert result.status is SearchStatus.TIME_LIMITED


def test_exhausted_search_still_runs_no_solution_diagnostics(monkeypatch):
    calls = []
    monkeypatch.setattr(
        optimizer_module, "diagnose_no_solution",
        lambda *args, **kwargs: calls.append(True) or ["ordinary diagnostic"],
    )
    impossible = replace(bundle().optimizer[0], jib_length_m=1, capacity_curve=((0, 6000), (1, 3000)))
    result = optimize(project(), [impossible], max_variants=3, step_m=5)
    assert calls == [True]
    assert result[0].status == "BLOCKED"
    assert result[0].reasons == ["ordinary diagnostic"]


def test_search_preserves_structured_rejection_diagnostics(monkeypatch):
    blocked = scenario(0)
    blocked.status = "BLOCKED"
    blocked.reasons = [
        "required reach exceeds jib",
        "capacity is insufficient",
        "height is insufficient",
        "route crosses exclusion zone",
        "geometry is outside boundary",
    ]
    monkeypatch.setattr(
        search_module, "_run_optimizer_batch",
        lambda *args, **kwargs: [blocked],
    )

    result = search_candidates(project(), bundle(), CalculationSettings())

    assert result.status is SearchStatus.NO_FEASIBLE
    assert [issue.code for issue in result.issues] == [
        "SEARCH_REACH", "SEARCH_CAPACITY", "SEARCH_HEIGHT", "SEARCH_ROUTE", "SEARCH_GEOMETRY",
    ]
    assert [issue.message for issue in result.issues] == blocked.reasons


@pytest.mark.parametrize("mode, expected", [("cancel", SearchStatus.CANCELLED), ("timeout", SearchStatus.TIME_LIMITED)])
def test_cancel_and_timeout_keep_only_already_verified_candidates(monkeypatch, mode, expected):
    install_batches(monkeypatch, ((scenario(0), scenario(1)), (scenario(0.75),)))
    verification_count = 0
    clock = [0.0]
    def verify(*args, **kwargs):
        nonlocal verification_count
        verification_count += 1
        if mode == "timeout" and verification_count == 1:
            clock[0] = 2.0
        return SimpleNamespace(release_allowed=verification_count == 1)
    monkeypatch.setattr(search_module, "verify_candidate", verify)
    if mode == "cancel":
        checks = iter((False, False, True, True))
        outcome = search_candidates(project(), bundle(), CalculationSettings(), cancelled=lambda: next(checks, True))
    else:
        monkeypatch.setattr(search_module, "monotonic", lambda: clock[0])
        outcome = search_candidates(project(), bundle(), CalculationSettings(time_limit_s=1.0))

    assert outcome.status is expected
    assert len(outcome.candidates) == 1
    assert outcome.candidates[0].placements[0].x == 0


def test_no_verified_candidate_has_explicit_no_feasible_status(monkeypatch):
    install_batches(monkeypatch, ((), ()))
    result = search_candidates(project(), bundle(), CalculationSettings())
    assert result.status is SearchStatus.NO_FEASIBLE


def test_joint_candidate_uses_passport_tower_and_jib_dimensions():
    long_project = ProjectInput(
        "Long", "Moscow", 2026, "", "", 0, 20,
        SiteInput(
            [(-65, -30), (65, -30), (65, 30), (-65, 30)],
            [(-50, -5), (50, -5), (50, 5), (-50, 5)],
            min_crane_to_building_m=1, max_crane_to_building_m=20,
        ),
        [Load("Load", 500, 50, 1, 1, 1)],
        [WorkPoint(-25, 0, 20, 0), WorkPoint(25, 0, 20, 0)],
        protective_screen_possible=True,
    )
    crane = CraneConfiguration("test", "Test tower crane", 1, 45, 6000, 60, ((0, 6000), (45, 2000)), "passport")
    high_crane = CraneConfiguration("test-high", "Test tower crane", 1, 45, 6000, 65, ((0, 6000), (45, 2000)), "passport")

    result = optimize(
        long_project, [crane, high_crane], step_m=5,
        passport_dimensions={"test": (1.8, 2.1), "test-high": (1.8, 2.1)},
    )[0]

    assert result.joint_plan is not None
    assert result.joint_plan.jib_structural_height_m == pytest.approx(2.1)
    assert result.joint_plan.tower_protection_radius_m == pytest.approx(0.9)
    assert result.joint_plan.combined_tower_envelope_m == pytest.approx(1.8)
    assert result.joint_plan.vertical_separation_m >= 3.1 - 1e-9


def test_balanced_optimizer_always_evaluates_pairs_and_reserves_a_pair_when_singles_fill_cap():
    p = ProjectInput(
        "Many", "Moscow", 2026, "", "", 0, 20,
        SiteInput(
            [(-35, -35), (35, -35), (35, 35), (-35, 35)],
            [(-8, -4), (8, -4), (8, 4), (-8, 4)],
            min_crane_to_building_m=1, max_crane_to_building_m=20,
        ),
        [Load("Load", 500, 50, 1, 1, 1)],
        [WorkPoint(0, 0, 20, 0)],
        protective_screen_possible=True,
        priority="balanced",
    )
    cranes = [
        CraneConfiguration(f"many-{index}-{height}", f"Test tower crane {index}", index, 45, 6000, height,
                           ((0, 6000), (45, 2000)), "passport")
        for index in range(3) for height in (60, 65)
    ]
    events = []

    result = optimize(p, cranes, max_variants=64, step_m=2, progress=lambda phase, checked: events.append((phase, checked)))

    assert any(phase == "pair" for phase, _ in events)
    assert len(result) == 64
    assert any(len(item.placements) == 2 for item in result)
