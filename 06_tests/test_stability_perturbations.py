from __future__ import annotations

from copy import deepcopy

from crane_plan.models import (
    JointCranePlan,
    Load,
    Placement,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)
from crane_plan.stability.domain import (
    GuaranteeLevel,
    StabilityParameter,
    StabilitySourceKind,
    StabilityTolerance,
)
from crane_plan.stability.perturbations import build_perturbed_cases


def project() -> ProjectInput:
    return ProjectInput(
        "Объект", "Москва", 2026, "", "", -3.0, 30.0,
        SiteInput(
            boundary=[(-20, -20), (60, -20), (60, 50), (-20, 50)],
            building=[(10, 5), (35, 5), (35, 25), (10, 25)],
            restricted_zones=[RestrictedZone(
                "R1", "ЛЭП", RestrictedZoneKind.FULL_EXCLUSION,
                [(42, 4), (48, 4), (48, 14), (42, 14)], 12.0,
            )],
        ),
        [Load("Щит", 1600.0, 200.0, 3.0, 1.0, 3.0)],
        [WorkPoint(30.0, 15.0, 30.0, 0, "Подача")],
        plan_origin_x_px=175.0,
        plan_origin_y_px=420.0,
        plan_m_per_pixel=0.15,
        restricted_zones_confirmed=True,
        loads_verified=True,
    )


def scenario(two=False) -> ScenarioResult:
    placements = [Placement(
        "CRANE-A", "LIEBHERR-130", 0.0, 10.0, [0], 32.0, 38.0,
        jib_length_m=45.0, jib_level_m=42.0,
    )]
    joint = None
    if two:
        placements.append(Placement(
            "CRANE-B", "LIEBHERR-132", 45.0, 15.0, [], 28.0, 41.0,
            jib_length_m=40.0, jib_level_m=48.0,
        ))
        joint = JointCranePlan(45.277, 4.0, 4.0, 6.0, 1, 1, True, 20.0)
    return ScenarioResult(
        "PASS", placements, [], [], joint_plan=joint,
        stage1_release_verified=True,
        operation_assignment_slots={"WP-1": 1},
        capacity_reserve_ratio=1.25,
    )


def tol(parameter, value, unit="m"):
    return StabilityTolerance(
        parameter, value, unit, StabilitySourceKind.MEASUREMENT, "Контрольная съёмка",
    )


def test_axis_shift_has_exactly_eight_directions_and_preserves_passport_evidence():
    base_project, base_scenario = project(), scenario()
    project_before, scenario_before = deepcopy(base_project), deepcopy(base_scenario)
    cases = build_perturbed_cases(
        base_project, base_scenario, (tol(StabilityParameter.AXIS_POSITION, 0.5),), 2.0,
    )
    assert [item.direction_id for item in cases] == [
        "D000", "D045", "D090", "D135", "D180", "D225", "D270", "D315",
    ]
    assert all(item.guarantee_level is GuaranteeLevel.SCENARIO_EVALUATED for item in cases)
    assert base_project == project_before and base_scenario == scenario_before
    assert {(p.crane_id, p.model, p.jib_length_m) for item in cases for p in item.scenario.placements} == {
        ("CRANE-A", "LIEBHERR-130", 45.0),
    }
    assert cases[0].scenario.placements[0].x == 1.0
    assert cases[2].scenario.placements[0].y == 11.0


def test_mass_and_rigging_only_increase_and_do_not_modify_the_scenario():
    base_project, base_scenario = project(), scenario()
    cases = build_perturbed_cases(base_project, base_scenario, (
        tol(StabilityParameter.LOAD_MASS, 100.0, "kg"),
        tol(StabilityParameter.RIGGING_MASS, 25.0, "kg"),
    ), 1.5)
    by_parameter = {item.parameter: item for item in cases}
    assert by_parameter[StabilityParameter.LOAD_MASS].project.loads[0].load_kg == 1750.0
    assert by_parameter[StabilityParameter.RIGGING_MASS].project.loads[0].rigging_kg == 237.5
    assert by_parameter[StabilityParameter.LOAD_MASS].scenario == base_scenario
    assert base_project.loads[0].load_kg == 1600.0
    assert base_project.loads[0].rigging_kg == 200.0


def test_plan_scale_uses_world_calibration_origin_and_keeps_configuration():
    cases = build_perturbed_cases(
        project(), scenario(), (tol(StabilityParameter.PLAN_SCALE, 10.0, "%"),), 1.0,
    )
    assert [item.direction_id for item in cases] == ["SCALE-UP", "SCALE-DOWN"]
    case = cases[0]
    assert case.direction_id == "SCALE-UP"
    assert case.project.site.building[0] == (11.0, 5.5)
    assert case.project.work_points[0].point == (33.0, 16.5)
    assert (case.scenario.placements[0].x, case.scenario.placements[0].y) == (0.0, 11.0)
    assert case.scenario.placements[0].jib_length_m == 45.0


def test_boundary_erodes_while_building_and_restrictions_expand():
    cases = build_perturbed_cases(project(), scenario(), (
        tol(StabilityParameter.SITE_BOUNDARY, 1.0),
        tol(StabilityParameter.BUILDING_CONTOUR, 1.0),
        tol(StabilityParameter.RESTRICTED_ZONES, 1.0),
    ), 1.0)
    by_parameter = {item.parameter: item for item in cases}
    assert by_parameter[StabilityParameter.SITE_BOUNDARY].project.site.boundary == [
        (-19.0, -19.0), (59.0, -19.0), (59.0, 49.0), (-19.0, 49.0),
    ]
    assert by_parameter[StabilityParameter.BUILDING_CONTOUR].project.site.building == [
        (9.0, 4.0), (36.0, 4.0), (36.0, 26.0), (9.0, 26.0),
    ]
    assert by_parameter[StabilityParameter.RESTRICTED_ZONES].project.site.restricted_zones[0].polygon == [
        (41.0, 3.0), (49.0, 3.0), (49.0, 15.0), (41.0, 15.0),
    ]


def test_vertical_and_pair_cases_reduce_height_margin_without_changing_assignments():
    base = scenario(two=True)
    cases = build_perturbed_cases(project(), base, (
        tol(StabilityParameter.VERTICAL_INPUTS, 0.5),
        tol(StabilityParameter.PAIR_RELATIVE_POSITION, 0.4),
        tol(StabilityParameter.PAIR_VERTICAL_SEPARATION, 0.5),
    ), 2.0)
    vertical = next(item for item in cases if item.parameter is StabilityParameter.VERTICAL_INPUTS)
    pair_vertical = next(item for item in cases if item.parameter is StabilityParameter.PAIR_VERTICAL_SEPARATION)
    relative = [item for item in cases if item.parameter is StabilityParameter.PAIR_RELATIVE_POSITION]
    assert vertical.scenario.placements[0].required_hook_height_m == 39.0
    assert vertical.project.parapet_m == 31.0
    assert len(relative) == 8
    assert pair_vertical.scenario.joint_plan.vertical_separation_m == 5.0
    assert pair_vertical.guarantee_level is GuaranteeLevel.SCENARIO_EVALUATED
    assert all(item.scenario.operation_assignment_slots == {"WP-1": 1} for item in cases)
    assert base.joint_plan.vertical_separation_m == 6.0

