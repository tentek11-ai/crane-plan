from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from pypdf import PdfReader

from crane_plan.calculation_models import CalculationSettings, CatalogBundle, SearchStatus
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import CraneConfiguration, Load, ProjectInput, SiteInput, WorkPoint
from crane_plan.stage1_workflow import WarningAcknowledgement


FIXTURE = Path(__file__).parent / "fixtures" / "aprobation" / "reference_case_001.json"
PASSPORT = SourceLocator(SourceKind.PASSPORT, "verified-crane-passport", "load chart", sha256="a" * 64)
NORMATIVE = SourceLocator(SourceKind.NORMATIVE, "engineering-rule", "stage 1", sha256="b" * 64)


def _data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def reference_project() -> ProjectInput:
    source = _data()["project"]
    loads = []
    for item in source["loads"]:
        length, width, height = item["dimensions_m"]
        loads.append(Load(
            item["name"], item["load_kg"], item["rigging_kg"], length, width, height,
            lifts=item["lifts"], rigging_height_m=item["rigging_height_m"],
            rigging_type="four-leg sling", rigging_branch_count=4,
            sling_identification="REFERENCE-SLING", rigging_capacity_kg=6000.0,
            rigging_evidence="verified reference evidence", rigging_verified=True,
        ))
    points = [
        WorkPoint(
            item["point_m"][0], item["point_m"][1], item["level_m"],
            item["primary_load_index"], item["id"],
            critical_load_indices=item["critical_load_indices"],
        )
        for item in source["work_points"]
    ]
    return ProjectInput(
        source["name"], source["city"], source["year"], "", "",
        source["pit_bottom_m"], source["parapet_m"],
        SiteInput(
            boundary=[tuple(item) for item in source["site_boundary"]],
            building=[tuple(item) for item in source["building_contour"]],
            unloading_zone=[tuple(item) for item in source["unloading_zone"]],
            min_crane_to_building_m=1.0, max_crane_to_building_m=30.0,
        ),
        loads, points,
        hours_per_day=source["hours_per_day"], utilization=source["utilization"],
        protective_screen_possible=True,
        source_plan_pdf="reference-plan.pdf", plan_m_per_pixel=source["plan_m_per_pixel"],
        source_section_pdf="reference-section.pdf", section_m_per_pixel=source["section_m_per_pixel"],
        floors=source["floors"], tie_ins_possible=source["tie_ins_possible"],
        tie_length_m=source["tie_length_m"], tie_angle_deg=source["tie_angle_deg"],
        section_building_contour=[tuple(item) for item in source["section_building_contour"]],
        restricted_zones_confirmed=True, loads_verified=True,
    )


def reference_catalog() -> CatalogBundle:
    optimizer = CraneConfiguration(
        "REFERENCE-CRANE-20", "Liebherr 130 EC-B 6", 1, 20.0, 6000.0, 44.4,
        ((0.0, 6000.0), (20.0, 6000.0)), "verified passport",
    )
    verified = CraneConfigurationV3(
        "REFERENCE-CRANE-20", "Liebherr", "130 EC-B 6", 1, 20.0, 44.4,
        (CapacityPoint(0.0, 6000.0), CapacityPoint(20.0, 6000.0)),
        (5.0, 10.0, 15.0, 20.0), (5.0,), PASSPORT,
        tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (NORMATIVE,))


def reference_settings(*, time_limit_s: float = 30.0) -> CalculationSettings:
    return CalculationSettings(
        grid_step_m=6.0, local_step_m=6.0, jib_step_m=5.0,
        time_limit_s=time_limit_s, seed=17, priority="balanced",
    )


def _operation_ids(project: ProjectInput) -> set[str]:
    return {
        f"OP-W{point_index + 1}-L{load_index + 1}"
        for point_index, point in enumerate(project.work_points)
        for load_index in point.assigned_load_indices()
        if 0 <= load_index < len(project.loads) and project.loads[load_index].active
    }


def _acknowledgement(run, candidate_id: str) -> WarningAcknowledgement | None:
    warnings = run.warning_codes[candidate_id]
    return WarningAcknowledgement("Test engineer", "Reference case reviewed", warnings) if warnings else None


def test_fixture_is_neutral_and_expands_all_five_operations():
    from crane_plan.stage1_search import expand_stage1_operations

    raw = FIXTURE.read_text(encoding="utf-8").casefold()
    project = reference_project()
    operations = expand_stage1_operations(project)

    assert _data()["expected"]["active_operation_count"] == 5
    assert [item.request_id for item in operations] == [
        "W1-L1-unloading", "W1-L2-unloading", "W2-L1-unloading",
        "W2-L3-unloading", "W3-L3-unloading",
    ]
    for forbidden in ("@", "private-address", "private-project-code", "мигин", "tentek"):
        assert forbidden not in raw


def test_real_workflow_is_deterministic_and_every_operation_is_owned_routed_and_verified():
    from crane_plan.calculation_package import ranked_variant_fingerprint
    from crane_plan.stage1_workflow import run_stage1

    project = reference_project()
    catalog = reference_catalog()
    settings = reference_settings()
    first = run_stage1(project, catalog, settings)
    second = run_stage1(project, catalog, settings)

    assert first.search is not None and first.search.status is SearchStatus.COMPLETE
    assert first.search.checked > 0 and first.variants
    assert [item.candidate_id for item in first.variants] == [item.candidate_id for item in second.variants]
    assert [ranked_variant_fingerprint(item) for item in first.variants] == [
        ranked_variant_fingerprint(item) for item in second.variants
    ]
    expected = _operation_ids(project)
    for variant in first.variants:
        candidate = variant.candidate
        assert candidate.stage1_release_verified
        assert set(candidate.operation_assignment_slots) == expected
        assert {route.operation_id for route in candidate.routes if ":" not in route.operation_id} == expected
        checks = first.protocols[variant.candidate_id]
        assert checks and all(check.passed for check in checks)
        checked = {check.operation_id for check in checks if check.operation_id}
        assert all(any(item == operation_id or item.startswith(f"{operation_id}-") for item in checked)
                   for operation_id in expected)


def test_real_acceptance_writes_current_two_sheet_package(tmp_path):
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    project = reference_project()
    catalog = reference_catalog()
    settings = reference_settings()
    run = run_stage1(project, catalog, settings)
    selected = next(item for item in run.variants if len(item.candidate.placements) == 1)
    report = tmp_path / "reports" / "stage1.pdf"

    package = accept_stage1_variant(
        run, selected.candidate_id, report, tmp_path / "project",
        _acknowledgement(run, selected.candidate_id),
    )

    assert len(PdfReader(str(report)).pages) == 2
    assert len(package.sheets) == 2
    gate = stage2_gate(tmp_path / "project", project, settings, catalog.digest, run.algorithm_version)
    assert gate.unlocked and gate.status == "CURRENT"


def test_real_impossible_case_has_structured_measured_diagnostics():
    from crane_plan.stage1_workflow import run_stage1

    project = deepcopy(reference_project())
    for load in project.loads:
        load.load_kg = 100_000.0

    run = run_stage1(project, reference_catalog(), reference_settings())

    assert run.search is not None and run.search.status is SearchStatus.NO_FEASIBLE
    assert not run.variants and run.diagnostics
    assert all(issue.code.startswith("SEARCH_") and issue.object_ref for issue in run.diagnostics)
    assert any("100" in issue.message or "кг" in issue.message for issue in run.diagnostics), [
        issue.message for issue in run.diagnostics
    ]


def test_real_deadline_reports_time_limited_without_fabricated_candidates():
    from crane_plan.stage1_workflow import run_stage1

    run = run_stage1(reference_project(), reference_catalog(), reference_settings(time_limit_s=1e-12))

    assert run.search is not None and run.search.status is SearchStatus.TIME_LIMITED
    assert run.search.elapsed_s >= 0
    assert "TIME_LIMITED" in run.no_result_reason
