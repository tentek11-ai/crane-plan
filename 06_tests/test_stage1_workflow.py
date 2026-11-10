from __future__ import annotations

from dataclasses import replace
from pathlib import Path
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
        "PASS", [placement], ["WARN-EXPERT"] if warning else [], [],
        total_active_lifts=20, accounted_lifts=20, crane_work_hours=[10.0],
        capacity_reserve_ratio=0.2, stage1_release_verified=True,
    )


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
    monkeypatch.setattr(workflow, "expand_stage1_operations", lambda project: ())
    verification = SimpleNamespace(
        release_allowed=True,
        engine_result=SimpleNamespace(verification=VerificationReport(VerificationStatus.VALID, checks)),
    )
    monkeypatch.setattr(workflow, "verify_candidate", lambda *a, **k: verification)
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
        run_stage1,
        stage2_gate,
    )

    assert all((CalculationRun, Stage2Gate, WarningAcknowledgement, accept_stage1_variant, run_stage1, stage2_gate))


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

    outcome = SearchOutcome(SearchStatus.NO_FEASIBLE, (), 91, 3.5)
    monkeypatch.setattr(workflow, "search_candidates", lambda *a, **k: outcome)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    assert not run.variants
    assert "не найден" in run.no_result_reason.lower()
    assert "91" in run.no_result_reason
    assert run.issue_summary == (run.no_result_reason,)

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


def test_acceptance_rejects_foreign_or_unverified_variant(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)

    with pytest.raises(ValueError, match="вариант"):
        accept_stage1_variant(run, "foreign", tmp_path / "report.pdf", tmp_path)

    rejected = replace(run.variants[0], candidate=replace(run.variants[0].candidate, stage1_release_verified=False))
    with pytest.raises(ValueError, match="провер"):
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
    with pytest.raises(ValueError, match="[Кк]рит"):
        accept_stage1_variant(critical, critical.variants[0].candidate_id, tmp_path / "critical.pdf", tmp_path, acknowledgement)

    warning_checks = _checks(warning=True)
    _patch_success(monkeypatch, candidates=(_candidate(warning=True),), checks=warning_checks)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    for ack in (
        None,
        WarningAcknowledgement("", "accepted", ("WARN-EXPERT",)),
        WarningAcknowledgement("Engineer", "", ("WARN-EXPERT",)),
        WarningAcknowledgement("Engineer", "accepted", ("OTHER",)),
    ):
        with pytest.raises(ValueError, match="предупреж"):
            accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "warning.pdf", tmp_path, ack)


def test_acceptance_persists_ack_report_hashes_and_unlocks_only_current(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import WarningAcknowledgement, accept_stage1_variant, run_stage1, stage2_gate

    _patch_success(monkeypatch, status=SearchStatus.TIME_LIMITED, candidates=(_candidate(warning=True),), checks=_checks(warning=True))
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    ack = WarningAcknowledgement("Engineer", "checked route", ("WARN-EXPERT",))
    package = accept_stage1_variant(run, run.variants[0].candidate_id, tmp_path / "report.pdf", tmp_path, ack)

    assert package.envelope["warning_user"] == "Engineer"
    assert package.envelope["warning_comment"] == "checked route"
    assert package.sheets and all(sheet.sha256 and sheet.size_bytes > 0 for sheet in package.sheets)
    assert _fake_report.metadata.search_status is SearchStatus.TIME_LIMITED
    assert _fake_report.metadata.catalog_digest == run.catalog_digest
    gate = stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version)
    assert gate.unlocked and gate.status == "CURRENT"

    author_only = replace(_project(), author="Other", organization="Other")
    assert stage2_gate(tmp_path, author_only, CalculationSettings(), "c" * 64, run.algorithm_version).unlocked
    moved = replace(_project(), work_points=[replace(_project().work_points[0], x=11.0)])
    stale = stage2_gate(tmp_path, moved, CalculationSettings(), "c" * 64, run.algorithm_version)
    assert not stale.unlocked and stale.status == "STALE"

    Path(package.sheets[0].path).write_bytes(b"tampered")
    corrupt = stage2_gate(tmp_path, _project(), CalculationSettings(), "c" * 64, run.algorithm_version)
    assert not corrupt.unlocked and corrupt.status == "CORRUPT"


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
