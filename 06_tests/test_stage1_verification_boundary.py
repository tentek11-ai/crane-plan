from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from crane_plan.calculation_models import CatalogBundle, CalculationSettings
from crane_plan.calculation_package import (
    canonical_stage1_input_snapshot,
    stage1_engineering_sha256,
)
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.engine.verification import VerificationCheck, VerificationReport, VerificationStatus
from crane_plan.models import (
    CraneConfiguration,
    Load,
    Placement,
    ProjectInput,
    ScenarioResult,
    SiteEntrance,
    SiteInput,
    WorkPoint,
)
from crane_plan.stage1_verification import verify_stage1_candidate


PASSPORT = SourceLocator(SourceKind.PASSPORT, "passport", "p. 1", sha256="a" * 64)
NORMATIVE = SourceLocator(SourceKind.NORMATIVE, "rule", "clause 1", sha256="b" * 64)


def _project() -> ProjectInput:
    return ProjectInput(
        "Object", "City", 2026, "Author", "mail-at-example.test", -3.0, 30.0,
        SiteInput(
            boundary=[(-20, -20), (40, -20), (40, 40), (-20, 40)],
            building=[(0, 0), (20, 0), (20, 15), (0, 15)],
            unloading_zone=[(-15, -5), (-10, -5), (-10, 0), (-15, 0)],
            storage_zones=[[(-15, 5), (-10, 5), (-10, 10), (-15, 10)]],
            entrances=[SiteEntrance("ENT-1", (-20, 0), 3)],
        ),
        [Load("Concrete", 3500, 150, 2, 1.5, 1.2, lifts=20)],
        [WorkPoint(10, 7.5, 30, 0, "WP-1")],
        source_plan_pdf="plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="section.pdf", section_m_per_pixel=0.2,
        floors=12,
        section_building_contour=[(0, 0), (0, 30), (20, 30), (20, 0)],
    )


def _catalog() -> CatalogBundle:
    optimizer = CraneConfiguration(
        "CFG", "Crane", 1, 50, 6000, 44.4, ((50, 6000),), "passport"
    )
    verified = CraneConfigurationV3(
        "CFG", "Maker", "Crane", 1, 50, 44.4,
        (CapacityPoint(50, 6000),), (50,), (5,), PASSPORT,
        tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (NORMATIVE,))


def _scenario() -> ScenarioResult:
    return ScenarioResult(
        "PASS",
        [Placement("CFG", "Crane", -5, 7.5, [0], 35, 36.5, jib_length_m=50)],
        [], [], stage1_release_verified=True,
    )


def _raw_verification(*checks: VerificationCheck):
    report = VerificationReport(VerificationStatus.INVALID, checks)
    return SimpleNamespace(
        engine_result=SimpleNamespace(verification=report),
        messages=tuple(check.code for check in checks if not check.passed),
    )


def test_verifier_defers_only_registered_logistics_and_evidence_failures(monkeypatch):
    from crane_plan import stage1_verification

    checks = (
        VerificationCheck("CAPACITY", True, 3650, 6000, "kg", "OP-1", "K1", (PASSPORT,)),
        VerificationCheck("STAGE1_ROUTE_REQUIRED", False, None, None, "", "OP-1", "K1", ()),
        VerificationCheck("SOURCE_EVIDENCE", False, 1, 0, "", "OP-1", "K1", ()),
    )
    monkeypatch.setattr(stage1_verification, "expand_stage1_operations", lambda project: ())
    monkeypatch.setattr(
        stage1_verification, "verify_candidate", lambda *args: _raw_verification(*checks)
    )

    result = verify_stage1_candidate(_project(), _scenario(), _catalog())

    assert result.technical_feasible
    assert result.deferred_codes == ("SOURCE_EVIDENCE", "STAGE1_ROUTE_REQUIRED")
    assert [check.code for check in result.checks] == [
        "CAPACITY",
        "STAGE2_LOGISTICS_REQUIRED:STAGE1_ROUTE_REQUIRED",
        "STAGE2_EVIDENCE_REQUIRED:SOURCE_EVIDENCE",
    ]
    assert all(check.passed for check in result.checks)


def test_verifier_keeps_unknown_and_capacity_height_failures_mandatory(monkeypatch):
    from crane_plan import stage1_verification

    monkeypatch.setattr(stage1_verification, "expand_stage1_operations", lambda project: ())
    for code in ("CAPACITY_INSUFFICIENT", "HEIGHT", "TOWER_ENVELOPE", "FUTURE_UNKNOWN"):
        failed = VerificationCheck(code, False, 10, 5, "m", "OP-1", "K1", (PASSPORT,))
        monkeypatch.setattr(
            stage1_verification, "verify_candidate", lambda *args, check=failed: _raw_verification(check)
        )
        result = verify_stage1_candidate(_project(), _scenario(), _catalog())
        assert not result.technical_feasible, code
        assert result.deferred_codes == (), code
        assert result.checks == (failed,), code


def test_pair_collision_is_deferred_only_when_routes_are_missing_but_geometry_is_clear(monkeypatch):
    from crane_plan import stage1_verification

    monkeypatch.setattr(stage1_verification, "expand_stage1_operations", lambda project: ())
    missing_routes = VerificationCheck(
        "SECOND_CRANE_CONFLICT", False,
        "horizontal=inf; vertical=1; clear", "pair clearance", "", None, "K1/K2", (),
        review_required=True,
    )
    collision = VerificationCheck(
        "SECOND_CRANE_CONFLICT", False,
        "horizontal=0; vertical=0; jib K1-jib K2", "pair clearance", "", None, "K1/K2", (),
    )

    monkeypatch.setattr(
        stage1_verification, "verify_candidate", lambda *args: _raw_verification(missing_routes)
    )
    deferred = verify_stage1_candidate(_project(), _scenario(), _catalog())
    assert deferred.technical_feasible
    assert deferred.deferred_codes == ("SECOND_CRANE_CONFLICT",)

    monkeypatch.setattr(
        stage1_verification, "verify_candidate", lambda *args: _raw_verification(collision)
    )
    mandatory = verify_stage1_candidate(_project(), _scenario(), _catalog())
    assert not mandatory.technical_feasible
    assert mandatory.deferred_codes == ()


def test_missing_unloading_source_is_classified_as_stage2_logistics(monkeypatch):
    from crane_plan import stage1_verification

    missing_source = VerificationCheck(
        "CONTINUOUS_SERVICE_REGION", False,
        "UNLOADING_SOURCE_MISSING", "whole building area connected to unloading",
        "", None, None, (), review_required=True,
    )
    monkeypatch.setattr(stage1_verification, "expand_stage1_operations", lambda project: ())
    monkeypatch.setattr(
        stage1_verification, "verify_candidate", lambda *args: _raw_verification(missing_source)
    )

    result = verify_stage1_candidate(_project(), _scenario(), _catalog())

    assert result.technical_feasible
    assert result.checks[0].code == "STAGE2_LOGISTICS_REQUIRED:CONTINUOUS_SERVICE_REGION"


def test_stage1_snapshot_and_hash_ignore_logistics_and_documentary_fields():
    base = _project()
    settings = CalculationSettings()
    expected = canonical_stage1_input_snapshot(base, settings, "catalog-v1")
    expected_hash = stage1_engineering_sha256(base, "catalog-v1")

    changed = deepcopy(base)
    changed.name = "Changed name"
    changed.author = "Changed author"
    changed.site.unloading_zone = [(30, 30), (35, 30), (35, 35), (30, 35)]
    changed.site.storage_zones = []
    changed.site.entrances = [SiteEntrance("ENT-2", (40, 10), 1)]
    changed.site.unloading_selection.accepted = True
    changed.site.unloading_selection.warning_comment = "confirmed route"

    assert canonical_stage1_input_snapshot(changed, settings, "catalog-v1") == expected
    assert stage1_engineering_sha256(changed, "catalog-v1") == expected_hash


def test_stage1_snapshot_changes_for_every_engineering_input_class():
    base = _project()
    settings = CalculationSettings()
    expected = canonical_stage1_input_snapshot(base, settings, "catalog-v1")

    mutations = []
    boundary = deepcopy(base)
    boundary.site.boundary[0] = (-21, -20)
    mutations.append((boundary, settings, "catalog-v1"))
    building = deepcopy(base)
    building.site.building[0] = (-1, 0)
    mutations.append((building, settings, "catalog-v1"))
    load = deepcopy(base)
    load.loads[0].load_kg += 100
    mutations.append((load, settings, "catalog-v1"))
    height = deepcopy(base)
    height.parapet_m += 1
    mutations.append((height, settings, "catalog-v1"))
    mutations.append((base, CalculationSettings(grid_step_m=3), "catalog-v1"))
    mutations.append((base, settings, "catalog-v2"))

    assert all(
        canonical_stage1_input_snapshot(project, candidate_settings, digest) != expected
        for project, candidate_settings, digest in mutations
    )
