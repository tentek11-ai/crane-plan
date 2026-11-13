from dataclasses import replace
import pytest
from test_engine_integration import make_project, make_scenario, CATALOG
from crane_plan.models import Load
from crane_plan.calculation_models import CatalogBundle
from crane_plan.engine.domain import LiftEndpoint, SourceKind, SourceLocator
from crane_plan.stage1_search import expand_stage1_operations, verify_candidate


def test_expansion_keeps_every_assigned_load_and_unloading_source():
    project = make_project()
    project.loads.extend([Load('second', 2000, 100, 1, 1, 2), Load('third', 3000, 100, 1, 1, 3)])
    project.work_points[0].critical_load_indices = [0, 1, 2]
    operations = expand_stage1_operations(project)
    assert len(operations) == 3
    assert len({op.request_id for op in operations}) == 3
    assert all('W1' in op.request_id and 'unloading' in op.request_id for op in operations)
    assert [op.load_template_id for op in operations] == ['LOAD-L1', 'LOAD-L2', 'LOAD-L3']
    assert all(op.source == LiftEndpoint(-15, 0, 0) for op in operations)


def test_expansion_uses_transient_destination_anchor_and_does_not_substitute_invalid_loads():
    project = make_project()
    project.work_points[0].critical_load_indices = [0, 99]
    assert len(expand_stage1_operations(project)) == 1
    project.site.unloading_zone = []
    operations = expand_stage1_operations(project)

    assert len(operations) == 1
    assert operations[0].source == operations[0].destination
    assert operations[0].source_locator.kind is SourceKind.ASSUMPTION
    assert 'not assigned' in operations[0].source_locator.note


def test_verification_uses_supplied_operations_and_manual_source():
    project = make_project()
    project.loads[0].rigging_verified = True
    project.loads[0].rigging_evidence = 'passport'
    request = expand_stage1_operations(project)[0]
    locator = SourceLocator(SourceKind.PROJECT, 'manual', 'locked')
    request = replace(request, source=LiftEndpoint(-12, 1, 0), source_locator=locator)
    result = verify_candidate(project, make_scenario(), (request,), CatalogBundle((), CATALOG, 'digest'))
    operation = result.protocol.project.operations[0]
    assert operation.source == request.source
    assert operation.sources == (locator,)
    assert len(result.protocol.project.operations) == 1


def test_every_assigned_load_reaches_verification_and_heavy_load_fails():
    project = make_project()
    project.loads.append(Load('heavy', 7000, 100, 1, 1, 2))
    project.work_points[0].critical_load_indices = [0, 1]
    requests = expand_stage1_operations(project)
    result = verify_candidate(project, make_scenario(), requests, CatalogBundle((), CATALOG, 'digest'))
    assert len(result.protocol.project.operations) == 2
    assert any(check.code == 'CAPACITY_INSUFFICIENT' and not check.passed for check in result.engine_result.verification.checks)


def test_serialized_checks_preserve_source_evidence():
    project = make_project()
    result = verify_candidate(project, make_scenario(), expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    evidence = next(check for check in result.to_dict()['checks'] if check['code'] == 'SOURCE_EVIDENCE')
    assert any(source['kind'] == 'ASSUMPTION' for source in evidence['sources'])
    assert result.release_allowed is False


def test_each_operation_has_one_crane_assignment():
    project = make_project()
    project.loads.append(Load('second', 2000, 100, 1, 1, 2))
    project.work_points[0].critical_load_indices = [0, 1]
    result = verify_candidate(project, make_scenario(), expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    assignments = result.protocol.solution.stages[0].assignments
    ids = [assignment.operation_id for assignment in assignments]
    assert len(ids) == len(set(ids)) == 2


def test_clearance_boundary_and_tower_axis():
    from crane_plan.models import RestrictedZone, RestrictedZoneKind
    from crane_plan.restricted_zones import load_may_overfly, jib_may_overfly, tower_is_allowed
    zone = RestrictedZone('z', 'obstacle', RestrictedZoneKind.HEIGHT_OBSTACLE,
                          [(0, 0), (2, 0), (2, 2), (0, 2)], 10)
    for predicate in (load_may_overfly, jib_may_overfly):
        assert predicate(zone, 13, 3)
        assert not predicate(zone, 12.99, 3)
    assert not tower_is_allowed(zone, (1, 1), 0)


def test_first_tie_and_section_limit():
    from crane_plan.tieins import calculate_tie_in_plan
    plan = calculate_tie_in_plan(100, 44.4, 100, 30)
    assert plan.stages[0].level_m <= 44.4 - 6
    assert all(stage.sections_this_stage <= 5 for stage in plan.stages)


def test_storage_chain_becomes_one_verified_operation():
    from crane_plan.models import LiftRoute, RouteWaypoint
    project = make_project()
    scenario = make_scenario()
    scenario.routes = [
        LiftRoute('WP1:unloading->storage-1', (RouteWaypoint(-15, 0, 25, 'radial'), RouteWaypoint(-5, 0, 25, 'radial')), 25, (), ''),
        LiftRoute('WP1:storage-1->work-1', (RouteWaypoint(-5, 0, 25, 'radial'), RouteWaypoint(25, 0, 25, 'radial')), 25, (), ''),
    ]
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    route, = result.protocol.solution.operation_routes
    assert [(p.x_m, p.y_m) for p in route.waypoints] == [(-15, 0), (-5, 0), (-5, 0), (25, 0)]
    assert next(c for c in result.engine_result.verification.checks if c.code == 'ROUTE_EXACT_CLEAR').passed


def test_catalog_assumption_cannot_be_a_verified_pass():
    project = make_project()
    project.loads[0].rigging_verified = True
    project.loads[0].rigging_evidence = 'passport'
    source = SourceLocator(SourceKind.ASSUMPTION, '', '', note='clearance source unconfirmed')
    result = verify_candidate(project, make_scenario(), expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest', (source,)))
    assert result.release_allowed is False


def test_route_height_failure_rejects_otherwise_reachable_load():
    from crane_plan.models import LiftRoute, RouteWaypoint
    project = make_project()
    scenario = make_scenario()
    scenario.routes = [LiftRoute('WP1:unloading->work-1', (
        RouteWaypoint(-15, 0, 50, 'radial'), RouteWaypoint(25, 0, 50, 'radial')),
        50, (), '')]
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    route_check = next(c for c in result.engine_result.verification.checks if c.code == 'ROUTE_EXACT_CLEAR')
    assert not route_check.passed
    assert 'height' in route_check.measured_value


def test_two_crane_pass_requires_passport_envelope_evidence():
    from copy import deepcopy
    project = make_project()
    project.loads[0].rigging_verified = True
    project.loads[0].rigging_evidence = 'passport'
    scenario = make_scenario()
    second = deepcopy(scenario.placements[0])
    second.y = 15
    second.assigned_work_points = []
    scenario.placements.append(second)
    missing = (replace(CATALOG[0], tower_width_m=0),)
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((), missing, 'digest'))
    assert not result.release_allowed
    assert any(check.code == 'CONFIGURATION_SUPPORTED' and not check.passed for check in result.engine_result.verification.checks)


def test_tie_schedule_requires_expert_review_in_stage1():
    project = make_project()
    project.loads[0].rigging_verified = True
    project.loads[0].rigging_evidence = 'passport'
    scenario = make_scenario()
    scenario.placements[0].tie_in_levels_m = [38.4]
    result = verify_candidate(project, scenario, expand_stage1_operations(project), CatalogBundle((), CATALOG, 'digest'))
    assert result.status.value == 'EXPERT_REVIEW_REQUIRED'
    assert not result.release_allowed
    assert any('TIE_INS_NOT_VERIFIED' in message for message in result.messages)
