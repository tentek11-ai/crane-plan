"""Compatibility of delivery-point assignments and saved load activity."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from crane_plan.app import CranePlanApp
from crane_plan.models import (
    CalculationInputMode,
    Load,
    ProposalOrigin,
    SiteEntrance,
    UnloadingMode,
    UnloadingZoneProposal,
    UnloadingZoneSelection,
    WorkflowStage,
    WorkPoint,
)
from crane_plan.project_io import load_project, save_project
from crane_plan.restricted_zones import tower_is_allowed, validate_zone


ROOT = Path(__file__).parents[1]


@pytest.fixture
def legacy_payload():
    return {
        "name": "Legacy project",
        "city": "Moscow",
        "year": 2026,
        "author": "",
        "email": "",
        "pit_bottom_m": -3,
        "parapet_m": 45,
        "site": {
            "boundary": [[-50, -50], [50, -50], [50, 50], [-50, 50]],
            "building": [[-10, -10], [10, -10], [10, 10], [-10, 10]],
        },
        "loads": [
            {
                "name": f"Load {index}",
                "load_kg": 1000,
                "rigging_kg": 100,
                "length_m": 2,
                "width_m": 1,
                "height_m": 1,
                "active": active,
            }
            for index, active in enumerate([True, False, True, False, True])
        ],
        "work_points": [
            {"x": 1, "y": 2, "level_m": 48, "load_index": 2,
             "name": "Legacy point", "special_roof_load": True},
        ],
    }


def test_legacy_positional_work_point_retains_all_fields():
    point = WorkPoint(1, 2, 48, 2, "Legacy point", True)

    assert point.assigned_load_indices() == (2,)
    assert point.critical_load_indices == []
    assert point.point == (1, 2)
    assert point.level_m == 48
    assert point.name == "Legacy point"
    assert point.special_roof_load is True


@pytest.mark.parametrize("indices", [[1, 3, 4], [1, 3, 1, 4, 3]])
def test_explicit_loads_override_legacy_index_and_deduplicate_in_order(indices):
    point = WorkPoint(1, 2, 48, 2, critical_load_indices=indices)

    assert point.assigned_load_indices() == (1, 3, 4)
    assert point.load_index == 2
    assert point.critical_load_indices == indices


def test_empty_explicit_assignments_fall_back_to_legacy_index():
    point = WorkPoint(1, 2, 48, 2, critical_load_indices=[])

    assert point.assigned_load_indices() == (2,)


def test_invalid_explicit_indices_are_retained_for_validation():
    point = WorkPoint(1, 2, 48, 2, critical_load_indices=[-1, 99, 1, 99, -1])

    assert point.assigned_load_indices() == (-1, 99, 1)


def test_default_assignment_lists_are_independent():
    first = WorkPoint(1, 2, 48, 2)
    second = WorkPoint(3, 4, 48, 0)
    first.critical_load_indices.append(1)

    assert first.assigned_load_indices() == (1,)
    assert second.assigned_load_indices() == (0,)


@pytest.mark.parametrize("schema_version", [None, 1, 2, 3, 4])
def test_loading_legacy_project_preserves_assignments_and_every_activity_value(
    tmp_path, legacy_payload, schema_version
):
    if schema_version is not None:
        legacy_payload["schema_version"] = schema_version
    path = tmp_path / "project.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(path)

    assert restored.work_points[0].assigned_load_indices() == (2,)
    assert restored.work_points[0].critical_load_indices == []
    assert restored.work_points[0].special_roof_load is True
    assert [load.active for load in restored.loads] == [True, False, True, False, True]
    assert restored.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
    assert restored.standard_area_case.enabled is False
    assert restored.workflow_stage is WorkflowStage.ARRANGEMENT
    saved_path = save_project(tmp_path / "resaved", restored)
    resaved = json.loads(saved_path.read_text(encoding="utf-8"))
    assert resaved["schema_version"] == 6
    assert [load["active"] for load in resaved["loads"]] == [True, False, True, False, True]


def test_legacy_project_with_active_loads_but_no_delivery_points_uses_standard_area(
    tmp_path, legacy_payload
):
    legacy_payload["schema_version"] = 4
    legacy_payload["work_points"] = []
    path = tmp_path / "project.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(path)

    assert any(load.active for load in restored.loads)
    assert restored.work_points == []
    assert restored.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    assert restored.standard_area_case.enabled is True


def test_migrated_restricted_zone_remains_geometrically_active_but_confirmation_is_not_a_stage1_blocker(
    tmp_path, legacy_payload
):
    legacy_payload["schema_version"] = 2
    legacy_payload["site"]["restricted_zones"] = [
        [[20, 20], [30, 20], [30, 30], [20, 30]]
    ]
    path = tmp_path / "project.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(path)
    migrated = restored.site.restricted_zones[0]

    assert migrated.verified is False
    assert validate_zone(migrated, require_verified=False) == []
    assert not tower_is_allowed(migrated, (25, 25), 0.0)
    assert any("подтверд" in issue.lower() for issue in validate_zone(migrated))


def test_legacy_saved_scenarios_are_loaded_only_as_transient_search_hints(tmp_path, legacy_payload):
    legacy_payload["schema_version"] = 2
    legacy_payload["scenarios"] = [{
        "placements": [
            {"x": -2.6, "y": 1.4},
            {"x": 1.4, "y": -12.6},
        ]
    }]
    path = tmp_path / "project.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(path)

    assert restored._legacy_candidate_points == ((-2.6, 1.4), (1.4, -12.6))
    assert "_legacy_candidate_points" not in restored.to_dict()


def test_schema5_round_trip_preserves_minimal_workflow_state(tmp_path, legacy_payload):
    legacy_payload.update(
        {
            "schema_version": 5,
            "workflow_stage": "PPRK",
            "calculation_input_mode": "STANDARD_AREA",
            "standard_area_case": {
                "enabled": True,
                "load_kg": 1600.0,
                "rigging_kg": 200.0,
                "clearance_m": 2.3,
                "element_height_m": 3.0,
                "rigging_height_m": 1.5,
                "version": "MONOLITHIC-1800-V1",
            },
            "accepted_stage1_sha256": "a" * 64,
        }
    )
    source = tmp_path / "project.json"
    source.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(source)
    saved_path = save_project(tmp_path / "resaved", restored)
    reloaded = load_project(saved_path)

    assert reloaded.workflow_stage is WorkflowStage.PPRK
    assert reloaded.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    assert reloaded.standard_area_case.total_kg == 1800.0
    assert reloaded.standard_area_case.hook_allowance_m == 6.8
    assert reloaded.accepted_stage1_sha256 == "a" * 64


def test_schema5_explicit_mode_is_not_inferred_away_when_points_are_empty(
    tmp_path, legacy_payload
):
    legacy_payload.update(
        {
            "schema_version": 5,
            "calculation_input_mode": "EXPLICIT_OPERATIONS",
            "standard_area_case": {"enabled": False},
            "work_points": [],
        }
    )
    path = tmp_path / "project.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(path)

    assert restored.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
    assert restored.standard_area_case.enabled is False


def test_schema5_round_trip_preserves_entrance_proposal_and_selection(tmp_path, legacy_payload):
    legacy_payload.update(
        {
            "schema_version": 5,
            "site": {
                **legacy_payload["site"],
                "entrances": [{
                    "id": "ENT-1", "point": [0, 0], "boundary_segment_index": 0,
                    "opening_width_m": 6.0, "enabled": True, "label": "Въезд 1",
                }],
                "unloading_mode": "AUTOMATIC",
                "unloading_proposals": [{
                    "id": "UNLOAD-ENT-1-A20-001", "entrance_id": "ENT-1", "profile_id": "A20",
                    "working_polygon": [[0, 0], [22, 0], [22, 7], [0, 7]],
                    "vehicle_polygon": [[1, 2], [21, 2], [21, 4.6], [1, 4.6]],
                    "access_corridor": [[0, 0], [1, 0], [1, 6], [0, 6]],
                    "orientation_deg": 0.0, "vehicle_length_m": 20.0, "vehicle_width_m": 2.6,
                    "working_length_m": 22.0, "working_width_m": 7.0,
                    "origin": "USER_ADJUSTED", "access_status": "PRELIMINARY", "diagnostics": [],
                }],
                "unloading_selection": {
                    "selected_proposal_ids": ["UNLOAD-ENT-1-A20-001"], "accepted": True,
                    "user_adjusted": True, "warning_comment": "Проверить проезд",
                },
            },
        }
    )
    source = tmp_path / "project.json"
    source.write_text(json.dumps(legacy_payload), encoding="utf-8")

    restored = load_project(source)
    reloaded = load_project(save_project(tmp_path / "saved", restored))

    assert reloaded.site.unloading_mode is UnloadingMode.AUTOMATIC
    assert reloaded.site.entrances[0].id == "ENT-1"
    assert reloaded.site.unloading_proposals[0].origin is ProposalOrigin.USER_ADJUSTED
    assert reloaded.site.unloading_selection.selected_proposal_ids == ["UNLOAD-ENT-1-A20-001"]


def test_critical_loads_round_trip_without_erasing_legacy_fields(tmp_path, legacy_payload):
    legacy_payload["work_points"][0]["critical_load_indices"] = [1, 3, 1, 4, -1, 99]
    source = tmp_path / "project.json"
    source.write_text(json.dumps(legacy_payload), encoding="utf-8")

    project = load_project(source)
    saved_path = save_project(tmp_path / "resaved", project)
    saved_point = json.loads(saved_path.read_text(encoding="utf-8"))["work_points"][0]
    restored_point = load_project(saved_path).work_points[0]

    assert saved_point == {
        "x": 1, "y": 2, "level_m": 48, "load_index": 2,
        "name": "Legacy point", "special_roof_load": True,
        "critical_load_indices": [1, 3, 1, 4, -1, 99],
    }
    assert restored_point.assigned_load_indices() == (1, 3, 4, -1, 99)


def test_new_project_catalogue_loads_are_inactive():
    context = SimpleNamespace(
        loads_path=ROOT / "02_processed_data/loads/standard_monolithic_loads.json"
    )

    loads = CranePlanApp._default_loads(context)

    assert loads
    assert all(load.active is False for load in loads)
    assert loads[0].load_kg == 5000
    assert loads[0].rigging_kg == 200
    assert loads[0].lifts == 10


def test_custom_loads_keep_the_legacy_active_default():
    assert Load("Custom load", 1000, 100, 2, 1, 1).active is True
