from __future__ import annotations

from pypdf import PdfReader
import pytest

from crane_plan.calculation_models import CalculationSettings, CatalogBundle, SearchStatus
from crane_plan.models import Load, ProjectInput, SiteInput, WorkPoint
from crane_plan.optimizer import optimize
from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
from crane_plan.stage1_workflow import preview_stage1_variant, run_stage1


def joint_project() -> ProjectInput:
    return ProjectInput(
        "ANON-JOINT", "RF", 2026, "", "", 0, 10,
        SiteInput(
            [(0, 0), (140, 0), (140, 80), (0, 80)],
            [(20, 30), (120, 30), (120, 50), (20, 50)],
            unloading_zone=[(68, 18), (72, 18), (72, 22), (68, 22)],
            max_crane_to_building_m=10,
        ),
        [Load("A", 500, 50, 1, 1, 1, lifts=3,
              rigging_evidence="ANON-SLING", rigging_verified=True),
         Load("B", 700, 50, 1, 1, 1, lifts=2,
              rigging_evidence="ANON-SLING", rigging_verified=True),
         Load("C", 900, 50, 1, 1, 1, lifts=1,
              rigging_evidence="ANON-SLING", rigging_verified=True)],
        [WorkPoint(30, 35, 10, 0, "W1", critical_load_indices=[0, 1]),
         WorkPoint(110, 45, 10, 0, "W2", critical_load_indices=[0, 2]),
         WorkPoint(70, 30, 10, 2, "W3", critical_load_indices=[2])],
        protective_screen_possible=True,
        source_plan_pdf="anonymized-plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="anonymized-section.pdf", section_m_per_pixel=0.1,
        floors=3, tie_ins_possible=False,
        section_building_contour=[(0, 0), (0, 10), (100, 10), (100, 0)],
        restricted_zones_confirmed=True, loads_verified=True,
        route_angle_step_deg=90, route_radius_step_m=10,
    )


def joint_catalog() -> CatalogBundle:
    from crane_plan.portable_smoke import _joint_catalog

    return _joint_catalog()


def test_real_joint_optimizer_uses_supported_mast_heights_for_jib_levels():
    project, catalog = joint_project(), joint_catalog()
    assert all("SYNTHETIC_JOINT_ONLY" in item.source for item in catalog.optimizer)
    assert all("NOT MANUFACTURER-CONFIRMED" in item.source.note for item in catalog.verified)
    candidates = optimize(
        project, list(catalog.optimizer), max_variants=8,
        candidate_points=((40, 20), (100, 20)),
        passport_dimensions={item.id: (item.tower_width_m, item.jib_structural_height_m)
                             for item in catalog.verified},
    )
    pairs = [item for item in candidates if len(item.placements) == 2]
    assert pairs, [item.reasons for item in candidates]
    verified = [verify_candidate(project, item, expand_stage1_operations(project), catalog)
                for item in pairs]
    assert any(item.release_allowed for item in verified), [item.messages for item in verified]
    accepted = next(item for item, result in zip(pairs, verified) if result.release_allowed)
    levels = sorted(item.jib_level_m for item in accepted.placements)
    assert levels[1] - levels[0] >= accepted.joint_plan.vertical_separation_m
    assert all(
        item.accepted_crane_height_m - item.jib_level_m
        == pytest.approx(accepted.joint_plan.jib_structural_height_m)
        for item in accepted.placements
    )


def test_deferred_storage_does_not_destroy_preliminary_two_crane_arrangement():
    project, catalog = joint_project(), joint_catalog()
    project.site.unloading_zone = []
    project.site.storage_zones = [[(0, 70), (5, 70), (5, 75), (0, 75)]]

    candidates = optimize(
        project,
        list(catalog.optimizer),
        max_variants=8,
        candidate_points=((40, 20), (100, 20)),
        passport_dimensions={
            item.id: (item.tower_width_m, item.jib_structural_height_m)
            for item in catalog.verified
        },
        allowed_crane_counts=(2,),
        defer_logistics=True,
    )

    pairs = [item for item in candidates if len(item.placements) == 2]
    assert pairs, [item.reasons for item in candidates]
    assert all(not item.routes for item in pairs)


def test_real_two_crane_search_verifies_five_operations_and_defers_routes(tmp_path):
    project, catalog = joint_project(), joint_catalog()
    settings = CalculationSettings(grid_step_m=20, local_step_m=20, time_limit_s=30, seed=17)
    run = run_stage1(project, catalog, settings)
    assert not run.issues
    assert run.search.status is SearchStatus.COMPLETE
    assert run.variants, [(item.code, item.message) for item in run.diagnostics]
    assert all(len(item.candidate.placements) == 2 for item in run.variants)
    selected = run.variants[0]
    checks = run.protocols[selected.candidate_id]
    assert checks and all(item.passed for item in checks)
    deferred_routes = {
        item.operation_id for item in checks
        if item.code == "STAGE2_LOGISTICS_REQUIRED:PAIR_ROUTE_EVIDENCE_REQUIRED"
    }
    assert len(deferred_routes) == 5
    assert all(
        item.passed
        for item in checks
        if item.code in {"REACH", "CAPACITY_INSUFFICIENT", "HEIGHT"}
    )
    report = tmp_path / "reports" / "joint.pdf"
    preview_stage1_variant(run, selected.candidate_id, report, project_dir=tmp_path,
                          current_project=project, current_settings=settings)
    assert len(PdfReader(str(report)).pages) == 3
