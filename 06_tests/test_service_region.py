from crane_plan.area_coverage import verify_capacity_coverage
from crane_plan.models import (
    AreaCoverageRequirement,
    CraneConfiguration,
    Placement,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    ScenarioResult,
    SiteInput,
)
from crane_plan.service_region import verify_service_region_coverage
from crane_plan.engine.verification import continuous_service_region_check


CONFIG = CraneConfiguration(
    "K", "Test EC-B", 1, 10.0, 1800.0, 50.0, ((0.0, 1800.0), (10.0, 1800.0)), "verified"
)
SCENARIO = ScenarioResult(
    "PASS", [Placement("K", "Test EC-B", 0.0, 0.0, [], 0.0, 40.0, jib_length_m=10.0)], [], []
)
REQUIREMENT = AreaCoverageRequirement(
    "building", ((3.0, -1.0), (5.0, -1.0), (5.0, 1.0), (3.0, 1.0)), 16.8, 1800.0, "MONOLITHIC-1800-V1"
)


def project(zones=(), confirmed=True):
    return ProjectInput(
        "", "", 2026, "", "", 0, 10,
        SiteInput(
            [(-10, -10), (10, -10), (10, 10), (-10, 10)],
            list(REQUIREMENT.polygon),
            restricted_zones=list(zones),
        ),
        [], [],
        restricted_zones_confirmed=confirmed,
    )


def proof():
    return verify_capacity_coverage(REQUIREMENT, SCENARIO, [CONFIG])


def test_radius_coverage_fails_when_obstacle_disconnects_building_from_unloading():
    barrier = RestrictedZone(
        "barrier", "Барьер", RestrictedZoneKind.LOAD_PROHIBITED,
        [(-0.5, -10), (0.5, -10), (0.5, 10), (-0.5, 10)], 20.0,
    )

    result = verify_service_region_coverage(
        project([barrier]), REQUIREMENT, SCENARIO, proof(), ((-4.0, 0.0),)
    )

    assert not result.covered
    assert result.uncovered_witnesses[0].reason == "DISCONNECTED_FROM_UNLOADING"


def test_route_around_polygon_obstacle_can_connect_full_building_region():
    obstacle = RestrictedZone(
        "obstacle", "Препятствие", RestrictedZoneKind.LOAD_PROHIBITED,
        [(-0.5, -1), (0.5, -1), (0.5, 1), (-0.5, 1)], 20.0,
    )

    result = verify_service_region_coverage(
        project([obstacle]), REQUIREMENT, SCENARIO, proof(), ((-4.0, 0.0),)
    )

    assert result.covered
    assert not result.preliminary


def test_unconfirmed_restricted_zones_make_proof_conditional_not_false():
    result = verify_service_region_coverage(
        project(confirmed=False), REQUIREMENT, SCENARIO, proof(), ((-4.0, 0.0),)
    )

    assert result.covered
    assert result.preliminary
    assert "RESTRICTED_ZONES_UNCONFIRMED" in result.warning_codes
    check = continuous_service_region_check(result)
    assert check.code == "CONTINUOUS_SERVICE_REGION"
    assert check.passed
    assert check.review_required
