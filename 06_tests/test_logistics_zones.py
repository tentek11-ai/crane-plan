from __future__ import annotations

import json

from crane_plan.logistics_zones import (
    canonicalize_legacy_logistics,
    sync_legacy_logistics,
    zone_assignment_label,
)
from crane_plan.models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    ScenarioResult,
    SiteInput,
)
from crane_plan.project_io import load_project, save_project, scenario_result_from_dict


def _legacy_payload() -> dict:
    return {
        "schema_version": 5,
        "name": "Legacy zones", "city": "Moscow", "year": 2026,
        "author": "", "email": "", "pit_bottom_m": 0, "parapet_m": 30,
        "site": {
            "boundary": [[0, 0], [50, 0], [50, 50], [0, 50]],
            "building": [[10, 10], [20, 10], [20, 20], [10, 20]],
            "unloading_zone": [[2, 2], [8, 2], [8, 7], [2, 7]],
            "storage_zones": [
                [[25, 2], [31, 2], [31, 8], [25, 8]],
                [[35, 2], [43, 2], [43, 8], [35, 8]],
            ],
        },
        "loads": [], "work_points": [],
        "workflow_stage": "ARRANGEMENT",
        "calculation_input_mode": "STANDARD_AREA",
        "standard_area_case": {"enabled": True},
    }


def test_schema5_migrates_three_legacy_zones_with_stable_ids(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(_legacy_payload()), encoding="utf-8")

    first = load_project(source)
    first_zones = first.site.logistics_zones

    assert [zone.kind for zone in first_zones] == [
        LogisticsZoneKind.UNLOADING,
        LogisticsZoneKind.STORAGE,
        LogisticsZoneKind.STORAGE,
    ]
    assert all(zone.origin is LogisticsZoneOrigin.LEGACY for zone in first_zones)
    assert all(zone.state is LogisticsZoneState.VALID for zone in first_zones)
    assert len({zone.id for zone in first_zones}) == 3
    assert [zone.polygon for zone in first_zones] == [
        [(2, 2), (8, 2), (8, 7), (2, 7)],
        [(25, 2), (31, 2), (31, 8), (25, 8)],
        [(35, 2), (43, 2), (43, 8), (35, 8)],
    ]

    saved = save_project(tmp_path / "saved", first)
    payload = json.loads(saved.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 6
    assert payload["site"]["unloading_zone"] == _legacy_payload()["site"]["unloading_zone"]
    assert payload["site"]["storage_zones"] == _legacy_payload()["site"]["storage_zones"]

    second = load_project(saved)
    assert [zone.id for zone in second.site.logistics_zones] == [zone.id for zone in first_zones]
    assert [zone.polygon for zone in second.site.logistics_zones] == [zone.polygon for zone in first_zones]


def test_explicit_empty_schema6_zones_do_not_remigrate_legacy_projection(tmp_path):
    payload = _legacy_payload()
    payload["schema_version"] = 6
    payload["site"]["logistics_zones"] = []
    source = tmp_path / "project.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    restored = load_project(source)

    assert restored.site.logistics_zones == []
    assert restored.site.unloading_zone == []
    assert restored.site.storage_zones == []


def test_saving_runtime_legacy_site_first_canonicalizes_instead_of_losing_geometry(tmp_path):
    payload = _legacy_payload()
    payload.pop("schema_version")
    source = tmp_path / "legacy.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    restored = load_project(source)
    restored.site.logistics_zones = []

    saved = save_project(tmp_path / "saved-runtime", restored)
    reloaded = load_project(saved)

    assert len(reloaded.site.logistics_zones) == 3
    assert reloaded.site.unloading_zone == [(2, 2), (8, 2), (8, 7), (2, 7)]


def test_sync_projects_canonical_zones_to_legacy_fields_and_labels_assignments():
    site = SiteInput([], [])
    site.logistics_zones = [
        LogisticsZone(
            "UNLOAD-1", LogisticsZoneKind.UNLOADING,
            [(0, 0), (2, 0), (2, 1), (0, 1)], (1, 2), "VAR-1",
            LogisticsZoneOrigin.GENERATED, state=LogisticsZoneState.PREVIEW,
        ),
        LogisticsZone(
            "STORE-1", LogisticsZoneKind.STORAGE,
            [(3, 0), (5, 0), (5, 1), (3, 1)], (2,), "VAR-1",
            LogisticsZoneOrigin.USER_ADJUSTED,
        ),
    ]

    sync_legacy_logistics(site)

    assert site.unloading_zone == site.logistics_zones[0].polygon
    assert site.storage_zones == [site.logistics_zones[1].polygon]
    assert zone_assignment_label(site.logistics_zones[0]) == "К1/К2"
    assert zone_assignment_label(site.logistics_zones[1]) == "К2"


def test_runtime_legacy_canonicalization_is_idempotent():
    site = SiteInput(
        [], [], unloading_zone=[(0, 0), (1, 0), (1, 1)],
        storage_zones=[[(2, 0), (3, 0), (3, 1)]],
    )

    first = canonicalize_legacy_logistics(site)
    site.logistics_zones = first
    second = canonicalize_legacy_logistics(site)

    assert second == first
    assert len({zone.id for zone in second}) == 2


def test_suggested_zones_round_trip_with_scenario_snapshot():
    zone = LogisticsZone(
        "PREVIEW-1", LogisticsZoneKind.UNLOADING,
        [(0, 0), (2, 0), (2, 1), (0, 1)], (1,), "VAR-1",
        LogisticsZoneOrigin.GENERATED, profile_id="A20",
        vehicle_polygon=[(0.2, 0.2), (1.8, 0.2), (1.8, 0.8), (0.2, 0.8)],
        orientation_deg=15, state=LogisticsZoneState.PREVIEW,
    )
    source = ScenarioResult("PASS", [], [], [], suggested_logistics_zones=[zone])

    restored = scenario_result_from_dict(source.to_dict())

    assert restored.suggested_logistics_zones == [zone]
    assert restored.suggested_logistics_zones[0].kind is LogisticsZoneKind.UNLOADING
