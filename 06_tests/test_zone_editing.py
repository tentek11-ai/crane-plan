from __future__ import annotations

from math import isclose

from crane_plan.models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    Placement,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    ScenarioResult,
    SiteInput,
)
from crane_plan.zone_editing import (
    editing_frame,
    resize_zone_from_corner,
    translate_polygon,
    validate_zone_edit,
)


def zone(kind=LogisticsZoneKind.UNLOADING, polygon=None, **changes):
    values = dict(
        id="ZONE-1", kind=kind,
        polygon=polygon or [(10, 30), (24, 30), (24, 36), (10, 36)],
        assigned_crane_slots=(1,), stage1_variant_id="V1",
        origin=LogisticsZoneOrigin.GENERATED, profile_id="RIGID",
        vehicle_polygon=[(11, 31.7), (23, 31.7), (23, 34.3), (11, 34.3)],
        orientation_deg=0.0,
    )
    values.update(changes)
    return LogisticsZone(**values)


def project(zones=None):
    return ProjectInput(
        "Object", "City", 2026, "", "", -3, 30,
        SiteInput(
            boundary=[(0, 0), (60, 0), (60, 50), (0, 50)],
            building=[(20, 10), (40, 10), (40, 25), (20, 25)],
            restricted_zones=[RestrictedZone(
                "R1", "ЛЭП", RestrictedZoneKind.FULL_EXCLUSION,
                [(45, 30), (55, 30), (55, 40), (45, 40)], 10,
            )],
            logistics_zones=list(zones or []),
        ), [], [],
    )


def scenario(routes=True):
    return ScenarioResult(
        "PASS", [Placement("C1", "Crane", 5, 25, [], 20, 35, jib_length_m=40)],
        [], [], routes=[object()] if routes else [], stage1_release_verified=True,
    )


def edge_vectors(polygon):
    return [
        (polygon[(index + 1) % len(polygon)][0] - point[0],
         polygon[(index + 1) % len(polygon)][1] - point[1])
        for index, point in enumerate(polygon)
    ]


def test_translation_preserves_every_edge_vector():
    polygon = [(1, 2), (5, 2), (6, 4), (3, 7), (0, 4)]
    moved = translate_polygon(polygon, (3.5, -2.0))
    assert edge_vectors(moved) == edge_vectors(polygon)
    assert moved[0] == (4.5, 0.0)


def test_rectangle_resize_keeps_opposite_corner_and_orientation():
    item = zone()
    frame = editing_frame(item)
    resized = resize_zone_from_corner(item, 2, (30, 40))
    assert resized[0] == frame.corners[0]
    assert resized[2] == (30, 40)
    assert resized == [(10, 30), (30, 30), (30, 40), (10, 40)]
    assert editing_frame(zone(polygon=resized)).orientation_deg == 0.0


def test_legacy_arbitrary_polygon_keeps_vertex_count_and_scales_in_oriented_frame():
    polygon = [(10, 30), (20, 30), (22, 34), (16, 38), (10, 35)]
    item = zone(
        LogisticsZoneKind.STORAGE, polygon,
        origin=LogisticsZoneOrigin.LEGACY, profile_id="", vehicle_polygon=[],
    )
    frame = editing_frame(item)
    resized = resize_zone_from_corner(item, 2, (frame.corners[2][0] + 5, frame.corners[2][1] + 3))
    assert len(resized) == len(polygon)
    assert resized[0] == polygon[0]
    assert all(isclose(a, b, abs_tol=1e-9) for a, b in zip(resized[0], polygon[0]))


def test_hard_validation_codes_are_stable_and_disjoint_from_warnings():
    item = zone()
    checks = {
        "ZONE_OUTSIDE_SITE": [(-5, 30), (9, 30), (9, 36), (-5, 36)],
        "ZONE_INTERSECTS_BUILDING": [(25, 15), (35, 15), (35, 20), (25, 20)],
        "ZONE_INTERSECTS_RESTRICTION": [(46, 31), (52, 31), (52, 37), (46, 37)],
        "ZONE_INTERSECTS_TOWER": [(2, 22), (10, 22), (10, 28), (2, 28)],
        "ZONE_GEOMETRY_INVALID": [(10, 30), (20, 36), (10, 36), (20, 30)],
        "UNLOADING_VEHICLE_DOES_NOT_FIT": [(10, 30), (18, 30), (18, 32), (10, 32)],
    }
    for code, polygon in checks.items():
        result = validate_zone_edit(project(), item, polygon, scenario())
        assert code in result.hard_errors
        assert code not in result.warnings
        assert not result.valid


def test_radius_overlap_and_missing_route_are_warnings_that_can_be_saved():
    item = zone()
    other = zone(
        LogisticsZoneKind.STORAGE,
        [(18, 30), (28, 30), (28, 38), (18, 38)],
        id="ZONE-2", vehicle_polygon=[], profile_id="STORE-12X6",
    )
    far_polygon = [(40, 2), (58, 2), (58, 8), (40, 8)]
    result = validate_zone_edit(project([other]), item, far_polygon, scenario(routes=False))
    assert not result.hard_errors
    assert set(result.warnings) == {
        "ZONE_OUTSIDE_ASSIGNED_RADIUS",
        "LOGISTICS_ROUTE_UNCONFIRMED",
    }

    overlap = validate_zone_edit(project([other]), item, item.polygon, scenario())
    assert "LOGISTICS_ZONE_OVERLAP" in overlap.warnings
    assert overlap.valid

