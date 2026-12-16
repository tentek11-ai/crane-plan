from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from crane_plan.calculation_models import CalculationSettings, RankedVariant, VariantMetrics
from crane_plan.calculation_package import (
    build_calculation_package,
    canonical_input_snapshot,
    load_calculation_package,
    package_status,
    save_calculation_package,
)
from crane_plan.models import (
    Load,
    Placement,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)


def _project() -> ProjectInput:
    return ProjectInput(
        "Tower", "Moscow", 2026, "Author", "redacted-contact", -3.0, 30.0,
        SiteInput(
            boundary=[(-20.0, -20.0), (40.0, -20.0), (40.0, 40.0), (-20.0, 40.0)],
            building=[(0.0, 0.0), (20.0, 0.0), (20.0, 15.0), (0.0, 15.0)],
            restricted_zones=[RestrictedZone(
                "z1", "Power line", RestrictedZoneKind.FULL_EXCLUSION,
                [(25.0, 0.0), (30.0, 0.0), (30.0, 5.0), (25.0, 5.0)],
                height_m=12.0, horizontal_clearance_m=3.0, verified=True,
                source_refs=["RULE-1"],
            )],
            unloading_zone=[(-15.0, -5.0), (-10.0, -5.0), (-10.0, 0.0), (-15.0, 0.0)],
            storage_zones=[[(30.0, 20.0), (35.0, 20.0), (35.0, 25.0), (30.0, 25.0)]],
            min_crane_to_building_m=1.8,
            max_crane_to_building_m=18.0,
        ),
        [Load("Concrete", 3500.0, 150.0, 2.0, 1.5, 1.2, lifts=20,
              rigging_verified=True, rigging_evidence="PASSPORT")],
        [WorkPoint(10.0, 7.5, 30.0, 0, "WP-1")],
        hours_per_day=20.0,
        utilization=0.75,
        source_plan_pdf="C:/secret/tmp/source-plan.pdf",
        source_section_pdf="C:/secret/tmp/source-section.pdf",
        floors=12,
        tie_ins_possible=True,
        tie_length_m=12.0,
        tie_angle_deg=60.0,
        section_building_contour=[(0.0, 0.0), (0.0, 30.0), (20.0, 30.0), (20.0, 0.0)],
        organization="Designer LLC",
        project_code="PPRK-1",
        checked_by="Checker",
        approved_by="Approver",
        loads_verified=True,
        restricted_zones_confirmed=True,
    )


def _ranked(*, tie_level: float = 38.4, selected_id: str = "variant-a") -> RankedVariant:
    placement = Placement(
        "CFG", "Liebherr 130 EC-B 6", -5.0, 7.5, [0], 35.0, 36.5,
        jib_length_m=40.0,
        max_free_standing_height_m=44.4,
        accepted_crane_height_m=64.4,
        tie_in_levels_m=[tie_level],
        tie_in_stage_sections=[4],
        total_additional_sections=4,
        required_tie_length_m=12.0,
        tie_geometry_ok=True,
        tie_nearest_floors=[12],
    )
    candidate = ScenarioResult(
        "PASS_WITH_CONDITIONS", [placement], [], [],
        total_active_lifts=20, accounted_lifts=20, crane_work_hours=[10.0],
        operation_assignment_slots={"OP-W1-L1": 1}, capacity_reserve_ratio=0.2,
        stage1_release_verified=True,
    )
    metrics = VariantMetrics(
        "balanced", (0.35, 0.35, 0.30),
        {"duration_days": 1.0, "technical_reserve": 0.2},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        0.0, False, "organizational_complexity", "Стоимость не рассчитана",
    )
    return RankedVariant(selected_id, candidate, metrics, 1, "selected")


def _package(tmp_path: Path, project: ProjectInput | None = None):
    project = project or _project()
    plan = tmp_path / "plan.pdf"
    section = tmp_path / "section.pdf"
    plan.write_bytes(b"plan-v1")
    section.write_bytes(b"section-v1")
    snapshot = canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")
    package = build_calculation_package(
        snapshot, (_ranked(),), "variant-a",
        ({"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0},),
        {"plan": plan, "section": section}, "stage1-1.0",
    )
    return package, plan, section


def test_snapshot_ignores_stage2_identity_dates_and_absolute_paths():
    project = _project()
    changed = replace(
        project,
        name="Other title", city="Other city", year=2035,
        author="Other author", email="other-redacted-contact",
        organization="Other org", project_code="OTHER",
        checked_by="Other checker", approved_by="Other approver",
        source_plan_pdf="D:/another/temp/name.pdf",
        source_section_pdf="D:/another/temp/section.pdf",
    )

    assert canonical_input_snapshot(project, CalculationSettings(), "catalog-v1") == canonical_input_snapshot(
        changed, CalculationSettings(), "catalog-v1"
    )


def test_minimal_snapshot_contains_standard_case_and_geometry_not_blank_passport():
    from crane_plan.models import CalculationInputMode

    project = _project()
    project.calculation_input_mode = CalculationInputMode.STANDARD_AREA
    project.loads = []
    project.work_points = []
    project.name = project.city = project.author = project.email = ""

    snapshot = canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")

    assert snapshot["standard_area_case"]["total_kg"] == 1800.0
    assert snapshot["standard_area_case"]["hook_allowance_m"] == 6.8
    assert "author" not in json.dumps(snapshot, ensure_ascii=False)


def test_settings_snapshot_records_catalog_mode_and_changes_canonical_input():
    project = _project()
    commercial = canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")
    research = canonical_input_snapshot(
        project, replace(CalculationSettings(), catalog_mode="research"), "catalog-v1"
    )

    assert commercial["settings"]["catalog_mode"] == "commercial"
    assert research["settings"]["catalog_mode"] == "research"
    assert commercial != research


def test_selected_unloading_geometry_does_not_change_engineering_snapshot():
    project = _project()
    first = canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")
    project.site.unloading_zone[0] = (
        project.site.unloading_zone[0][0] + 0.5,
        project.site.unloading_zone[0][1],
    )

    assert first == canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")


def test_settings_numeric_canonicalization_equates_integral_int_and_float_only(tmp_path):
    integral = CalculationSettings(
        grid_step_m=2,
        local_step_m=1,
        jib_step_m=10,
        time_limit_s=60,
        seed=4,
        priority="speed",
        fixed_assignments=((0, 0, 1),),
    )
    floating = replace(
        integral,
        grid_step_m=2.0,
        local_step_m=1.0,
        jib_step_m=10.0,
        time_limit_s=60.0,
    )

    integral_snapshot = canonical_input_snapshot(_project(), integral, "catalog-v1")
    floating_snapshot = canonical_input_snapshot(_project(), floating, "catalog-v1")
    assert integral_snapshot == floating_snapshot
    plan = tmp_path / "plan.pdf"
    section = tmp_path / "section.pdf"
    plan.write_bytes(b"plan")
    section.write_bytes(b"section")
    integral_package = build_calculation_package(
        integral_snapshot, (_ranked(),), "variant-a", (),
        {"plan": plan, "section": section}, "stage1-1.0",
    )
    floating_package = build_calculation_package(
        floating_snapshot, (_ranked(),), "variant-a", (),
        {"plan": plan, "section": section}, "stage1-1.0",
    )
    assert integral_package.input_sha256 == floating_package.input_sha256
    with pytest.raises(ValueError, match="time_limit_s"):
        canonical_input_snapshot(
            _project(), replace(integral, time_limit_s="60"), "catalog-v1",
        )


@pytest.mark.parametrize("mutation", ["point", "load", "zone", "settings", "catalog", "tie"])
def test_every_engineering_input_changes_the_snapshot(mutation):
    project = _project()
    settings = CalculationSettings()
    catalog = "catalog-v1"
    if mutation == "point":
        project.work_points[0].x += 0.25
    elif mutation == "load":
        project.loads[0].load_kg += 1.0
    elif mutation == "zone":
        project.site.restricted_zones[0].height_m += 1.0
    elif mutation == "settings":
        settings = replace(settings, grid_step_m=2.0)
    elif mutation == "catalog":
        catalog = "catalog-v2"
    elif mutation == "tie":
        project.tie_angle_deg = 55.0

    assert canonical_input_snapshot(project, settings, catalog) != canonical_input_snapshot(
        _project(), CalculationSettings(), "catalog-v1"
    )


def test_build_is_deterministic_and_rejects_unknown_selection(tmp_path):
    package, plan, section = _package(tmp_path)
    rebuilt = build_calculation_package(
        package.input_snapshot, (_ranked(),), "variant-a",
        ({"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0},),
        {"section": section, "plan": plan}, "stage1-1.0",
    )
    assert rebuilt.input_sha256 == package.input_sha256
    assert rebuilt.canonical_sha256 == package.canonical_sha256
    assert rebuilt.sheet_manifest_sha256 == package.sheet_manifest_sha256

    with pytest.raises(ValueError, match="selected"):
        build_calculation_package(
            package.input_snapshot, (_ranked(),), "missing", (), {"plan": plan}, "stage1-1.0"
        )


def test_status_distinguishes_current_stale_and_corrupt_sheet(tmp_path):
    project = _project()
    package, plan, _ = _package(tmp_path, project)
    assert package_status(package, project, CalculationSettings(), "catalog-v1", "stage1-1.0") == "CURRENT"

    author_only = replace(project, author="Another", approved_by="Someone")
    assert package_status(package, author_only, CalculationSettings(), "catalog-v1", "stage1-1.0") == "CURRENT"

    moved = replace(project, work_points=[replace(project.work_points[0], x=11.0)])
    assert package_status(package, moved, CalculationSettings(), "catalog-v1", "stage1-1.0") == "STALE"
    assert package_status(package, project, CalculationSettings(), "catalog-v2", "stage1-1.0") == "STALE"
    assert package_status(package, project, CalculationSettings(), "catalog-v1", "stage1-2.0") == "STALE"

    plan.write_bytes(b"tampered")
    assert package_status(package, project, CalculationSettings(), "catalog-v1", "stage1-1.0") == "CORRUPT"


def test_tie_input_stales_and_accepted_schedule_tampering_corrupts(tmp_path):
    project = _project()
    package, _, _ = _package(tmp_path, project)
    tie_changed = replace(project, tie_length_m=10.0)
    assert package_status(package, tie_changed, CalculationSettings(), "catalog-v1", "stage1-1.0") == "STALE"

    ranked = json.loads(json.dumps(package.ranked_variants, ensure_ascii=False))
    ranked[0]["candidate"]["placements"][0]["tie_in_levels_m"] = [43.4]
    forged = replace(package, ranked_variants=tuple(ranked))
    assert package_status(forged, project, CalculationSettings(), "catalog-v1", "stage1-1.0") == "CORRUPT"


def test_save_load_archives_previous_package_and_fails_closed(tmp_path):
    package, _, _ = _package(tmp_path)
    target = tmp_path / "calculation-package.json"
    save_calculation_package(target, package)
    loaded = load_calculation_package(target)
    assert loaded.canonical_sha256 == package.canonical_sha256
    assert [item.sha256 for item in loaded.sheets] == [item.sha256 for item in package.sheets]

    save_calculation_package(target, package)
    archives = sorted(tmp_path.glob("calculation-package.archive.*.json"))
    assert [item.name for item in archives] == ["calculation-package.archive.001.json"]
    assert load_calculation_package(archives[0]).canonical_sha256 == package.canonical_sha256

    target.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="calculation package"):
        load_calculation_package(target)

    target.write_text(json.dumps({"schema_version": 999}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        load_calculation_package(target)


def test_non_finite_values_are_rejected(tmp_path):
    project = _project()
    project.work_points[0].x = float("nan")
    with pytest.raises(ValueError, match="finite"):
        canonical_input_snapshot(project, CalculationSettings(), "catalog-v1")


def test_project_io_keeps_calculation_package_in_a_separate_boundary(tmp_path):
    from crane_plan.project_io import load_project_calculation_package, save_project_calculation_package

    package, _, _ = _package(tmp_path)
    project_folder = tmp_path / "project"
    target = save_project_calculation_package(project_folder, package)

    assert target == project_folder / "calculation" / "accepted-package.json"
    assert not (project_folder / "project.json").exists()
    loaded = load_project_calculation_package(project_folder)
    assert loaded.canonical_sha256 == package.canonical_sha256


def test_archive_keeps_immutable_portable_sheet_artifacts(tmp_path):
    project_folder = tmp_path / "project"
    target = project_folder / "calculation" / "accepted-package.json"
    package_v1, plan, _ = _package(tmp_path)
    save_calculation_package(target, package_v1)

    plan.write_bytes(b"plan-v2")
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    package_v2 = build_calculation_package(
        snapshot, (_ranked(selected_id="variant-b"),), "variant-b",
        ({"code": "CAPACITY", "status": "PASS"},),
        {"plan": plan, "section": tmp_path / "section.pdf"}, "stage1-1.0",
    )
    save_calculation_package(target, package_v2)

    moved = tmp_path / "moved-project"
    shutil.move(str(project_folder), moved)
    current = load_calculation_package(moved / "calculation" / "accepted-package.json")
    archived = load_calculation_package(moved / "calculation" / "accepted-package.archive.001.json")
    current_plan = next(item for item in current.sheets if item.logical_role == "plan")
    archived_plan = next(item for item in archived.sheets if item.logical_role == "plan")

    assert Path(current_plan.path).read_bytes() == b"plan-v2"
    assert Path(archived_plan.path).read_bytes() == b"plan-v1"
    assert Path(current_plan.path).parent.name == "artifacts"
    assert Path(archived_plan.path).parent.name == "artifacts"
    assert current_plan.path != archived_plan.path


def test_build_rejects_incomplete_snapshot_before_hashing(tmp_path):
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")
    with pytest.raises(ValueError, match="snapshot"):
        build_calculation_package(
            {"catalog_digest": "x"}, (_ranked(),), "variant-a",
            ({"code": "CAPACITY", "status": "PASS"},), {"plan": sheet}, "stage1-1.0",
        )


def test_build_rejects_malformed_ranked_variant_with_controlled_error(tmp_path):
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    with pytest.raises(ValueError, match="ranked"):
        build_calculation_package(
            snapshot, (1,), "variant-a",
            ({"code": "CAPACITY", "status": "PASS"},), {"plan": sheet}, "stage1-1.0",
        )


@pytest.mark.parametrize(
    ("section", "bad_value"),
    [
        ("ranked_variants", [1]),
        ("checks", ["not-a-check"]),
    ],
)
def test_load_and_status_fail_closed_on_malformed_canonical_types(tmp_path, section, bad_value):
    package, _, _ = _package(tmp_path)
    target = tmp_path / "package.json"
    save_calculation_package(target, package)
    raw = json.loads(target.read_text(encoding="utf-8"))
    raw["canonical"][section] = bad_value
    target.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="calculation package"):
        load_calculation_package(target)

    forged = replace(package, **{section: tuple(bad_value)})
    assert package_status(forged, _project(), CalculationSettings(), "catalog-v1", "stage1-1.0") == "CORRUPT"


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda snapshot, ranked: snapshot["vertical"].__setitem__("pit_bottom_m", "not-a-number"), "pit_bottom"),
        (lambda snapshot, ranked: snapshot["tie_inputs"].__setitem__("tie_ins_possible", 1), "tie_ins_possible"),
        (lambda snapshot, ranked: setattr(ranked.candidate.placements[0], "tie_in_stage_sections", [-1]), "tie"),
        (lambda snapshot, ranked: setattr(ranked.candidate.placements[0], "tie_in_stage_sections", [4, 1]), "tie"),
    ],
)
def test_build_rejects_invalid_engineering_value_types_and_tie_stages(tmp_path, mutate, match):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    ranked = _ranked()
    mutate(snapshot, ranked)
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")
    with pytest.raises(ValueError, match=match):
        build_calculation_package(
            snapshot, (ranked,), "variant-a",
            ({"code": "CAPACITY", "status": "PASS"},), {"plan": sheet}, "stage1-1.0",
        )


@pytest.mark.parametrize("path_kind", ["absolute", "traversal", "digest-name"])
def test_loader_rejects_sheet_paths_outside_strict_artifact_name(tmp_path, path_kind):
    package, _, _ = _package(tmp_path)
    target = tmp_path / "calculation" / "accepted-package.json"
    save_calculation_package(target, package)
    raw = json.loads(target.read_text(encoding="utf-8"))
    original = raw["sheets"][0]["path"]
    artifact = target.parent / Path(original)
    if path_kind == "absolute":
        bad_path = str(artifact.resolve())
    elif path_kind == "traversal":
        bad_path = f"artifacts/../{original}"
    else:
        wrong = target.parent / "artifacts" / f"{'0' * 64}.pdf"
        shutil.copy2(artifact, wrong)
        bad_path = wrong.relative_to(target.parent).as_posix()
    raw["sheets"][0]["path"] = bad_path
    target.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="calculation package"):
        load_calculation_package(target)


def test_loader_rejects_symlinked_sheet_artifact(tmp_path):
    package, _, _ = _package(tmp_path)
    target = tmp_path / "calculation" / "accepted-package.json"
    save_calculation_package(target, package)
    raw = json.loads(target.read_text(encoding="utf-8"))
    artifact = target.parent / Path(raw["sheets"][0]["path"])
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(artifact.read_bytes())
    artifact.unlink()
    try:
        artifact.symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    with pytest.raises(ValueError, match="calculation package"):
        load_calculation_package(target)


@pytest.mark.parametrize(
    ("mutation", "match"),
    [
        ("check-measured-string", "measured"),
        ("lift-counter-string", "total_active_lifts"),
        ("impossible-accepted-height", "accepted_crane_height"),
    ],
)
def test_build_rejects_non_numeric_evidence_and_impossible_tie_height(tmp_path, mutation, match):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    ranked = _ranked()
    check = {"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0}
    if mutation == "check-measured-string":
        check["measured"] = "nonsense"
    elif mutation == "lift-counter-string":
        ranked.candidate.total_active_lifts = "oops"
    else:
        ranked.candidate.placements[0].accepted_crane_height_m = 999.0
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")

    with pytest.raises(ValueError, match=match):
        build_calculation_package(
            snapshot, (ranked,), "variant-a", (check,), {"plan": sheet}, "stage1-1.0"
        )


def test_build_accepts_untied_height_below_passport_maximum(tmp_path):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    ranked = _ranked()
    placement = ranked.candidate.placements[0]
    placement.accepted_crane_height_m = 40.0
    placement.tie_in_levels_m = []
    placement.tie_in_stage_sections = []
    placement.total_additional_sections = 0
    placement.tie_nearest_floors = []
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")

    package = build_calculation_package(
        snapshot,
        (ranked,),
        "variant-a",
        ({"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0},),
        {"plan": sheet},
        "stage1-1.0",
    )

    assert package.selected_id == "variant-a"


def test_build_accepts_unwrapped_sector_end_for_zero_crossing(tmp_path):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    ranked = _ranked()
    placement = ranked.candidate.placements[0]
    placement.allowed_sector_start_deg = 350.0
    placement.allowed_sector_end_deg = 380.0
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")

    package = build_calculation_package(
        snapshot,
        (ranked,),
        "variant-a",
        ({"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0},),
        {"plan": sheet},
        "stage1-1.0",
    )

    stored = package.ranked_variants[0]["candidate"]["placements"][0]
    assert stored["allowed_sector_start_deg"] == 350.0
    assert stored["allowed_sector_end_deg"] == 380.0


@pytest.mark.parametrize("prefix", ("allowed_sector", "tower_exclusion"))
def test_build_rejects_unwrapped_sector_end_without_start(tmp_path, prefix):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    ranked = _ranked()
    placement = ranked.candidate.placements[0]
    setattr(placement, f"{prefix}_start_deg", None)
    setattr(placement, f"{prefix}_end_deg", 700.0)
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")

    with pytest.raises(ValueError, match="requires a start"):
        build_calculation_package(
            snapshot,
            (ranked,),
            "variant-a",
            ({"code": "CAPACITY", "status": "PASS", "measured": 3500.0, "limit": 6000.0},),
            {"plan": sheet},
            "stage1-1.0",
        )


def test_build_accepts_verified_tie_plan_structured_text(tmp_path):
    snapshot = canonical_input_snapshot(_project(), CalculationSettings(), "catalog-v1")
    sheet = tmp_path / "plan.pdf"
    sheet.write_bytes(b"plan")
    check = {
        "code": "TIE_PLAN_VERIFIED",
        "status": "PASS",
        "passed": True,
        "measured_value": "height=64.4; levels=(38.4,); sections=(4,)",
        "limit": "height=64.4; levels=(38.4,); sections=(4,)",
    }

    package = build_calculation_package(
        snapshot,
        (_ranked(),),
        "variant-a",
        (check,),
        {"plan": sheet},
        "stage1-1.0",
    )

    assert package.checks == (check,)

