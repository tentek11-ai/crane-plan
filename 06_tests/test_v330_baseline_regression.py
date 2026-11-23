from __future__ import annotations

import json

from pypdf import PdfReader

from crane_plan.calculation_models import CatalogBundle, CalculationSettings, SearchStatus
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import (
    CraneConfiguration,
    Load,
    Placement,
    ProjectInput,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)
from crane_plan.project_io import load_project, save_project
from crane_plan.report import generate_report
from crane_plan.stage1_workflow import run_stage1


def _baseline_project() -> ProjectInput:
    return ProjectInput(
        name="", city="", year=2026, author="", email="",
        pit_bottom_m=-3.0, parapet_m=30.0,
        site=SiteInput(
            boundary=[(0, 0), (50, 0), (50, 50), (0, 50)],
            building=[(10, 10), (20, 10), (20, 20), (10, 20)],
            unloading_zone=[(1, 1), (5, 1), (5, 5), (1, 5)],
        ),
        loads=[], work_points=[], source_plan_pdf="plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="section.pdf", section_m_per_pixel=0.1,
        section_building_contour=[(0, 0), (10, 0), (10, 33), (0, 33)],
        floors=10, restricted_zones_confirmed=False,
    )


def _baseline_catalog() -> CatalogBundle:
    passport = SourceLocator(SourceKind.PASSPORT, "passport", "p. 1", sha256="a" * 64)
    normative = SourceLocator(SourceKind.NORMATIVE, "rule", "clause 1", sha256="b" * 64)
    optimizer = CraneConfiguration(
        "CFG", "Test EC-B", 1, 30, 5000, 50,
        ((0, 5000), (30, 1800)), "passport",
    )
    verified = CraneConfigurationV3(
        "CFG", "Maker", "Test EC-B", 1, 30, 50,
        (CapacityPoint(0, 5000), CapacityPoint(30, 1800)),
        (5, 10, 15, 20, 25, 30), (5,), passport,
        tower_width_m=2.0, jib_structural_height_m=2.0,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (normative,))


def _report_project() -> ProjectInput:
    project = ProjectInput(
        "Жилой дом", "Москва", 2026, "", "", -3, 45,
        SiteInput(
            [(-50, -50), (50, -50), (50, 50), (-50, 50)],
            [(-10, -10), (10, -10), (10, 10), (-10, 10)],
        ),
        [Load("Бадья", 2600, 100, 1.8, 1.8, 2.4, 100)],
        [WorkPoint(0, 0, 48, 0)],
        protective_screen_possible=True,
    )
    project.organization = "Тестовая организация"
    project.project_code = "TEST-PPRK-01"
    project.checked_by = "Проверяющий"
    project.approved_by = "Утверждающий"
    return project


def test_stage1_baseline_snapshot_without_postprocessors():
    run = run_stage1(
        _baseline_project(), _baseline_catalog(), CalculationSettings(time_limit_s=5)
    )

    assert run.search is not None
    assert run.search.status is SearchStatus.COMPLETE
    assert [
        (
            variant.candidate_id,
            [
                (placement.crane_id, round(placement.x, 3), round(placement.y, 3),
                 placement.jib_length_m)
                for placement in variant.candidate.placements
            ],
        )
        for variant in run.variants
    ] == [
        # 3.3 deliberately removes the legacy unloading-zone tie-breaker;
        # this is the locked logistics-neutral technical baseline.
        ("VAR-2B728800947EAFDF", [("CFG", 7.0, 21.0, 20.0)]),
        ("VAR-B3F5DB2613100133", [("CFG", 27.0, 16.0, 20.0)]),
        ("VAR-E8D6462AE18A4B61", [("CFG", 15.0, 9.0, 15.0)]),
    ]


def test_base_report_page_count_without_optional_stability_sheet(tmp_path):
    project = _report_project()
    scenario = ScenarioResult(
        "PASS", [Placement("c", "130 EC-B 6", -20, 0, [0], 25, 55)], [], [], 3.5, 1
    )

    output = generate_report(tmp_path / "baseline.pdf", project, [scenario])

    assert len(PdfReader(output).pages) == 16
    assert "stability_analysis" not in project.to_dict()


def test_schema6_project_round_trip_preserves_legacy_site_projection(tmp_path):
    source = save_project(tmp_path / "source", _report_project())
    source_payload = json.loads(source.read_text(encoding="utf-8"))
    restored = load_project(source)
    saved = save_project(tmp_path / "round-trip", restored)
    saved_payload = json.loads(saved.read_text(encoding="utf-8"))

    assert source_payload["schema_version"] == 6
    assert saved_payload["schema_version"] == 6
    assert saved_payload["site"] == source_payload["site"]
    assert "stability_analysis" not in saved_payload


def test_legacy_release_payload_does_not_synthesize_approval(tmp_path):
    source = save_project(tmp_path / "legacy", _report_project())
    payload = json.loads(source.read_text(encoding="utf-8"))
    release = payload["pprk_release"]
    release.pop("approved_release_sha256", None)
    release.pop("approved_at", None)
    release.pop("approved_by", None)
    release["future_unknown_field"] = "ignored"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    restored = load_project(source)

    assert restored.pprk_release.approved_release_sha256 == ""
    assert restored.pprk_release.approved_at == ""
    assert restored.pprk_release.approved_by == ""
