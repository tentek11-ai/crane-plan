from dataclasses import replace
import pytest
from test_engine_verification import make_case
from test_engine_integration import CATALOG, make_project, make_scenario
from crane_plan.engine.catalog import validate_capacity_curve
from crane_plan.engine.verification import verify_solution
from crane_plan.engine.integration import verify_scenario_v21
from crane_plan.engine.domain import SourceKind, SourceLocator

NORM = SourceLocator(SourceKind.NORMATIVE, "rule", "clause", sha256="a" * 64)


def test_passport_dimensions_are_loaded_and_missing_dimensions_block():
    config = CATALOG[0]
    assert config.tower_width_m == 1.8
    assert config.jib_structural_height_m == 2.1
    assert validate_capacity_curve(replace(config, tower_width_m=0))
    assert validate_capacity_curve(replace(config, jib_structural_height_m=0))


def test_valid_tie_schedule_is_verified_and_used_as_height_limit():
    project = make_project(level_m=50)
    scenario = make_scenario()
    p = scenario.placements[0]
    p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4]
    p.tie_in_stage_sections = [2]
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='tie', created_at='2026-01-01')
    assert result.release_allowed, result.messages
    checks = {c.code: c for c in result.engine_result.verification.checks}
    assert checks['HEIGHT'].limit == 54.4
    assert checks['TIE_FIRST_LEVEL'].measured_value == 38.4
    assert checks['TIE_FIRST_LEVEL'].limit == 38.4
    assert checks['TIE_FIRST_LEVEL'].sources
    assert result.protocol.solution.to_dict()['stages'][0]['placements'][0]['tie_levels_m'] == (38.4,)


def test_bad_tie_schedule_rejects_with_measured_values():
    project = make_project(level_m=50)
    scenario = make_scenario()
    p = scenario.placements[0]
    p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [39.4]
    p.tie_in_stage_sections = [6]
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='tie', created_at='2026-01-01')
    assert not result.release_allowed
    checks = {c.code: c for c in result.engine_result.verification.checks}
    assert not checks['TIE_FIRST_LEVEL'].passed
    assert not checks['TIE_STAGE_SECTIONS'].passed
    assert not checks['TIE_ACCEPTED_HEIGHT'].passed


def test_pair_conflict_uses_fixed_tower_width():
    from crane_plan.engine.domain import CranePlacementV3, OperationRouteV3, RouteWaypointV3
    project, configs, solution = make_case()
    config = replace(configs['CFG'], tower_width_m=1.8, jib_structural_height_m=2.1)
    first = replace(solution.stages[0].placements[0], jib_bottom_m=20)
    second = CranePlacementV3('C2', 'S1', 'OTHER', 10, 1.1, jib_bottom_m=30)
    stage = replace(solution.stages[0], placements=(first, second))
    route = OperationRouteV3('OP1', 'C1', 30, (RouteWaypointV3(5, 0, 30, 'radial'), RouteWaypointV3(30, 0, 30, 'radial')), 'a', 'b')
    solution = replace(solution, stages=(stage,), operation_routes=(route,))
    def passes(second_config):
        return next(c for c in verify_solution(project, {'CFG': config, 'OTHER': second_config}, solution).checks if c.code == 'SECOND_CRANE_CONFLICT')
    other = replace(config, id='OTHER')
    assert passes(other).review_required
    assert not passes(replace(other, tower_width_m=2.4)).review_required


def test_pair_conflict_uses_each_jib_structural_height():
    from crane_plan.engine.domain import CranePlacementV3, OperationRouteV3, RouteWaypointV3
    project, configs, solution = make_case()
    config = replace(configs['CFG'], tower_width_m=1.8, jib_structural_height_m=2.1)
    first = replace(solution.stages[0].placements[0], jib_bottom_m=20)
    second = CranePlacementV3('C2', 'S1', 'CFG', 15, -10, jib_bottom_m=23.2)
    stage = replace(solution.stages[0], placements=(first, second))
    routes = (OperationRouteV3('OP1', 'C1', 30, (RouteWaypointV3(5, 0, 30, 'radial'), RouteWaypointV3(30, 0, 30, 'radial')), 'a', 'b'),
              OperationRouteV3('OP1', 'C2', 30, (RouteWaypointV3(15, -5, 30, 'radial'), RouteWaypointV3(15, 5, 30, 'radial')), 'a', 'b'))
    solution = replace(solution, stages=(stage,), operation_routes=routes)
    def passes(config):
        return next(c for c in verify_solution(project, {'CFG': config}, solution).checks if c.code == 'SECOND_CRANE_CONFLICT')
    assert passes(config).review_required
    assert not passes(replace(config, jib_structural_height_m=2.3)).review_required


def test_later_tie_cannot_exceed_height_reached_by_previous_stage():
    project = make_project(level_m=50)
    scenario = make_scenario()
    p = scenario.placements[0]
    p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4, 63.4]
    p.tie_in_stage_sections = [1, 1]
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='tie', created_at='2026-01-01')
    checks = {c.code: c for c in result.engine_result.verification.checks}
    assert not result.release_allowed
    assert not checks['TIE_STAGE_REACH'].passed


def test_tie_stage_rise_and_reach_have_measured_limits():
    project = make_project()
    scenario = make_scenario()
    p = scenario.placements[0]
    p.accepted_crane_height_m = 74.4
    p.tie_in_levels_m = [38.4, 63.4]
    p.tie_in_stage_sections = [5, 1]
    def run():
        return verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='tie', created_at='2026-01-01')
    result = run()
    assert result.release_allowed, result.messages
    checks = {c.code: c for c in result.engine_result.verification.checks}
    assert checks['TIE_STAGE_LEVEL'].measured_value == checks['TIE_STAGE_LEVEL'].limit == 63.4
    assert checks['TIE_STAGE_REACH'].measured_value == pytest.approx(checks['TIE_STAGE_REACH'].limit) == pytest.approx(63.4)
    assert checks['TIE_STAGE_LEVEL'].sources[0].document_id
    p.tie_in_levels_m = [38.4, 64.4]
    result = run()
    assert not result.release_allowed
    check = next(c for c in result.engine_result.verification.checks if c.code == 'TIE_STAGE_LEVEL')
    assert not check.passed and check.measured_value == 64.4 and check.limit == 63.4


def test_two_cranes_without_routes_cannot_claim_collision_clearance():
    from copy import deepcopy
    project = make_project()
    scenario = make_scenario()
    second = deepcopy(scenario.placements[0])
    second.y = 15
    second.assigned_work_points = []
    scenario.placements.append(second)
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='pair', created_at='2026-01-01')
    assert not result.release_allowed
    check = next(c for c in result.engine_result.verification.checks if c.code == 'PAIR_ROUTE_EVIDENCE_REQUIRED')
    assert not check.passed and check.review_required


def test_pair_clearance_requires_each_route_to_pass_exact_check():
    from copy import deepcopy
    from crane_plan.models import LiftRoute, RouteWaypoint
    project = make_project()
    scenario = make_scenario()
    second = deepcopy(scenario.placements[0])
    second.y = 15
    second.assigned_work_points = []
    scenario.placements.append(second)
    scenario.routes = [LiftRoute('OP-W1-L1', (RouteWaypoint(-8, 0, 25, 'radial'), RouteWaypoint(25, 0, 25, 'radial')), 25, (), '')]
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='pair', created_at='2026-01-01')
    checks = {c.code: c for c in result.engine_result.verification.checks}
    assert not checks['ROUTE_EXACT_CLEAR'].passed
    assert not checks['SECOND_CRANE_CONFLICT'].passed


def test_expanded_operation_uses_matching_legacy_point_load_route():
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
    from crane_plan.models import LiftRoute, RouteWaypoint
    project = make_project()
    scenario = make_scenario()
    scenario.routes = [LiftRoute('OP-W1-L1', (RouteWaypoint(-15, 0, 50, 'radial'), RouteWaypoint(25, 0, 50, 'radial')), 50, (), '')]
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    assert len(result.protocol.solution.operation_routes) == 1
    assert not next(c for c in result.engine_result.verification.checks if c.code == 'ROUTE_EXACT_CLEAR').passed


def test_invalid_tie_geometry_cannot_be_released():
    project = make_project(level_m=50)
    scenario = make_scenario()
    p = scenario.placements[0]
    p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4]
    p.tie_in_stage_sections = [2]
    p.tie_geometry_ok = False
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='tie', created_at='2026-01-01')
    assert not result.release_allowed
    assert any('TIE_GEOMETRY' in message for message in result.messages)


def test_stage1_recomputes_tie_geometry_and_blocks_mismatch():
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
    from crane_plan.models import CraneConfiguration
    project = make_project(level_m=50)
    project.parapet_m = 100
    project.floors = 30
    project.tie_length_m = 30
    project.loads[0].rigging_verified = True
    project.loads[0].rigging_evidence = 'passport'
    scenario = make_scenario()
    p = scenario.placements[0]
    p.required_hook_height_m = 54.4
    p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4]
    p.tie_in_stage_sections = [2]
    optimizer = CraneConfiguration(p.crane_id, p.model, 1, 60, 6000, 44.4, ((60, 1350),), 'passport')
    catalog = CatalogBundle((optimizer,), CATALOG, 'digest', (NORM,))
    from crane_plan.models import LiftRoute, RouteWaypoint
    scenario.routes = [LiftRoute('OP-W1-L1', (RouteWaypoint(-15, 0, 54.4, 'radial'), RouteWaypoint(25, 0, 54.4, 'radial')), 54.4, (), '')]
    result = verify_candidate(project, scenario, expand_stage1_operations(project), catalog)
    assert result.release_allowed, result.messages
    project.tie_length_m = 1
    result = verify_candidate(project, scenario, expand_stage1_operations(project), catalog)
    assert not result.release_allowed
    assert any('TIE_PLAN' in message for message in result.messages)


def test_two_crane_unassigned_crane_blocks_even_if_other_has_route():
    from copy import deepcopy
    from crane_plan.models import LiftRoute, RouteWaypoint
    project = make_project()
    scenario = make_scenario()
    second = deepcopy(scenario.placements[0]); second.y = 15; second.assigned_work_points = []
    scenario.placements.append(second)
    scenario.routes = [LiftRoute('OP-W1-L1', (RouteWaypoint(-5, 0, 25, 'radial'), RouteWaypoint(25, 0, 25, 'radial')), 25, (), '')]
    result = verify_scenario_v21(project, scenario, CATALOG, scenario_index=0, run_id='pair', created_at='2026-01-01')
    assert not result.release_allowed
    check = next(c for c in result.engine_result.verification.checks if c.code == 'PAIR_ASSIGNED_OPERATION_REQUIRED')
    assert check.crane_id == 'SCENARIO-1-CRANE-2'


def test_tie_recomputation_blocker_is_in_protocol_verification():
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
    from crane_plan.models import CraneConfiguration
    project = make_project(level_m=50)
    project.parapet_m = 100; project.floors = 30; project.tie_length_m = 1
    scenario = make_scenario(); p = scenario.placements[0]
    p.required_hook_height_m = 54.4; p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4]; p.tie_in_stage_sections = [2]
    optimizer = CraneConfiguration(p.crane_id, p.model, 1, 60, 6000, 44.4, ((60, 1350),), 'passport')
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((optimizer,), CATALOG, 'digest', (NORM,)))
    check = next(c for c in result.protocol.verification.checks if c.code == 'TIE_PLAN_MISMATCH')
    assert not check.passed and check.sources
    assert result.engine_result.accepted_solution is None


def test_successful_tie_recomputation_is_recorded_in_protocol():
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
    from crane_plan.models import CraneConfiguration
    project = make_project(level_m=50); project.parapet_m = 100; project.floors = 30; project.tie_length_m = 30
    project.loads[0].rigging_verified = True; project.loads[0].rigging_evidence = 'passport'
    scenario = make_scenario(); p = scenario.placements[0]
    p.required_hook_height_m = 54.4; p.accepted_crane_height_m = 54.4
    p.tie_in_levels_m = [38.4]; p.tie_in_stage_sections = [2]
    optimizer = CraneConfiguration(p.crane_id, p.model, 1, 60, 6000, 44.4, ((60, 1350),), 'passport')
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((optimizer,), CATALOG, 'digest', (NORM,)))
    check = next(c for c in result.protocol.verification.checks if c.code == 'TIE_PLAN_VERIFIED')
    assert check.passed and check.measured_value is not None and check.limit is not None and check.sources


def test_dimensions_without_passport_source_are_not_verified():
    from crane_plan.engine.domain import SourceKind, SourceLocator
    config = replace(CATALOG[0], source=SourceLocator(SourceKind.PROJECT, 'site', 'statement', sha256='a'*64))
    assert any(issue.code == 'PASSPORT_SOURCE_REQUIRED' for issue in validate_capacity_curve(config))
