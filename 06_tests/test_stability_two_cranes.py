from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from crane_plan.calculation_models import CatalogBundle
from crane_plan.models import JointCranePlan, Load, Placement, ProjectInput, ScenarioResult, SiteInput, WorkPoint
from crane_plan.stability.domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
)
from crane_plan.stability.service import analyse_variant_stability


def test_two_crane_directional_analysis_is_scenario_evaluated_and_keeps_ownership(monkeypatch):
    from crane_plan.stability import service

    project = ProjectInput(
        "Pair", "City", 2026, "", "", -3, 30,
        SiteInput([(-30, -30), (80, -30), (80, 60), (-30, 60)], [(0, 0), (30, 0), (30, 20), (0, 20)]),
        [Load("Load", 1000, 100, 2, 1, 1)],
        [WorkPoint(5, 10, 30, 0), WorkPoint(25, 10, 30, 0)],
    )
    scenario = ScenarioResult(
        "PASS",
        [
            Placement("C1", "Crane 1", -10, 10, [0], 20, 36, jib_length_m=40, jib_level_m=42),
            Placement("C2", "Crane 2", 40, 10, [1], 20, 36, jib_length_m=40, jib_level_m=48),
        ],
        [], [],
        joint_plan=JointCranePlan(50, 4, 4, 6, 2, 2, True, 10),
        operation_assignment_slots={"WP-1": 1, "WP-2": 2},
        stage1_release_verified=True,
    )
    before = deepcopy(scenario)

    def verify(_project, candidate, _catalog):
        assert candidate.operation_assignment_slots == {"WP-1": 1, "WP-2": 2}
        return SimpleNamespace(technical_feasible=True, checks=(), messages=())

    monkeypatch.setattr(service, "verify_stage1_candidate", verify)
    settings = StabilitySettings((
        StabilityTolerance(
            StabilityParameter.PAIR_RELATIVE_POSITION, 0.5, "m",
            StabilitySourceKind.MEASUREMENT, "Исполнительная съёмка",
        ),
        StabilityTolerance(
            StabilityParameter.PAIR_VERTICAL_SEPARATION, 0.5, "m",
            StabilitySourceKind.PROJECT_DOCUMENT, "Схема совместной работы",
        ),
    ))
    result = analyse_variant_stability(
        project, scenario, CatalogBundle((), (), "d" * 64), settings, variant_id="PAIR",
    )
    assert result.status is AnalysisStatus.COMPLETE
    assert result.guarantee_level is GuaranteeLevel.SCENARIO_EVALUATED
    assert scenario == before
    assert result.joint_limit is not None

