from __future__ import annotations

from copy import deepcopy

from crane_plan.geometry import distance, point_in_polygon, polygon_inside_polygon
from crane_plan.models import (
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    Placement,
    ProjectInput,
    ScenarioResult,
    SiteInput,
)
from crane_plan.zone_postprocessor import (
    accept_logistics_suggestions,
    attach_logistics_suggestions,
    suggest_logistics_zones,
)


def _project(width=120.0) -> ProjectInput:
    return ProjectInput(
        "Object", "City", 2026, "", "", 0, 30,
        SiteInput(
            [(0, 0), (width, 0), (width, 100), (0, 100)],
            [(width / 2 - 15, 40), (width / 2 + 15, 40),
             (width / 2 + 15, 60), (width / 2 - 15, 60)],
        ),
        [], [], source_plan_pdf="plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="section.pdf", section_m_per_pixel=0.1,
    )


def _scenario(*placements: Placement) -> ScenarioResult:
    return ScenarioResult(
        "PASS_WITH_CONDITIONS" if len(placements) == 2 else "PASS",
        list(placements), [], ["joint"] if len(placements) == 2 else [],
        stage1_release_verified=True,
    )


def test_one_crane_suggestions_are_valid_deterministic_and_preview_only():
    project = _project()
    scenario = _scenario(Placement("C1", "Crane", 20, 50, [], 60, 40, 60))
    before = deepcopy((project, scenario))

    first = suggest_logistics_zones(project, "VAR-1", scenario)
    second = suggest_logistics_zones(project, "VAR-1", scenario)

    assert first == second
    assert {zone.kind for zone in first} == {
        LogisticsZoneKind.UNLOADING, LogisticsZoneKind.STORAGE,
    }
    assert all(zone.assigned_crane_slots == (1,) for zone in first)
    assert all(zone.origin is LogisticsZoneOrigin.GENERATED for zone in first)
    assert all(zone.state is LogisticsZoneState.PREVIEW for zone in first)
    assert all(zone.stage1_variant_id == "VAR-1" for zone in first)
    for zone in first:
        assert polygon_inside_polygon(zone.polygon, project.site.boundary)
        assert not any(point_in_polygon(point, project.site.building) for point in zone.polygon)
        assert all(distance((20, 50), point) <= 60 + 1e-9 for point in zone.polygon)
        assert all(distance((20, 50), point) >= 3.0 - 1e-9 for point in zone.polygon)
    assert (project, scenario) == before


def test_two_cranes_prefer_common_zones_without_mutating_technical_result():
    project = _project()
    scenario = _scenario(
        Placement("C1", "Crane", 20, 50, [], 70, 40, 70),
        Placement("C2", "Crane", 100, 50, [], 70, 40, 70),
    )
    technical = deepcopy((scenario.status, scenario.placements, scenario.joint_plan))

    zones = suggest_logistics_zones(project, "VAR-COMMON", scenario)

    assert {zone.kind for zone in zones} == {
        LogisticsZoneKind.UNLOADING, LogisticsZoneKind.STORAGE,
    }
    assert all(zone.assigned_crane_slots == (1, 2) for zone in zones)
    assert (scenario.status, scenario.placements, scenario.joint_plan) == technical


def test_two_cranes_fall_back_to_separate_zones_when_no_common_fit_exists():
    project = _project(200)
    scenario = _scenario(
        Placement("C1", "Crane", 40, 50, [], 55, 40, 55),
        Placement("C2", "Crane", 160, 50, [], 55, 40, 55),
    )

    zones = suggest_logistics_zones(project, "VAR-SPLIT", scenario)

    for kind in (LogisticsZoneKind.UNLOADING, LogisticsZoneKind.STORAGE):
        assignments = {
            zone.assigned_crane_slots for zone in zones if zone.kind is kind
        }
        assert assignments == {(1,), (2,)}


def test_variant_switch_replaces_transient_suggestions_without_mutating_project():
    project = _project()
    scenario = _scenario(Placement("C1", "Crane", 20, 50, [], 60, 40, 60))
    before = deepcopy(project)

    first = attach_logistics_suggestions(project, "VAR-1", scenario)
    second = attach_logistics_suggestions(project, "VAR-2", scenario)

    assert all(zone.stage1_variant_id == "VAR-1" for zone in first.suggested_logistics_zones)
    assert all(zone.stage1_variant_id == "VAR-2" for zone in second.suggested_logistics_zones)
    assert scenario.suggested_logistics_zones == []
    assert project == before


def test_acceptance_persists_only_selected_suggestions_with_stable_valid_ids():
    project = _project()
    base = _scenario(Placement("C1", "Crane", 20, 50, [], 60, 40, 60))
    selected = attach_logistics_suggestions(project, "VAR-1", base)
    other = attach_logistics_suggestions(project, "VAR-2", base)

    accepted_first = accept_logistics_suggestions(project, "VAR-1", selected)
    ids = [zone.id for zone in accepted_first]
    accepted_second = accept_logistics_suggestions(project, "VAR-1", selected)

    assert [zone.id for zone in accepted_second] == ids
    assert all(zone.id.startswith("ZONE-") for zone in accepted_first)
    assert all(zone.state is LogisticsZoneState.VALID for zone in accepted_first)
    assert all(zone.stage1_variant_id == "VAR-1" for zone in project.site.logistics_zones)
    assert not any(zone.stage1_variant_id == "VAR-2" for zone in project.site.logistics_zones)
    assert project.site.unloading_zone
    assert project.site.storage_zones
    assert other.suggested_logistics_zones != selected.suggested_logistics_zones


def test_polygon_inside_polygon_rejects_edge_crossing_narrow_concavity():
    outer = [
        (0, 0), (100, 0), (100, 100), (51, 100),
        (51, 40), (50, 40), (50, 100), (0, 100),
    ]
    crossing = [(10, 50), (90, 50), (90, 60), (10, 60)]

    assert not polygon_inside_polygon(crossing, outer)
