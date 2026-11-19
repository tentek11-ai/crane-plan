from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

from crane_plan.calculation_models import CatalogBundle
from crane_plan.engine.verification import VerificationCheck
from crane_plan.models import Load, Placement, ProjectInput, ScenarioResult, SiteInput, WorkPoint
from crane_plan.stability.domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
)
from crane_plan.stability.service import (
    StabilityEvaluation,
    analyse_variant_stability,
    analyse_variants_stability,
    find_stability_limit,
)


def settings(parameter=StabilityParameter.LOAD_MASS, value=100.0, **changes):
    values = dict(alpha_max=2.0, alpha_tolerance=0.01, max_iterations=20)
    values.update(changes)
    return StabilitySettings((StabilityTolerance(
        parameter, value, "kg" if "MASS" in parameter.value else "m",
        StabilitySourceKind.PROJECT_DOCUMENT, "Расчётная ведомость",
    ),), **values)


def evaluation(passed, code="", alpha=0.0):
    return StabilityEvaluation(
        passed, code, "OP-1" if code else "", "K1" if code else "",
        alpha, 1.25, "m",
    )


def project(logistics=False):
    site = SiteInput(
        boundary=[(-20, -20), (50, -20), (50, 40), (-20, 40)],
        building=[(0, 0), (20, 0), (20, 20), (0, 20)],
        unloading_zone=[(-15, -5), (-10, -5), (-10, 0), (-15, 0)] if logistics else [],
    )
    return ProjectInput(
        "Object", "City", 2026, "", "", -3, 30, site,
        [Load("Load", 1000, 100, 2, 1, 1)], [WorkPoint(10, 10, 30, 0)],
    )


def scenario():
    return ScenarioResult(
        "PASS", [Placement("CFG", "Crane", -5, 10, [0], 20, 36, jib_length_m=40)],
        [], [], stage1_release_verified=True, operation_assignment_slots={"WP-1": 1},
    )


def catalog():
    return CatalogBundle((), (), "c" * 64)


def test_scalar_interval_records_last_pass_first_fail_and_critical_evidence():
    limit = find_stability_limit(
        lambda alpha: evaluation(alpha <= 1.25, "" if alpha <= 1.25 else "CAPACITY", alpha),
        StabilityParameter.LOAD_MASS,
        settings(alpha_tolerance=0.005),
    )
    assert limit.last_pass_alpha <= 1.25 < limit.first_fail_alpha
    assert limit.first_fail_alpha - limit.last_pass_alpha <= 0.005
    assert limit.critical_code == "CAPACITY"
    assert limit.critical_operation_id == "OP-1"
    assert limit.critical_crane_id == "K1"
    assert limit.evaluation_count <= 22


def test_scalar_nominal_failure_and_lower_bound_are_not_fabricated_numbers():
    blocked = find_stability_limit(
        lambda alpha: evaluation(False, "HEIGHT", alpha),
        StabilityParameter.VERTICAL_INPUTS, settings(StabilityParameter.VERTICAL_INPUTS, 1.0),
    )
    assert blocked.last_pass_alpha is None and blocked.first_fail_alpha == 0.0
    lower_bound = find_stability_limit(
        lambda alpha: evaluation(True, alpha=alpha),
        StabilityParameter.LOAD_MASS, settings(),
    )
    assert lower_bound.lower_bound_only
    assert lower_bound.last_pass_alpha == 2.0
    assert lower_bound.first_fail_alpha is None


def test_pass_fail_pass_is_marked_non_monotone_without_numeric_limit():
    limit = find_stability_limit(
        lambda alpha: evaluation(not (0.5 <= alpha <= 1.5), "CAPACITY", alpha),
        StabilityParameter.LOAD_MASS, settings(),
    )
    assert limit.critical_code == "NON_MONOTONE"
    assert limit.last_pass_alpha is None
    assert limit.first_fail_alpha is None


def test_analysis_uses_public_verifier_cache_and_is_logistics_independent(monkeypatch):
    from crane_plan.stability import service

    calls = []

    def verify(candidate_project, candidate_scenario, _catalog):
        calls.append((candidate_project.loads[0].load_kg, candidate_scenario.placements[0].x))
        passed = candidate_project.loads[0].load_kg <= 1150.0
        check = VerificationCheck(
            "CAPACITY", passed, candidate_project.loads[0].load_kg, 1150.0,
            "kg", "OP-1", "K1", (),
        )
        return SimpleNamespace(technical_feasible=passed, checks=(check,), messages=())

    monkeypatch.setattr(service, "verify_stage1_candidate", verify)
    base_scenario = scenario()
    before = deepcopy(base_scenario)
    first = analyse_variant_stability(
        project(False), base_scenario, catalog(), settings(), variant_id="V1",
    )
    first_call_count = len(calls)
    second = analyse_variant_stability(
        project(True), base_scenario, catalog(), settings(), variant_id="V1",
    )
    assert first.status is AnalysisStatus.COMPLETE
    assert first.individual_limits == second.individual_limits
    assert first.input_sha256 == second.input_sha256
    assert base_scenario == before
    assert first_call_count == len(set(calls[:first_call_count]))


def test_cancellation_is_observed_between_verifier_calls(monkeypatch):
    from crane_plan.stability import service

    state = {"calls": 0}

    def verify(*_args):
        state["calls"] += 1
        return SimpleNamespace(technical_feasible=True, checks=(), messages=())

    monkeypatch.setattr(service, "verify_stage1_candidate", verify)
    result = analyse_variant_stability(
        project(), scenario(), catalog(), settings(StabilityParameter.AXIS_POSITION, 1.0),
        variant_id="V1", cancelled=lambda: state["calls"] >= 1,
    )
    assert result.status is AnalysisStatus.CANCELLED
    assert state["calls"] == 1


def test_batch_isolates_one_variant_exception(monkeypatch):
    from crane_plan.stability import service

    original = service.analyse_variant_stability

    def analyse(project_value, scenario_value, catalog_value, settings_value, *, variant_id, **kwargs):
        if variant_id == "V2":
            raise RuntimeError("broken variant")
        return original(
            project_value, scenario_value, catalog_value, settings_value,
            variant_id=variant_id, **kwargs,
        )

    monkeypatch.setattr(service, "analyse_variant_stability", analyse)
    monkeypatch.setattr(
        service, "verify_stage1_candidate",
        lambda *_args: SimpleNamespace(technical_feasible=True, checks=(), messages=()),
    )
    variants = [
        SimpleNamespace(candidate_id="V1", candidate=scenario()),
        SimpleNamespace(candidate_id="V2", candidate=scenario()),
        SimpleNamespace(candidate_id="V3", candidate=scenario()),
    ]
    results = analyse_variants_stability(project(), variants, catalog(), settings())
    assert [item.status for item in results] == [
        AnalysisStatus.COMPLETE, AnalysisStatus.ERROR, AnalysisStatus.COMPLETE,
    ]

