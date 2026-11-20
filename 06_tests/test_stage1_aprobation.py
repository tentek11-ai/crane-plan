from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from pypdf import PdfReader

from crane_plan.calculation_models import CalculationSettings, CatalogBundle, SearchStatus
from crane_plan.models import Load, ProjectInput, SiteInput, WorkPoint
from crane_plan.stage1_workflow import WarningAcknowledgement


FIXTURE = Path(__file__).parent / "fixtures" / "aprobation" / "reference_case_001.json"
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
            rigging_evidence="SYNTHETIC_REFERENCE_FIXTURE; NOT FIELD-VERIFIED", rigging_verified=True,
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
    from crane_plan.portable_smoke import _one_crane_catalog

    return _one_crane_catalog()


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
    for forbidden in ("@", "private-address", "private-project-code", "named-person-marker"):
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
        assert candidate.routes == []
        checks = first.protocols[variant.candidate_id]
        assert checks and all(check.passed for check in checks)
        deferred = {
            check.operation_id for check in checks
            if check.code == "STAGE2_LOGISTICS_REQUIRED:STAGE1_ROUTE_REQUIRED"
            and check.operation_id
        }
        assert all(any(item.startswith(operation_id) for item in deferred) for operation_id in expected)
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


def test_portable_minimal_fixture_contains_only_required_stage1_inputs():
    from crane_plan.models import CalculationInputMode, UnloadingMode
    from crane_plan.portable_smoke import _one_crane_project

    project = _one_crane_project()

    assert (project.name, project.city, project.author, project.email) == ("", "", "", "")
    assert project.loads == [] and project.work_points == []
    assert project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    assert project.standard_area_case.total_kg == 1800.0
    assert project.standard_area_case.hook_allowance_m == 6.8
    assert project.plan_m_per_pixel > 0 and project.section_m_per_pixel > 0
    assert project.site.unloading_mode is UnloadingMode.AUTOMATIC
    assert len(project.site.entrances) == 1
    assert not project.restricted_zones_confirmed


def test_minimal_portable_fixture_is_deterministic_and_writes_two_preliminary_sheets(
    monkeypatch, tmp_path
):
    from crane_plan.portable_smoke import _one_crane_catalog, _one_crane_project
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1
    import crane_plan.stage1_search as search_module

    project = _one_crane_project()
    catalog = _one_crane_catalog()
    settings = reference_settings()
    phases = []
    original = search_module._search_fixed_unloading

    def observed(*args, allowed_crane_counts, **kwargs):
        phases.append(allowed_crane_counts)
        return original(*args, allowed_crane_counts=allowed_crane_counts, **kwargs)

    monkeypatch.setattr(search_module, "_search_fixed_unloading", observed)
    first = run_stage1(project, catalog, settings)
    second = run_stage1(project, catalog, settings)

    assert phases and phases[0] == (1,)
    assert first.variants and second.variants
    assert [item.candidate_id for item in first.variants] == [item.candidate_id for item in second.variants]
    selected = first.variants[0]
    assert len(selected.candidate.placements) == 1
    report = tmp_path / "minimal-stage1.pdf"
    package = accept_stage1_variant(
        first,
        selected.candidate_id,
        report,
        tmp_path / "project",
        _acknowledgement(first, selected.candidate_id),
    )
    assert len(package.sheets) == len(PdfReader(report).pages) == 2


def test_schema4_explicit_fixture_keeps_operations_and_manual_unloading(tmp_path):
    from crane_plan.models import CalculationInputMode, UnloadingMode
    from crane_plan.project_io import load_project

    source = reference_project()
    payload = source.to_dict()
    payload["schema_version"] = 4
    payload.pop("calculation_input_mode", None)
    payload.pop("standard_area_case", None)
    payload.pop("workflow_stage", None)
    payload.pop("accepted_stage1_sha256", None)
    path = tmp_path / "legacy-schema4" / "project.json"
    path.parent.mkdir()
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    restored = load_project(path)

    assert restored.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
    assert restored.standard_area_case.enabled is False
    assert restored.site.unloading_mode is UnloadingMode.MANUAL
    assert [item.to_dict() if hasattr(item, "to_dict") else item for item in restored.loads] == [
        item.to_dict() if hasattr(item, "to_dict") else item for item in source.loads
    ]
    assert [item.to_dict() if hasattr(item, "to_dict") else item for item in restored.work_points] == [
        item.to_dict() if hasattr(item, "to_dict") else item for item in source.work_points
    ]


def test_legacy_explicit_project_without_unloading_keeps_and_accepts_preliminary_arrangement(tmp_path):
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1

    project = reference_project()
    project.site.unloading_zone = []
    project.site.storage_zones = []
    settings = reference_settings()

    run = run_stage1(project, reference_catalog(), settings)

    assert run.search is not None and run.search.status is SearchStatus.COMPLETE
    assert run.variants
    selected = run.variants[0]
    checks = run.protocols[selected.candidate_id]
    assert any(check.code.startswith("STAGE2_LOGISTICS_REQUIRED") for check in checks)
    assert all(check.passed for check in checks)
    assert selected.candidate.status == "PASS_WITH_CONDITIONS"
    report = tmp_path / "legacy-stage1.pdf"
    package = accept_stage1_variant(
        run,
        selected.candidate_id,
        report,
        tmp_path / "legacy-project",
        _acknowledgement(run, selected.candidate_id),
    )
    assert package.selected_id == selected.candidate_id
    assert len(PdfReader(report).pages) in {2, 3}


def test_migrated_zone_confirmation_warning_reaches_stage1_acknowledgement():
    from crane_plan.models import RestrictedZone, RestrictedZoneKind
    from crane_plan.stage1_workflow import run_stage1

    project = reference_project()
    project.site.unloading_zone = []
    project.site.restricted_zones = [RestrictedZone(
        "legacy-zone", "Мигрированная зона", RestrictedZoneKind.FULL_EXCLUSION,
        [(20, 20), (22, 20), (22, 22), (20, 22)], 0.0, verified=False,
    )]
    project.restricted_zones_confirmed = False

    run = run_stage1(project, reference_catalog(), reference_settings())

    assert run.variants
    assert any(issue.code == "RESTRICTED_ZONE_UNVERIFIED" for issue in run.issues)
    assert all(
        "RESTRICTED_ZONE_UNVERIFIED" in run.warning_codes[item.candidate_id]
        for item in run.variants
    )


def test_minimal_standard_fixture_can_exercise_no_feasible_diagnostics():
    from dataclasses import replace
    from crane_plan.portable_smoke import _one_crane_catalog, _one_crane_project
    from crane_plan.stage1_workflow import run_stage1

    project = _one_crane_project()
    project.standard_area_case = replace(project.standard_area_case, load_kg=100_000.0)

    run = run_stage1(project, _one_crane_catalog(), reference_settings())

    assert run.search is not None and run.search.status is SearchStatus.NO_FEASIBLE
    assert run.diagnostics


def test_portable_smoke_module_entrypoint_runs_headless_fixture(monkeypatch, tmp_path, capsys):
    import crane_plan.portable_smoke as smoke

    observed = []
    monkeypatch.setattr(
        smoke,
        "run_headless_smoke",
        lambda output: observed.append(Path(output)) or {"status": "PASS"},
    )

    assert smoke.main(["--output", str(tmp_path / "smoke")]) == 0
    assert observed == [(tmp_path / "smoke").resolve()]
    assert '"status": "PASS"' in capsys.readouterr().out
