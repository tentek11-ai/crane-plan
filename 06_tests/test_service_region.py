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
    assert result.algorithm_version == "CONNECTED-VISIBILITY-REGION-V2"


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
from dataclasses import replace



def test_sector_sliver_through_building_is_not_continuous_service():
    placement = replace(
        SCENARIO.placements[0],
        allowed_sector_start_deg=10.0,
        allowed_sector_end_deg=365.0,
    )
    scenario = replace(SCENARIO, placements=[placement])
    capacity = verify_capacity_coverage(REQUIREMENT, scenario, [CONFIG])

    result = verify_service_region_coverage(
        project(), REQUIREMENT, scenario, capacity, ((-4.0, 0.0),)
    )

    assert not result.covered
    assert result.uncovered_witnesses[0].reason == "DISCONNECTED_FROM_UNLOADING"


def test_overlapping_two_crane_regions_allow_conditional_transfer_from_unloading():
    first = CraneConfiguration(
        "K1", "First EC-B", 1, 6.0, 1800.0, 50.0,
        ((0.0, 1800.0), (6.0, 1800.0)), "verified",
    )
    second = CraneConfiguration(
        "K2", "Second EC-B", 2, 6.0, 1800.0, 53.0,
        ((0.0, 1800.0), (6.0, 1800.0)), "verified",
    )
    requirement = AreaCoverageRequirement(
        "building", ((4.0, -1.0), (5.0, -1.0), (5.0, 1.0), (4.0, 1.0)),
        16.8, 1800.0, "MONOLITHIC-1800-V1",
    )
    scenario = ScenarioResult(
        "PASS_WITH_CONDITIONS",
        [
            Placement("K1", "First EC-B", -3.0, 0.0, [], 0.0, 40.0, jib_length_m=6.0),
            Placement("K2", "Second EC-B", 3.0, 0.0, [], 0.0, 43.0, jib_length_m=6.0),
        ],
        [], [],
    )
    source_project = ProjectInput(
        "", "", 2026, "", "", 0, 10,
        SiteInput(
            [(-10, -10), (10, -10), (10, 10), (-10, 10)],
            list(requirement.polygon),
        ),
        [], [],
        restricted_zones_confirmed=True,
    )
    capacity = verify_capacity_coverage(requirement, scenario, [first, second])

    result = verify_service_region_coverage(
        source_project, requirement, scenario, capacity, ((-5.0, 0.0),)
    )
    check = continuous_service_region_check(result)

    assert result.covered
    assert "MULTI_CRANE_TRANSFER_REQUIRED" in result.warning_codes
    assert check.passed
    assert check.review_required
