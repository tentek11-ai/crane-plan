from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from crane_plan.calculation_models import (
    CatalogBundle,
    CalculationSettings,
    RankedVariant,
    SearchOutcome,
    SearchStatus,
    Stage1Issue,
    VariantMetrics,
)
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.engine.verification import VerificationCheck, VerificationReport, VerificationStatus
from crane_plan.models import CraneConfiguration, Load, Placement, ProjectInput, ScenarioResult, SiteInput, WorkPoint
from crane_plan.models import JointCranePlan, LiftRoute, RouteWaypoint


PASSPORT = SourceLocator(SourceKind.PASSPORT, "passport-130", "p. 2", sha256="a" * 64)
NORM = SourceLocator(SourceKind.NORMATIVE, "rule-1", "clause 1", sha256="b" * 64)


def _project() -> ProjectInput:
    return ProjectInput(
        "", "", 2026, "", "", -3.0, 30.0,
        SiteInput(
            boundary=[(-20.0, -20.0), (40.0, -20.0), (40.0, 40.0), (-20.0, 40.0)],
            building=[(0.0, 0.0), (20.0, 0.0), (20.0, 15.0), (0.0, 15.0)],
            unloading_zone=[(-15.0, -5.0), (-10.0, -5.0), (-10.0, 0.0), (-15.0, 0.0)],
        ),
        [Load("Concrete", 3500.0, 150.0, 2.0, 1.5, 1.2, lifts=20)],
        [WorkPoint(10.0, 7.5, 30.0, 0, "WP-1")],
        source_plan_pdf="plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="section.pdf", section_m_per_pixel=0.2,
        floors=12, section_building_contour=[(0.0, 0.0), (0.0, 30.0), (20.0, 30.0), (20.0, 0.0)],
    )


def _catalog() -> CatalogBundle:
    optimizer = CraneConfiguration(
        "CFG", "Liebherr 130 EC-B 6", 1, 50.0, 6000.0, 44.4,
        ((50.0, 6000.0),), "passport-130 p.2",
    )
    verified = CraneConfigurationV3(
        "CFG", "Liebherr", "130 EC-B 6", 1, 50.0, 44.4,
        (CapacityPoint(50.0, 6000.0),), (50.0,), (5.0,), PASSPORT,
        tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (NORM,))


def _candidate(*, warning: bool = False) -> ScenarioResult:
    placement = Placement(
        "CFG", "Liebherr 130 EC-B 6", -5.0, 7.5, [0], 35.0, 36.5,
        jib_length_m=50.0, max_free_standing_height_m=44.4, accepted_crane_height_m=44.4,
    )
    return ScenarioResult(
        "PASS", [placement], [], ["WARN-EXPERT"] if warning else [],
        total_active_lifts=20, accounted_lifts=20, crane_work_hours=[10.0],
        capacity_reserve_ratio=0.2, stage1_release_verified=True,
    )


def _evidence_candidate() -> ScenarioResult:
    candidate = _candidate()
    candidate.placements[0].tie_in_levels_m = [38.4]
    candidate.routes = [LiftRoute(
        "OP-W1-L1",
        (RouteWaypoint(-12.0, -2.0, 35.0, "lift"), RouteWaypoint(10.0, 7.5, 35.0, "lower")),
        35.0, (), "d" * 64,
    )]
    candidate.operation_assignment_slots = {"OP-W1-L1": 1}
    candidate.joint_plan = JointCranePlan(25.0, 4.0, 4.0, 3.0, 1, 0, True, 10.0, rules=["priority K1"])
    return candidate


def _ranked(candidate: ScenarioResult | None = None, identity: str = "variant-a") -> RankedVariant:
    metrics = VariantMetrics(
        "balanced", (0.35, 0.35, 0.30),
        {"duration_days": 1.0, "technical_reserve": 0.2},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        0.0, False, "organizational_complexity", "Стоимость не рассчитана",
    )
    return RankedVariant(identity, candidate or _candidate(), metrics, 1, "selected")


def _checks(*, warning: bool = False, failed: bool = False) -> tuple[VerificationCheck, ...]:
    return (
        VerificationCheck(
            "WARN-EXPERT" if warning else "CAPACITY", not failed,
            3500.0, 6000.0, "kg", "OP-W1-L1", "K1", (PASSPORT,),
            conditional=warning, review_required=False,
        ),
    )


def _patch_success(monkeypatch, *, status=SearchStatus.COMPLETE, candidates=None, checks=None):
    import crane_plan.stage1_workflow as workflow

    candidates = tuple(candidates or (_candidate(),))
    checks = tuple(checks or _checks())
    outcome = SearchOutcome(status, candidates, 7, 0.25)
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: outcome)
    verification = SimpleNamespace(
        release_allowed=True,
        engine_result=SimpleNamespace(verification=VerificationReport(VerificationStatus.VALID, checks)),
    )
    technical = SimpleNamespace(
        raw_verification=verification,
        checks=checks,
        technical_feasible=all(check.passed for check in checks),
    )
    monkeypatch.setattr(workflow, "verify_stage1_candidate", lambda *a, **k: technical)
    return outcome


def _fake_report(path: Path, *args, metadata, **kwargs) -> Path:
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=300)
    writer.add_blank_page(width=400, height=300)
    with Path(path).open("wb") as stream:
        writer.write(stream)
    _fake_report.metadata = metadata
    return Path(path)


def test_stage1_workflow_module_and_public_contract_exist():
    from crane_plan.stage1_workflow import (
        CalculationRun,
        Stage2Gate,
        WarningAcknowledgement,
        accept_stage1_variant,
        load_accepted_stage1_settings,
        preview_stage1_variant,
        run_stage1,
        stage1_run_is_current,
        stage2_gate,
    )

    assert all((
        CalculationRun, Stage2Gate, WarningAcknowledgement, accept_stage1_variant,
        load_accepted_stage1_settings, preview_stage1_variant, run_stage1,
        stage1_run_is_current, stage2_gate,
    ))


def test_run_ignores_blank_pprk_identity_and_uses_actual_search_metadata(monkeypatch):
    from crane_plan.stage1_workflow import run_stage1

    outcome = _patch_success(monkeypatch, status=SearchStatus.TIME_LIMITED)
    run = run_stage1(_project(), _catalog(), CalculationSettings())

    assert run.search is outcome
    assert run.variants and len(run.variants) <= 3
    assert run.metadata.search_status is SearchStatus.TIME_LIMITED
    assert run.metadata.catalog_digest == "c" * 64
    assert run.project.name == "" and run.project.author == ""
    assert not run.issues


def test_run_attaches_preview_zones_without_changing_variant_fingerprint(monkeypatch):
    from crane_plan.calculation_package import ranked_variant_fingerprint
    from crane_plan.stage1_workflow import run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    selected = run.variants[0]

    assert selected.candidate.suggested_logistics_zones
    assert all(
        zone.stage1_variant_id == selected.candidate_id
        for zone in selected.candidate.suggested_logistics_zones
    )
    technical = replace(
        selected,
        candidate=replace(selected.candidate, suggested_logistics_zones=[]),
    )
    assert ranked_variant_fingerprint(selected) == ranked_variant_fingerprint(technical)


def test_acceptance_persists_selected_zones_outside_calculation_package(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.project_io import scenario_result_from_dict
    from crane_plan.recalculation import engineering_input_sha256
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    project = _project()
    run = run_stage1(project, _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    before_hash = engineering_input_sha256(project)

    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "zones.pdf", tmp_path,
        current_project=project,
    )

    assert project.site.logistics_zones
    assert all(zone.stage1_variant_id == package.selected_id for zone in project.site.logistics_zones)
    assert engineering_input_sha256(project) == before_hash
    selected_snapshot = next(
        item for item in package.ranked_variants if item["candidate_id"] == package.selected_id
    )
    packaged = scenario_result_from_dict(selected_snapshot["candidate"])
    assert packaged.suggested_logistics_zones == []


def test_accept_stage1_variant_persists_verified_tie_plan(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.project_io import load_project_calculation_package
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    tie_evidence = "height=64.4; levels=(38.4,); sections=(4,)"
    checks = (
        VerificationCheck(
            "TIE_PLAN_VERIFIED", True, tie_evidence, tie_evidence, "", None, "K1", (PASSPORT,),
        ),
    )
    _patch_success(monkeypatch, checks=checks)
    project = _project()
    run = run_stage1(project, _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "tie-plan.pdf", tmp_path,
        current_project=project,
    )
    loaded = load_project_calculation_package(tmp_path)

    for accepted in (package, loaded):
        tie_check = next(check for check in accepted.checks if check["code"] == "TIE_PLAN_VERIFIED")
        assert tie_check["measured_value"] == tie_evidence
        assert tie_check["limit"] == tie_evidence


def test_engineering_blockers_skip_search_and_keep_five_item_summary(monkeypatch):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import run_stage1

    issues = tuple(Stage1Issue(f"E{i}", f"problem {i}", f"obj[{i}]") for i in range(8))
    monkeypatch.setattr(workflow, "validate_stage1_inputs", lambda *a: issues)
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: (_ for _ in ()).throw(AssertionError("searched")))

    run = run_stage1(_project(), _catalog(), CalculationSettings())

    assert run.search is None and not run.variants
    assert run.issues == issues
    assert len(run.issue_summary) == 5
    assert "8" in run.no_result_reason


def test_real_readiness_failure_is_reported_before_canonical_snapshot(monkeypatch):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import run_stage1

    project = _project()
    project.plan_m_per_pixel = 0.0
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: (_ for _ in ()).throw(AssertionError("searched")))

    run = run_stage1(project, _catalog(), CalculationSettings())

    assert [issue.code for issue in run.issues] == ["PLAN_SCALE_MISSING"]
    assert run.input_snapshot == {}
    assert run.search is None


def test_zero_and_short_result_sets_have_user_visible_explanation(monkeypatch):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import run_stage1

    diagnostics = tuple(
        Stage1Issue(code, message, f"candidate[{index}]")
        for index, (code, message) in enumerate((
            ("SEARCH_REACH", "insufficient reach"),
            ("SEARCH_CAPACITY", "insufficient capacity"),
            ("SEARCH_HEIGHT", "insufficient height"),
            ("SEARCH_ROUTE", "unsafe route"),
            ("SEARCH_GEOMETRY", "invalid geometry"),
            ("SEARCH_ASSIGNMENT", "invalid assignment"),
        ))
    )
    outcome = SearchOutcome(SearchStatus.NO_FEASIBLE, (), 91, 3.5, diagnostics)
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: outcome)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    assert not run.variants
    assert "не найден" in run.no_result_reason.lower()
    assert "91" in run.no_result_reason
    assert run.diagnostics == diagnostics
    assert len(run.issue_summary) == 5
    assert any("SEARCH_REACH" in item for item in run.issue_summary)

    _patch_success(monkeypatch)
    monkeypatch.setattr(workflow, "select_diverse", lambda ranked, **kwargs: tuple(ranked[:1]))
    short = run_stage1(_project(), _catalog(), CalculationSettings())
    assert len(short.variants) == 1
    assert "1" in short.no_result_reason and "3" in short.no_result_reason


def test_service_caps_results_at_three_and_keeps_a_feasible_pair(monkeypatch):
    from crane_plan.stage1_workflow import run_stage1

    base = _candidate()
    singles = []
    for index in range(4):
        placement = replace(base.placements[0], x=-5.0 + index * 6.0)
        singles.append(replace(base, placements=[placement]))
    second = replace(base.placements[0], crane_id="CFG-2", model="Second", x=24.0)
    pair = replace(base, placements=[base.placements[0], second], crane_work_hours=[10.0, 9.0])
    _patch_success(monkeypatch, candidates=(*singles, pair))

    run = run_stage1(_project(), _catalog(), CalculationSettings())

    assert len(run.variants) <= 3
    assert any(len(item.candidate.placements) == 2 for item in run.variants)


def test_run_excludes_candidates_that_fail_independent_verification(monkeypatch):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import run_stage1

    good = _candidate()
    bad = _candidate()
    bad.placements[0] = replace(bad.placements[0], x=15.0)
    outcome = SearchOutcome(SearchStatus.COMPLETE, (good, bad), 2, 0.1)
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: outcome)
    monkeypatch.setattr(
        workflow,
        "rank_balanced",
        lambda *a, **k: (_ranked(good, "good"), _ranked(bad, "bad")),
    )
    monkeypatch.setattr(
        workflow,
        "_verification_checks",
        lambda project, candidate, catalog: _checks(failed=candidate is bad),
    )

    run = run_stage1(_project(), _catalog(), CalculationSettings())

    assert [item.candidate_id for item in run.variants] == ["good"]
    assert all(check.passed for check in run.protocols["good"])
    assert any(not check.passed for check in run.protocols["bad"])


def test_acceptance_rejects_foreign_or_unverified_variant(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    with pytest.raises(ValueError, match="вариант"):
        accept_stage1_variant(run, "foreign", tmp_path / "report.pdf", tmp_path)

    rejected = replace(run.variants[0], candidate=replace(run.variants[0].candidate, stage1_release_verified=False))
    with pytest.raises(ValueError, match="измен|провер"):
        accept_stage1_variant(replace(run, variants=(rejected,)), rejected.candidate_id, tmp_path / "report.pdf", tmp_path)

    run.project.work_points[0].x += 1.0
    with pytest.raises(ValueError, match="измен"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "stale.pdf", tmp_path)


def test_acceptance_rejects_when_original_project_changes_after_run(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    project = _project()
    run = run_stage1(project, _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    project.work_points[0].x += 1.0

    with pytest.raises(ValueError, match="измен"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "stale-source.pdf", tmp_path)


def test_critical_failure_cannot_be_overridden_and_warning_ack_is_exact(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import WarningAcknowledgement, accept_stage1_variant, run_stage1

    failed = _checks(failed=True)
    _patch_success(monkeypatch, checks=failed)
    critical = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    acknowledgement = WarningAcknowledgement("Engineer", "accepted", ("CAPACITY",))
    assert not critical.variants
    assert any(
        not check.passed
        for checks in critical.protocols.values()
        for check in checks
    )
    with pytest.raises(ValueError, match="вариант"):
        accept_stage1_variant(critical, "failed-candidate", tmp_path / "critical.pdf", tmp_path, acknowledgement)

    warning_checks = _checks(warning=True)
    _patch_success(monkeypatch, candidates=(_candidate(warning=True),), checks=warning_checks)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    exact_codes = run.warning_codes[run.variants[0].candidate_id]
    assert "WARN-EXPERT" in exact_codes
    assert any(code.startswith("CANDIDATE_WARNING_") for code in exact_codes)
    for ack in (
        None,
        WarningAcknowledgement("", "accepted", exact_codes),
        WarningAcknowledgement("Engineer", "", exact_codes),
        WarningAcknowledgement("Engineer", "accepted", ("OTHER",)),
    ):
        with pytest.raises(ValueError, match="предупреж"):
            accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "warning.pdf", tmp_path, ack)


def test_acceptance_persists_ack_report_hashes_and_unlocks_only_current(monkeypatch, tmp_path):
    from crane_plan.recalculation import engineering_input_sha256
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import WarningAcknowledgement, accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch, status=SearchStatus.TIME_LIMITED, candidates=(_candidate(warning=True),), checks=_checks(warning=True))
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    warning_codes = run.warning_codes[run.variants[0].candidate_id]
    ack = WarningAcknowledgement("Engineer", "checked route", warning_codes)
    package = accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "report.pdf", tmp_path, ack)

    assert package.envelope["warning_user"] == "Engineer"
    assert package.envelope["warning_comment"] == "checked route"
    assert package.envelope["warning_codes"] == ",".join(warning_codes)
    assert package.envelope["engineering_input_sha256"] == engineering_input_sha256(_project())
    assert package.sheets and all(sheet.sha256 and sheet.size_bytes > 0 for sheet in package.sheets)
    assert _fake_report.metadata.search_status is SearchStatus.TIME_LIMITED
    assert _fake_report.metadata.catalog_digest == run.catalog_digest
    gate = stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version)
    assert gate.unlocked and gate.status == "CURRENT"

    from crane_plan.project_io import scenario_result_from_dict
    selected_snapshot = next(
        item for item in package.ranked_variants if item["candidate_id"] == package.selected_id
    )
    restored = scenario_result_from_dict(selected_snapshot["candidate"])
    technical_candidate = replace(
        run.variants[0].candidate, suggested_logistics_zones=[],
    )
    assert restored == technical_candidate
    from crane_plan.stage1_workflow import load_accepted_stage1_release_inputs
    loaded_scenario, loaded_verification = load_accepted_stage1_release_inputs(
        tmp_path, _project(), _catalog(),
    )
    assert loaded_scenario == technical_candidate
    assert loaded_verification.release_allowed

    author_only = replace(_project(), author="Other", organization="Other")
    assert stage2_gate(tmp_path, author_only, CalculationSettings(), "c" * 64, run.algorithm_version).unlocked
    moved = replace(_project(), work_points=[replace(_project().work_points[0], x=11.0)])
    stale = stage2_gate(tmp_path, moved, CalculationSettings(), "c" * 64, run.algorithm_version)
    assert not stale.unlocked and stale.status == "STALE"

    Path(package.sheets[0].path).write_bytes(b"tampered")
    corrupt = stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version)
    assert not corrupt.unlocked and corrupt.status == "CORRUPT"


@pytest.mark.parametrize(
    ("project_mutation", "settings"),
    (
        (lambda project: replace(project, loads=[replace(project.loads[0], load_kg=3600.0)]), CalculationSettings()),
        (lambda project: replace(project, work_points=[replace(project.work_points[0], x=11.0)]), CalculationSettings()),
        (lambda project: replace(project, site=replace(project.site, building=[(0.0, 0.0), (21.0, 0.0), (21.0, 15.0), (0.0, 15.0)])), CalculationSettings()),
        (lambda project: replace(project, parapet_m=31.0), CalculationSettings()),
        (lambda project: project, CalculationSettings(priority="speed")),
        (lambda project: replace(project, hours_per_day=20.0), CalculationSettings()),
    ),
)
def test_acceptance_rejects_current_engineering_or_settings_edits(
    monkeypatch, tmp_path, project_mutation, settings,
):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    original = _project()
    run = run_stage1(original, _catalog(), CalculationSettings())
    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("stale input rendered")),
    )

    with pytest.raises(ValueError, match="изменены после расчёта"):
        accept_stage1_variant(
            run, run.variants[0].candidate_id, tmp_path / "stale.pdf", tmp_path,
            current_project=project_mutation(_project()), current_settings=settings,
        )


def test_identity_only_edit_remains_fresh_for_acceptance(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    identity_edit = replace(_project(), author="Other", email="redacted-contact", organization="Other")

    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "identity.pdf", tmp_path,
        current_project=identity_edit, current_settings=CalculationSettings(),
    )

    assert package.selected_id == run.variants[0].candidate_id


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("name", "Другое название"),
        ("city", "Другой город"),
        ("author", "Другой автор"),
        ("organization", "Другая организация"),
        ("checked_by", "Другой проверяющий"),
        ("approved_by", "Другой утверждающий"),
    ),
)
def test_documentary_edits_preserve_stage1_acceptance(field, value):
    from crane_plan.recalculation import classify_project_change

    before = _project()
    after = replace(before, **{field: value})

    assert classify_project_change(before, after) == "DOCUMENTARY"


@pytest.mark.parametrize("mutation", ["parapet", "site", "standard", "points", "loads"])
def test_engineering_edits_invalidate_stage1_acceptance(mutation):
    from crane_plan.recalculation import classify_project_change

    before = _project()
    if mutation == "parapet":
        after = replace(before, parapet_m=before.parapet_m + 1)
    elif mutation == "site":
        after = replace(before, site=replace(before.site, building=[(0, 0), (21, 0), (21, 15), (0, 15)]))
    elif mutation == "standard":
        after = replace(before, standard_area_case=replace(before.standard_area_case, load_kg=1700))
    elif mutation == "points":
        after = replace(before, work_points=[replace(before.work_points[0], x=11)])
    else:
        after = replace(before, loads=[replace(before.loads[0], load_kg=3600)])

    assert classify_project_change(before, after) == "ENGINEERING"


def test_standard_height_components_are_hashed_even_when_total_allowance_is_unchanged():
    from crane_plan.recalculation import classify_project_change

    before = _project()
    changed_case = replace(
        before.standard_area_case,
        clearance_m=before.standard_area_case.clearance_m - 1.0,
        element_height_m=before.standard_area_case.element_height_m + 1.0,
    )

    assert changed_case.hook_allowance_m == before.standard_area_case.hook_allowance_m
    assert classify_project_change(before, replace(before, standard_area_case=changed_case)) == "ENGINEERING"


def test_automatic_proposals_do_not_change_stage1_hash_when_selection_is_not_accepted():
    from crane_plan.recalculation import classify_project_change
    from crane_plan.models import UnloadingZoneSelection
    from crane_plan.unloading_zones import generate_unloading_proposals, snap_entrance_to_boundary

    before = _project()
    before.site.unloading_mode = "AUTOMATIC"
    before.site.unloading_zone = []
    entrance = snap_entrance_to_boundary((0, 10), before.site.boundary, "ENT-1")
    proposals = list(generate_unloading_proposals(before.site, entrance).proposals[:2])
    before.site.entrances = [entrance]
    before.site.unloading_proposals = proposals
    before.site.unloading_selection = UnloadingZoneSelection([proposals[0].id], accepted=False)
    after = replace(before, site=replace(before.site, unloading_proposals=[
        proposals[0],
        replace(
            proposals[1],
            working_polygon=[(x + 0.25, y) for x, y in proposals[1].working_polygon],
        ),
    ]))

    assert classify_project_change(before, after) == "DOCUMENTARY"


def test_preview_generates_sheets_without_accepting_or_unlocking(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import preview_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch)
    project = _project()
    settings = CalculationSettings()
    run = run_stage1(project, _catalog(), settings)
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    preview = preview_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "reports" / "preview.pdf",
        project_dir=tmp_path, current_project=project, current_settings=settings,
    )

    assert preview == (tmp_path / "reports" / "preview.pdf").resolve() and preview.is_file()
    assert not (tmp_path / "calculation").exists()
    gate = stage2_gate(tmp_path, project, settings, run.catalog_digest, run.algorithm_version)
    assert not gate.unlocked and gate.status == "MISSING"


def test_preview_cannot_overwrite_current_accepted_artifact(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import (
        accept_stage1_variant, preview_stage1_variant, run_stage1, stage2_gate,
    )

    _patch_success(monkeypatch)
    project = _project()
    settings = CalculationSettings()
    run = run_stage1(project, _catalog(), settings)
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "accepted.pdf", tmp_path,
        current_project=project, current_settings=settings,
    )
    artifact = Path(package.sheets[0].path)
    before = artifact.read_bytes()
    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("protected path rendered")),
    )

    with pytest.raises(ValueError, match="reports"):
        preview_stage1_variant(
            run, run.variants[0].candidate_id, artifact,
            project_dir=tmp_path, current_project=project, current_settings=settings,
        )

    assert artifact.read_bytes() == before
    assert stage2_gate(
        tmp_path, project, settings, run.catalog_digest, run.algorithm_version,
    ).status == "CURRENT"


def test_preview_rejects_sibling_project_traversal_without_touching_victim(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import (
        accept_stage1_variant, preview_stage1_variant, run_stage1, stage2_gate,
    )

    _patch_success(monkeypatch)
    project = _project()
    settings = CalculationSettings()
    run = run_stage1(project, _catalog(), settings)
    owner = tmp_path / "owner"
    victim = tmp_path / "victim"
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, victim / "reports" / "accepted.pdf", victim,
        current_project=project, current_settings=settings,
    )
    artifact = Path(package.sheets[0].path)
    before = artifact.read_bytes()
    escaped = owner / "reports" / ".." / ".." / "victim" / "calculation" / "artifacts" / artifact.name
    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("victim rendered")),
    )

    with pytest.raises(ValueError, match="reports"):
        preview_stage1_variant(
            run, run.variants[0].candidate_id, escaped,
            project_dir=owner, current_project=project, current_settings=settings,
        )

    assert artifact.read_bytes() == before
    assert stage2_gate(
        victim, project, settings, run.catalog_digest, run.algorithm_version,
    ).status == "CURRENT"


def test_preview_rejects_symlinked_report_file_escaping_owner(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import (
        accept_stage1_variant, preview_stage1_variant, run_stage1, stage2_gate,
    )

    _patch_success(monkeypatch)
    project = _project()
    settings = CalculationSettings()
    run = run_stage1(project, _catalog(), settings)
    owner = tmp_path / "owner"
    victim = tmp_path / "victim"
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, victim / "reports" / "accepted.pdf", victim,
        current_project=project, current_settings=settings,
    )
    artifact = Path(package.sheets[0].path)
    before = artifact.read_bytes()
    reports = owner / "reports"
    reports.mkdir(parents=True)
    alias = reports / "victim-sheet.pdf"
    try:
        alias.symlink_to(artifact)
    except OSError as exc:
        pytest.skip(f"file symlinks unavailable: {exc}")
    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("symlink rendered")),
    )

    with pytest.raises(ValueError, match="reports"):
        preview_stage1_variant(
            run, run.variants[0].candidate_id, alias,
            project_dir=owner, current_project=project, current_settings=settings,
        )

    assert artifact.read_bytes() == before
    assert stage2_gate(
        victim, project, settings, run.catalog_digest, run.algorithm_version,
    ).status == "CURRENT"


def test_nondefault_settings_round_trip_from_accepted_package(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.project_io import load_project, save_project
    from crane_plan.stage1_workflow import (
        accept_stage1_variant, load_accepted_stage1_settings, run_stage1, stage2_gate,
    )

    _patch_success(monkeypatch)
    project = replace(_project(), hours_per_day=18.0, utilization=0.63)
    settings = CalculationSettings(
        grid_step_m=2,
        local_step_m=1,
        jib_step_m=10,
        time_limit_s=60,
        seed=42,
        priority="speed",
        fixed_assignments=((0, 0, 1),),
    )
    save_project(tmp_path, project)
    run = run_stage1(project, _catalog(), settings)
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "accepted.pdf", tmp_path,
        current_project=project, current_settings=settings,
    )

    reopened_project = load_project(tmp_path / "project.json")
    reopened_settings = load_accepted_stage1_settings(tmp_path)

    assert reopened_settings == settings
    assert reopened_project.hours_per_day == 18.0
    assert reopened_project.utilization == 0.63
    assert stage2_gate(
        tmp_path, reopened_project, reopened_settings, run.catalog_digest, run.algorithm_version,
    ).status == "CURRENT"
    assert stage2_gate(
        tmp_path, reopened_project, replace(reopened_settings, time_limit_s=120.0),
        run.catalog_digest, run.algorithm_version,
    ).status == "STALE"


def test_failed_acceptance_does_not_replace_existing_current_package(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "first.pdf", tmp_path)
    package_path = tmp_path / "calculation" / "accepted-package.json"
    before = package_path.read_bytes()

    monkeypatch.setattr(workflow, "generate_stage1_report", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("render failed")))
    with pytest.raises(RuntimeError, match="render failed"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "failed.pdf", tmp_path)
    assert package_path.read_bytes() == before
    assert stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version).unlocked


def test_project_and_package_publish_as_one_transaction(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    def stage_first(folder, _package):
        (folder / "project.json").write_text('{"selection":"first"}', encoding="utf-8")

    accept_stage1_variant(
        run,
        run.variants[0].candidate_id,
        tmp_path / "first.pdf",
        tmp_path,
        stage_project=stage_first,
    )
    package_before = _calculation_tree_bytes(tmp_path)
    project_before = (tmp_path / "project.json").read_bytes()

    def fail_staging(folder, _package):
        (folder / "project.json").write_text('{"selection":"second"}', encoding="utf-8")
        raise PermissionError("project locked")

    with pytest.raises(PermissionError, match="project locked"):
        accept_stage1_variant(
            run,
            run.variants[0].candidate_id,
            tmp_path / "second.pdf",
            tmp_path,
            stage_project=fail_staging,
        )

    assert (tmp_path / "project.json").read_bytes() == project_before
    assert _calculation_tree_bytes(tmp_path) == package_before

    real_replace = Path.replace

    def reject_locked_project(source, target):
        if source.name == "project.json" and source.parent.name == "project":
            raise PermissionError("project.json locked")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "replace", reject_locked_project)
    with pytest.raises(PermissionError, match="project.json locked"):
        accept_stage1_variant(
            run,
            run.variants[0].candidate_id,
            tmp_path / "locked.pdf",
            tmp_path,
            stage_project=stage_first,
        )

    assert (tmp_path / "project.json").read_bytes() == project_before
    assert _calculation_tree_bytes(tmp_path) == package_before


def test_failed_publish_does_not_mutate_caller_or_expose_report(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    project = _project()
    run = run_stage1(project, _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    before_site = deepcopy(project.site)
    report = tmp_path / "locked.pdf"

    def stage_locked(folder, _package, _staged_project=None):
        (folder / "project.json").write_text('{"selection":"new"}', encoding="utf-8")

    real_replace = Path.replace

    def reject_project(source, target):
        if source.name == "project.json" and source.parent.name == "project":
            raise PermissionError("project.json locked")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "replace", reject_project)
    with pytest.raises(PermissionError, match="project.json locked"):
        accept_stage1_variant(
            run, run.variants[0].candidate_id, report, tmp_path,
            current_project=project,
            stage_project=stage_locked,
        )

    assert project.site == before_site
    assert not report.exists()


def test_interrupted_publish_backup_is_recovered(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-interrupted"
    (backup / "calculation").mkdir(parents=True)
    (backup / "calculation" / "accepted-package.json").write_text("old", encoding="utf-8")
    (backup / "project.json").write_text("old-project", encoding="utf-8")

    workflow._recover_interrupted_stage1_publish(tmp_path)

    assert (tmp_path / "calculation" / "accepted-package.json").read_text(encoding="utf-8") == "old"
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "old-project"
    assert not backup.exists()


def test_recovery_uses_manifest_for_first_acceptance(tmp_path):
    import json
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-first"
    backup.mkdir()
    (backup / "project.json").write_text("old-project", encoding="utf-8")
    (backup / "transaction.json").write_text(json.dumps({
        "schema": 1,
        "phase": "backed_up",
        "had_calculation": False,
        "had_project": True,
        "publishes_project": True,
    }), encoding="utf-8")
    (tmp_path / "calculation").mkdir()
    (tmp_path / "calculation" / "accepted-package.json").write_text("new", encoding="utf-8")
    (tmp_path / "project.json").write_text("new-project", encoding="utf-8")

    workflow.recover_interrupted_stage1_publish(tmp_path)

    assert not (tmp_path / "calculation").exists()
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "old-project"
    assert not backup.exists()


def test_recovery_keeps_completed_commit_and_removes_backup(tmp_path):
    import json
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-committed"
    (backup / "calculation").mkdir(parents=True)
    (backup / "calculation" / "accepted-package.json").write_text("old", encoding="utf-8")
    (backup / "project.json").write_text("old-project", encoding="utf-8")
    (backup / "transaction.json").write_text(json.dumps({
        "schema": 1,
        "phase": "committed",
        "had_calculation": True,
        "had_project": True,
        "publishes_project": True,
    }), encoding="utf-8")
    (tmp_path / "calculation").mkdir()
    (tmp_path / "calculation" / "accepted-package.json").write_text("new", encoding="utf-8")
    (tmp_path / "project.json").write_text("new-project", encoding="utf-8")

    workflow.recover_interrupted_stage1_publish(tmp_path)

    assert (tmp_path / "calculation" / "accepted-package.json").read_text(encoding="utf-8") == "new"
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "new-project"
    assert not backup.exists()


def test_recovery_ignores_partial_project_backup_from_prepared_phase(tmp_path):
    import json
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-copying"
    (backup / "calculation").mkdir(parents=True)
    (backup / "calculation" / "accepted-package.json").write_text("old", encoding="utf-8")
    (backup / "project.json.copying").write_text("partial", encoding="utf-8")
    (backup / "transaction.json").write_text(json.dumps({
        "schema": 1,
        "phase": "prepared",
        "had_calculation": True,
        "had_project": True,
        "publishes_project": True,
    }), encoding="utf-8")
    (tmp_path / "project.json").write_text("valid-live-project", encoding="utf-8")

    workflow.recover_interrupted_stage1_publish(tmp_path)

    assert (tmp_path / "calculation" / "accepted-package.json").read_text(encoding="utf-8") == "old"
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "valid-live-project"
    assert not backup.exists()


def test_failed_recovery_keeps_manifest_for_retry(monkeypatch, tmp_path):
    import json
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-retry"
    backup.mkdir()
    (backup / "project.json").write_text("old-project", encoding="utf-8")
    (backup / "transaction.json").write_text(json.dumps({
        "schema": 1,
        "phase": "backed_up",
        "had_calculation": False,
        "had_project": True,
        "publishes_project": True,
    }), encoding="utf-8")
    (tmp_path / "calculation").mkdir()
    (tmp_path / "calculation" / "accepted-package.json").write_text("new", encoding="utf-8")
    (tmp_path / "project.json").write_text("new-project", encoding="utf-8")
    real_rmtree = workflow.shutil.rmtree

    def fail_live_calculation(path, *args, **kwargs):
        if Path(path) == tmp_path / "calculation":
            raise PermissionError("calculation locked")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(workflow.shutil, "rmtree", fail_live_calculation)
    with pytest.raises(OSError, match="восстановить"):
        workflow.recover_interrupted_stage1_publish(tmp_path)

    assert (backup / "transaction.json").is_file()
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "old-project"
    monkeypatch.setattr(workflow.shutil, "rmtree", real_rmtree)
    workflow.recover_interrupted_stage1_publish(tmp_path)
    assert not (tmp_path / "calculation").exists()
    assert (tmp_path / "project.json").read_text(encoding="utf-8") == "old-project"
    assert not backup.exists()


def test_committed_cleanup_failure_is_deferred_without_failing_publish(monkeypatch, tmp_path):
    import json
    import crane_plan.stage1_workflow as workflow

    backup = tmp_path / ".stage1-backup-committed-later"
    backup.mkdir()
    (backup / "transaction.json").write_text(json.dumps({
        "schema": 1,
        "phase": "committed",
        "had_calculation": False,
        "had_project": False,
        "publishes_project": True,
    }), encoding="utf-8")
    real_replace = Path.replace

    def block_backup_rename(source, target):
        if source == backup:
            raise PermissionError("antivirus scan")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "replace", block_backup_rename)
    workflow._discard_committed_backup(backup)

    assert backup.is_dir()
    assert (backup / "transaction.json").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows portable file lock")
def test_project_accept_guard_serializes_independent_processes(tmp_path):
    import crane_plan.stage1_workflow as workflow

    marker = tmp_path / "child-acquired"
    script = (
        "from pathlib import Path\n"
        "import sys\n"
        "from crane_plan.stage1_workflow import _project_accept_guard\n"
        "print('ready', flush=True)\n"
        "with _project_accept_guard(Path(sys.argv[1])):\n"
        "    Path(sys.argv[2]).write_text('yes', encoding='utf-8')\n"
    )
    with workflow._project_accept_guard(tmp_path):
        child = subprocess.Popen(
            [sys.executable, "-c", script, str(tmp_path), str(marker)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "ready"
        time.sleep(0.25)
        assert not marker.exists()
    stdout, stderr = child.communicate(timeout=10)
    assert child.returncode == 0, stdout + stderr
    assert marker.read_text(encoding="utf-8") == "yes"


def test_two_crane_acceptance_requires_joint_work_sheet(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    base = _candidate()
    second = replace(base.placements[0], crane_id="CFG-2", model="Second", x=24.0)
    pair = replace(base, placements=[base.placements[0], second], crane_work_hours=[10.0, 9.0])
    _patch_success(monkeypatch, candidates=(pair,))
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    with pytest.raises(ValueError, match="три листа"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "pair.pdf", tmp_path)


@pytest.mark.parametrize(
    "mutation",
    ("x", "y", "jib", "height_tie", "route", "assignment", "joint_plan", "warnings", "status", "metrics"),
)
def test_acceptance_rejects_any_mutation_of_displayed_candidate(monkeypatch, tmp_path, mutation):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch, candidates=(_evidence_candidate(),))
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    selected = run.variants[0].candidate
    if mutation == "x":
        selected.placements[0].x += 0.25
    elif mutation == "y":
        selected.placements[0].y += 0.25
    elif mutation == "jib":
        selected.placements[0].jib_length_m -= 5.0
    elif mutation == "height_tie":
        selected.placements[0].accepted_crane_height_m += 5.0
        selected.placements[0].tie_in_levels_m.append(43.4)
    elif mutation == "route":
        selected.routes[0] = replace(selected.routes[0], transport_hook_height_m=36.0)
    elif mutation == "assignment":
        selected.operation_assignment_slots["OP-W1-L1"] = 2
    elif mutation == "joint_plan":
        selected.joint_plan.rules.append("mutated")
    elif mutation == "warnings":
        selected.warnings.append("new condition")
    elif mutation == "status":
        selected.status = "PASS_WITH_CONDITIONS"
    elif mutation == "metrics":
        run.variants[0].metrics.raw["duration_days"] += 1.0

    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("report must not start")),
    )
    with pytest.raises(ValueError, match="вариант.*измен",):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / f"{mutation}.pdf", tmp_path)


def test_pass_with_conditions_without_warning_text_requires_status_ack(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import WarningAcknowledgement, accept_stage1_variant, run_stage1

    conditional = replace(_candidate(), status="PASS_WITH_CONDITIONS", warnings=[])
    _patch_success(monkeypatch, candidates=(conditional,))
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    codes = run.warning_codes[run.variants[0].candidate_id]
    assert codes == ("CANDIDATE_PASS_WITH_CONDITIONS",)
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    with pytest.raises(ValueError, match="предупреж"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "conditional.pdf", tmp_path)
    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "conditional.pdf", tmp_path,
        WarningAcknowledgement("Engineer", "condition reviewed", codes),
    )
    assert package.envelope["warning_codes"] == "CANDIDATE_PASS_WITH_CONDITIONS"


def test_pass_with_conditions_with_blank_warning_requires_status_ack(monkeypatch):
    from crane_plan.stage1_workflow import run_stage1

    conditional = replace(_candidate(), status="PASS_WITH_CONDITIONS", warnings=["   "])
    _patch_success(monkeypatch, candidates=(conditional,))

    run = run_stage1(_project(), _catalog(), CalculationSettings())

    assert run.warning_codes[run.variants[0].candidate_id] == ("CANDIDATE_PASS_WITH_CONDITIONS",)


def _calculation_tree_bytes(project_dir: Path) -> dict[str, bytes]:
    root = project_dir / "calculation"
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }


def test_report_path_cannot_target_existing_accepted_artifact(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "safe.pdf", tmp_path)
    before = _calculation_tree_bytes(tmp_path)
    artifact = Path(package.sheets[0].path)
    monkeypatch.setattr(
        workflow, "generate_stage1_report",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must reject before render")),
    )

    with pytest.raises(ValueError, match="calculation"):
        accept_stage1_variant(run, run.variants[0].candidate_id, artifact, tmp_path)

    assert _calculation_tree_bytes(tmp_path) == before
    assert stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version).unlocked


def test_report_path_traversal_and_symlink_cannot_reach_calculation_store(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "safe.pdf", tmp_path)
    artifact = Path(package.sheets[0].path)
    traversal = tmp_path / "calculation" / ".." / "calculation" / artifact.name
    with pytest.raises(ValueError, match="calculation"):
        accept_stage1_variant(run, run.variants[0].candidate_id, traversal, tmp_path)

    alias = tmp_path / "calculation-link"
    try:
        alias.symlink_to(tmp_path / "calculation", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks require Windows developer mode or elevation")
    with pytest.raises(ValueError, match="calculation"):
        accept_stage1_variant(run, run.variants[0].candidate_id, alias / artifact.name, tmp_path)


def test_renderer_cannot_redirect_transaction_to_external_pdf(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "first.pdf", tmp_path)
    before = _calculation_tree_bytes(tmp_path)
    external = tmp_path / "external.pdf"
    _fake_report(external, metadata=run.metadata)
    monkeypatch.setattr(workflow, "generate_stage1_report", lambda *a, **k: external)

    with pytest.raises(ValueError, match="transaction"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "second.pdf", tmp_path)

    assert _calculation_tree_bytes(tmp_path) == before
    assert stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version).unlocked


def test_mid_transaction_package_failure_preserves_current_tree(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "first.pdf", tmp_path)
    before = _calculation_tree_bytes(tmp_path)
    real_save = workflow.save_project_calculation_package

    def save_then_fail(folder, package):
        real_save(folder, package)
        raise RuntimeError("simulated publish failure")

    monkeypatch.setattr(workflow, "save_project_calculation_package", save_then_fail)
    with pytest.raises(RuntimeError, match="simulated"):
        accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "second.pdf", tmp_path)

    assert _calculation_tree_bytes(tmp_path) == before
    assert stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version).unlocked
