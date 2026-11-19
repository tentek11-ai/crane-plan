from copy import deepcopy
from dataclasses import replace

import pytest

from crane_plan.calculation_models import CatalogBundle, CalculationSettings, SearchOutcome, SearchStatus
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import (
    CraneConfiguration,
    Placement,
    ProjectInput,
    ScenarioResult,
    SiteInput,
    UnloadingMode,
)
from crane_plan.optimizer import optimize
from crane_plan.stage1_search import expand_stage1_operations, search_candidates, verify_candidate
from crane_plan.unloading_zones import generate_unloading_proposals, snap_entrance_to_boundary
from crane_plan.stage1_validation import build_standard_area_requirement, validate_stage1_inputs


def catalog():
    passport = SourceLocator(
        SourceKind.PASSPORT, "passport", "p. 1", sha256="a" * 64
    )
    normative = SourceLocator(
        SourceKind.NORMATIVE, "rule", "clause 1", sha256="b" * 64
    )
    return CatalogBundle(
        optimizer=(CraneConfiguration(
            "CFG", "Test EC-B", 1, 30, 5000, 50, ((0, 5000), (30, 1800)), "passport"
        ),),
        verified=(CraneConfigurationV3(
            "CFG", "Maker", "Test EC-B", 1, 30, 50,
            (CapacityPoint(0, 5000), CapacityPoint(30, 1800)),
            (5, 10, 15, 20, 25, 30), (5,), passport,
            tower_width_m=2.0,
            jib_structural_height_m=2.0,
        ),),
        digest="c" * 64,
        normative_sources=(normative,),
    )


def minimal_project():
    return ProjectInput(
        name="",
        city="",
        year=2026,
        author="",
        email="",
        pit_bottom_m=-3.0,
        parapet_m=30.0,
        site=SiteInput(
            boundary=[(0, 0), (50, 0), (50, 50), (0, 50)],
            building=[(10, 10), (20, 10), (20, 20), (10, 20)],
            unloading_zone=[(1, 1), (5, 1), (5, 5), (1, 5)],
        ),
        loads=[],
        work_points=[],
        source_plan_pdf="plan.pdf",
        plan_m_per_pixel=0.1,
        source_section_pdf="section.pdf",
        section_m_per_pixel=0.1,
        section_building_contour=[(0, 0), (10, 0), (10, 33), (0, 33)],
        floors=10,
        restricted_zones_confirmed=False,
    )


def test_minimal_project_validates_without_identity_load_rows_or_workpoints():
    issues = validate_stage1_inputs(minimal_project(), catalog())

    assert len(issues) == 1
    assert issues[0].code == "RESTRICTED_ZONES_UNCONFIRMED"
    assert issues[0].severity == "warning"


def test_standard_hook_level_is_authoritative_reference_height_plus_6_8m():
    requirement = build_standard_area_requirement(minimal_project())

    assert requirement.total_kg == 1800.0
    assert requirement.level_m == pytest.approx(39.8)


def test_section_contour_mismatch_warns_and_uses_reference_height():
    project = minimal_project()
    project.section_building_contour = [(0, 0), (10, 0), (10, 50.6), (0, 50.6)]

    issues = validate_stage1_inputs(project, catalog())

    mismatch = next(item for item in issues if item.code == "SECTION_REFERENCE_CONTOUR_MISMATCH")
    assert mismatch.severity == "warning"
    assert build_standard_area_requirement(project).level_m == pytest.approx(39.8)


def test_stage1_does_not_require_entrance_or_unloading_polygon():
    project = minimal_project()
    project.site.unloading_zone = []
    project.site.unloading_mode = UnloadingMode.AUTOMATIC

    issues = validate_stage1_inputs(project, catalog())

    assert "UNLOAD_ZONE_MISSING" not in {item.code for item in issues}
    assert "SITE_ENTRANCE_MISSING" not in {item.code for item in issues}


def test_standard_area_candidates_are_identical_for_empty_invalid_and_valid_logistics():
    projects = []
    empty = minimal_project()
    empty.site.unloading_zone = []
    projects.append(empty)
    invalid = deepcopy(empty)
    invalid.site.unloading_zone = [(100, 100), (105, 100), (105, 105), (100, 105)]
    projects.append(invalid)
    valid = deepcopy(empty)
    valid.site.unloading_zone = [(1, 1), (5, 1), (5, 5), (1, 5)]
    projects.append(valid)

    snapshots = []
    for project in projects:
        outcome = search_candidates(project, catalog(), CalculationSettings(time_limit_s=5))
        snapshots.append((
            outcome.status,
            [
                (placement.crane_id, placement.x, placement.y, placement.jib_length_m)
                for candidate in outcome.candidates
                for placement in candidate.placements
            ],
        ))

    assert snapshots[0] == snapshots[1] == snapshots[2]


def test_stage1_warnings_are_carried_without_preventing_search(monkeypatch):
    from crane_plan import stage1_workflow

    called = []

    def search(*args, **kwargs):
        called.append(True)
        return SearchOutcome(SearchStatus.NO_FEASIBLE, (), 0, 0.0)

    monkeypatch.setattr(stage1_workflow, "search_candidates", search)

    run = stage1_workflow.run_stage1(minimal_project(), catalog(), CalculationSettings())

    assert called == [True]
    assert [issue.code for issue in run.issues] == ["RESTRICTED_ZONES_UNCONFIRMED"]
    assert run.search is not None


def test_optimizer_accepts_standard_area_without_synthetic_loads_or_workpoints():
    project = minimal_project()
    config = catalog().optimizer[0]

    result = optimize(project, [config], candidate_points=[(7.0, 15.0)])[0]

    assert result.status in {"PASS", "PASS_WITH_CONDITIONS"}, result.reasons
    assert len(result.placements) == 1
    assert result.placements[0].required_hook_height_m == pytest.approx(39.8)


def test_standard_area_unloading_reach_uses_standard_payload_capacity():
    from crane_plan.optimizer import _logistics_coverage

    project = minimal_project()
    project.standard_area_case.load_kg = 1700.0
    project.site.unloading_zone = [(29, 1), (31, 1), (31, 5), (29, 5)]

    covered, _ = _logistics_coverage((0.0, 3.0), catalog().optimizer[0], project)

    assert 0 not in covered


def test_standard_optimizer_filters_disconnected_service_region(monkeypatch):
    from types import SimpleNamespace
    from crane_plan import optimizer

    monkeypatch.setattr(
        optimizer,
        "verify_service_region_coverage",
        lambda *args, **kwargs: SimpleNamespace(
            covered=False,
            uncovered_witnesses=(SimpleNamespace(
                point=(10.0, 10.0),
                reason="DISCONNECTED_FROM_UNLOADING",
            ),),
        ),
        raising=False,
    )

    result = optimize(
        minimal_project(),
        list(catalog().optimizer),
        candidate_points=[(7.0, 15.0)],
    )[0]

    assert result.status == "BLOCKED"


def test_standard_area_pair_does_not_require_fake_operation_assignments():
    project = minimal_project()
    bundle = catalog()
    scenario = optimize(
        project,
        list(bundle.optimizer),
        candidate_points=[(3.0, 15.0), (35.0, 15.0)],
        allowed_crane_counts=(2,),
    )[0]

    verification = verify_candidate(project, scenario, (), bundle)
    checks = verification.engine_result.verification.checks

    assert len(scenario.placements) == 2
    assert not any(check.code == "PAIR_ASSIGNED_OPERATION_REQUIRED" for check in checks)


def test_standard_area_reaches_independent_protocol_without_fake_operations():
    project = minimal_project()
    bundle = catalog()
    scenario = optimize(project, list(bundle.optimizer), candidate_points=[(7.0, 15.0)])[0]

    operations = expand_stage1_operations(project)
    verification = verify_candidate(project, scenario, operations, bundle)

    assert operations == ()
    check = next(
        item for item in verification.engine_result.verification.checks
        if item.code == "CONTINUOUS_SERVICE_REGION"
    )
    assert check.passed
    assert check.review_required
    assert verification.release_allowed


def test_standard_search_runs_one_crane_once_then_pair_without_logistics(monkeypatch):
    from crane_plan import stage1_search

    project = minimal_project()
    project.site.unloading_zone = []
    project.site.unloading_mode = UnloadingMode.AUTOMATIC
    entrance = snap_entrance_to_boundary((8, 0), project.site.boundary, "ENT-1")
    project.site.entrances = [entrance]
    generated = generate_unloading_proposals(project.site, entrance).proposals[0]
    project.site.unloading_proposals = [
        generated,
        replace(generated, id=f"{generated.id}-ALT"),
    ]
    phase_log = []
    pair = ScenarioResult(
        "PASS_WITH_CONDITIONS",
        [
            Placement("CFG", "Crane", 5, 10, [], 10, 40),
            Placement("CFG", "Crane", 25, 10, [], 10, 45),
        ],
        [], [],
        stage1_release_verified=True,
    )

    def fixed(materialized, bundle, settings, *, allowed_crane_counts, **kwargs):
        phase_log.append((allowed_crane_counts, tuple(materialized.site.unloading_zone)))
        candidates = (pair,) if allowed_crane_counts == (2,) else ()
        return SearchOutcome(SearchStatus.COMPLETE if candidates else SearchStatus.NO_FEASIBLE, candidates, 1, 0.01)

    monkeypatch.setattr(stage1_search, "_search_fixed_unloading", fixed)

    result = stage1_search.search_candidates(project, catalog(), CalculationSettings())

    assert [item[0] for item in phase_log] == [(1,), (2,)]
    assert result.candidates[0].unloading_proposal_ids == []


def test_equal_crane_placement_is_not_duplicated_by_unloading_proposals(monkeypatch):
    from crane_plan import stage1_search

    project = minimal_project()
    project.site.unloading_zone = []
    project.site.unloading_mode = UnloadingMode.AUTOMATIC
    entrance = snap_entrance_to_boundary((8, 0), project.site.boundary, "ENT-1")
    generated = generate_unloading_proposals(project.site, entrance).proposals[0]
    project.site.entrances = [entrance]
    project.site.unloading_proposals = [generated, replace(generated, id=f"{generated.id}-ALT")]
    candidate = ScenarioResult(
        "PASS", [Placement("CFG", "Crane", 5, 10, [], 10, 40)], [], [],
        stage1_release_verified=True,
    )

    monkeypatch.setattr(
        stage1_search,
        "_search_fixed_unloading",
        lambda *args, **kwargs: SearchOutcome(SearchStatus.COMPLETE, (candidate,), 1, 0.01),
    )

    result = stage1_search.search_candidates(project, catalog(), CalculationSettings())

    assert [item.unloading_proposal_ids for item in result.candidates] == [[]]
