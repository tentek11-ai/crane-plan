import pytest

from crane_plan.area_coverage import maximum_verified_radius, verify_capacity_coverage
from crane_plan.models import (
    AreaCoverageRequirement,
    CraneConfiguration,
    Placement,
    ScenarioResult,
)


def crane(crane_id="K", curve=((0.0, 3000.0), (20.0, 1000.0))):
    return CraneConfiguration(crane_id, "Test", 1, 20.0, 3000.0, 50.0, curve, "verified")


def placement(crane_id, x, y):
    return Placement(crane_id, "Test", x, y, [], 0.0, 40.0)


def requirement(polygon, mass=1800.0):
    return AreaCoverageRequirement("building", tuple(polygon), 40.0, mass, "MONOLITHIC-1800-V1")


def test_maximum_radius_interpolates_exact_verified_chart_for_1800kg():
    assert maximum_verified_radius(crane(), 1800.0) == pytest.approx(12.0)


def test_no_radius_when_load_exceeds_chart_at_minimum_radius():
    assert maximum_verified_radius(crane(), 4000.0) is None


def test_one_crane_covers_entire_polygon_not_only_vertices():
    config = crane(curve=((0.0, 1800.0), (2.0, 1800.0)))
    scenario = ScenarioResult("PASS", [placement("K", 0.0, 0.0)], [], [])

    proof = verify_capacity_coverage(
        requirement([(-1, -1), (1, -1), (1, 1), (-1, 1)]), scenario, [config]
    )

    assert proof.covered
    assert proof.uncovered_witnesses == ()


def test_narrow_projection_between_search_samples_is_detected():
    configs = [
        crane("L", ((0.0, 1800.0), (1.5, 1800.0))),
        crane("R", ((0.0, 1800.0), (1.5, 1800.0))),
    ]
    scenario = ScenarioResult(
        "PASS", [placement("L", -2.0, 0.0), placement("R", 2.0, 0.0)], [], []
    )

    proof = verify_capacity_coverage(
        requirement([(-2, -1), (2, -1), (2, 1), (-2, 1)]), scenario, configs
    )

    assert not proof.covered
    assert proof.uncovered_witnesses[0].reason == "OUTSIDE_CAPACITY_REGION"
    assert proof.uncovered_witnesses[0].point[0] == pytest.approx(0.0)


def test_two_crane_union_covers_polygon_when_neither_crane_does_alone():
    configs = [
        crane("L", ((0.0, 1800.0), (2.3, 1800.0))),
        crane("R", ((0.0, 1800.0), (2.3, 1800.0))),
    ]
    polygon = [(-2, -1), (2, -1), (2, 1), (-2, 1)]
    pair = ScenarioResult(
        "PASS", [placement("L", -1.0, 0.0), placement("R", 1.0, 0.0)], [], []
    )

    assert verify_capacity_coverage(requirement(polygon), pair, configs).covered
    assert not verify_capacity_coverage(
        requirement(polygon), ScenarioResult("PASS", [pair.placements[0]], [], []), configs
    ).covered
