from dataclasses import replace
import math
import pytest
from crane_plan.calculation_models import CatalogBundle
from crane_plan.engine.domain import SourceKind, SourceLocator, LiftEndpoint
from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
from crane_plan.models import Load, LiftRoute, RouteWaypoint
from test_engine_integration import make_project, make_scenario, CATALOG

NORM = SourceLocator(SourceKind.NORMATIVE, 'rule', 'clause', sha256='a'*64)

def bundle(sources=(NORM,)):
    return CatalogBundle((), CATALOG, 'digest', sources)

def ready():
    p = make_project(); p.loads[0].rigging_verified = True; p.loads[0].rigging_evidence = 'passport'
    return p

@pytest.mark.parametrize('sources', [(), (SourceLocator(SourceKind.PROJECT, 'id', 'loc', sha256='a'*64),)])
def test_normative_evidence_required(sources):
    p = ready(); r = verify_candidate(p, make_scenario(), expand_stage1_operations(p), bundle(sources))
    assert not r.release_allowed
    assert any(c.code == 'RULE_SOURCE_UNVERIFIED' and not c.passed for c in r.protocol.verification.checks)

@pytest.mark.parametrize('reverse', [False, True])
def test_exact_route_wins_over_generic(reverse):
    p = ready(); s = make_scenario()
    good = LiftRoute('WP1:unloading->work-1', (RouteWaypoint(-15,0,25,'radial'), RouteWaypoint(25,0,25,'radial')),25,(), '')
    bad = LiftRoute('OP-W1-L1', (RouteWaypoint(-15,0,50,'radial'), RouteWaypoint(25,0,50,'radial')),50,(), '')
    s.routes = [bad,good] if reverse else [good,bad]
    r = verify_candidate(p,s,expand_stage1_operations(p),bundle())
    assert not r.release_allowed
    assert not next(c for c in r.protocol.verification.checks if c.code == 'ROUTE_EXACT_CLEAR').passed

def test_unsupported_jib_height_is_blocked():
    p=ready(); s=make_scenario(); s.placements[0].jib_level_m=100
    r=verify_candidate(p,s,expand_stage1_operations(p),bundle())
    assert not r.release_allowed

def test_identity_cannot_select_other_load():
    p=ready(); p.loads.append(Load('heavy',7000,100,1,1,2)); p.work_points[0].critical_load_indices=[0,1]
    request=replace(expand_stage1_operations(p)[1], load_template_id='LOAD-L1')
    r=verify_candidate(p,make_scenario(),(request,),bundle())
    assert not r.release_allowed

def test_pickup_height_is_checked():
    p=ready(); request=replace(expand_stage1_operations(p)[0],source=LiftEndpoint(-15,0,65))
    r=verify_candidate(p,make_scenario(),(request,),bundle())
    assert not r.release_allowed

def test_nonfinite_tie_data_is_blocked():
    p=ready(); p.tie_length_m=math.nan
    s=make_scenario(); s.placements[0].required_hook_height_m=54.4; s.placements[0].accepted_crane_height_m=54.4; s.placements[0].tie_in_levels_m=[38.4]; s.placements[0].tie_in_stage_sections=[2]
    from crane_plan.models import CraneConfiguration
    opt=CraneConfiguration(s.placements[0].crane_id,'crane',1,60,6000,44.4,((60,1350),),'passport')
    r=verify_candidate(p,s,expand_stage1_operations(p),CatalogBundle((opt,),CATALOG,'digest',(NORM,)))
    assert not r.release_allowed

def test_operation_identity_is_visible_in_protocol():
    p=ready(); req=expand_stage1_operations(p)[0]; r=verify_candidate(p,make_scenario(),(req,),bundle())
    assert req.request_id in r.protocol.project.operations[0].id


@pytest.mark.parametrize("bottom, expected", [(12.99, False), (13.0, True)])
def test_route_rejects_reduced_clearance_below_three_metres(bottom, expected):
    from crane_plan.engine.domain import RestrictedZoneV3, RestrictedZoneTypeV3, OperationRouteV3, RouteWaypointV3
    from crane_plan.engine.verification import verify_solution
    from test_engine_verification import make_case
    project, catalog, solution = make_case()
    zone_poly=((10,-1),(20,-1),(20,1),(10,1))
    zone=RestrictedZoneV3('z','obstacle',RestrictedZoneTypeV3.HEIGHT_OBSTACLE,zone_poly,10,0,zone_poly)
    project=replace(project,site=replace(project.site,restricted_zones=(zone,)),route_settings=replace(project.route_settings,vertical_clearance_m=0))
    op=replace(project.operations[0],destination=LiftEndpoint(30,0,0)); project=replace(project,operations=(op,))
    placement=replace(solution.stages[0].placements[0],jib_bottom_m=20)
    stage=replace(solution.stages[0],placements=(placement,))
    hook=bottom+3.5
    route=OperationRouteV3('OP1','C1',hook,(RouteWaypointV3(5,0,hook,'radial'),RouteWaypointV3(30,0,hook,'radial')),'a','b')
    solution=replace(solution,stages=(stage,),operation_routes=(route,))
    report=verify_solution(project,catalog,solution)
    assert next(c for c in report.checks if c.code=='ROUTE_EXACT_CLEAR').passed == expected


@pytest.mark.parametrize("jib, expected", [(12.99, False), (13.0, True)])
def test_trolley_route_checks_full_boom_for_obstacles(jib, expected):
    from crane_plan.engine.domain import RestrictedZoneV3, RestrictedZoneTypeV3, OperationRouteV3, RouteWaypointV3
    from crane_plan.engine.verification import verify_solution
    from test_engine_verification import make_case
    project, catalog, solution = make_case()
    zone_poly=((20,-1),(22,-1),(22,1),(20,1))
    zone=RestrictedZoneV3('z','obstacle',RestrictedZoneTypeV3.HEIGHT_OBSTACLE,zone_poly,10,0,zone_poly)
    project=replace(project,site=replace(project.site,restricted_zones=(zone,)))
    op=replace(project.operations[0],source=LiftEndpoint(5,0,0),destination=LiftEndpoint(10,0,0)); project=replace(project,operations=(op,))
    placement=replace(solution.stages[0].placements[0],jib_bottom_m=jib)
    stage=replace(solution.stages[0],placements=(placement,))
    route=OperationRouteV3('OP1','C1',20,(RouteWaypointV3(5,0,20,'radial'),RouteWaypointV3(10,0,20,'radial')),'a','b')
    report=verify_solution(project,catalog,replace(solution,stages=(stage,),operation_routes=(route,)))
    assert next(c for c in report.checks if c.code=='ROUTE_EXACT_CLEAR').passed == expected


def pair_case():
    from crane_plan.engine.domain import CranePlacementV3, OperationAssignment, OperationRouteV3, RouteWaypointV3
    from test_engine_verification import make_case
    project, catalog, solution = make_case()
    op1 = project.operations[0]
    op2 = replace(op1, id='OP2', source=LiftEndpoint(35,26,0), destination=LiftEndpoint(35,29,0))
    project = replace(project, operations=(op1, op2))
    first=replace(solution.stages[0].placements[0],jib_bottom_m=20)
    second=CranePlacementV3('C2','S1','CFG',35,25,jib_bottom_m=30)
    stage=replace(solution.stages[0],placements=(first,second),assignments=(OperationAssignment('OP1','C1'),OperationAssignment('OP2','C2')))
    routes=(OperationRouteV3('OP1','C1',30,(RouteWaypointV3(5,0,30,'radial'),RouteWaypointV3(30,0,30,'radial')),'a','b'),
            OperationRouteV3('OP2','C2',30,(RouteWaypointV3(35,26,30,'radial'),RouteWaypointV3(35,29,30,'radial')),'a','b'))
    return project,catalog,replace(solution,stages=(stage,),operation_routes=routes)


def test_pair_reports_measured_passport_clearance():
    from crane_plan.engine.verification import verify_solution
    p,c,s=pair_case()
    stage=replace(s.stages[0],placements=tuple(replace(item,jib_bottom_m=42.3) for item in s.stages[0].placements))
    s=replace(s,stages=(stage,))
    check=next(x for x in verify_solution(p,c,s).checks if x.code=='SECOND_CRANE_CONFLICT')
    assert check.passed
    assert 'horizontal=' in str(check.measured_value) and 'vertical=' in str(check.measured_value)
    assert 'tower' in str(check.limit) and 'jib' in str(check.limit)


def test_pair_cannot_pass_when_route_danger_envelope_fails():
    from crane_plan.engine.domain import OperationRouteV3, RouteWaypointV3
    from crane_plan.engine.verification import verify_solution
    p,c,s=pair_case()
    op=replace(p.operations[0],source=LiftEndpoint(44,0,0),destination=LiftEndpoint(45,0,20))
    p=replace(p,operations=(op,p.operations[1]))
    route=OperationRouteV3('OP1','C1',30,(RouteWaypointV3(44,0,30,'radial'),RouteWaypointV3(45,0,30,'radial')),'a','b')
    c={'CFG':replace(c['CFG'],jib_length_m=50,allowed_jib_lengths_m=(25,30,50),capacity_curve=(*c['CFG'].capacity_curve,replace(c['CFG'].capacity_curve[-1],radius_m=50)))}
    s=replace(s,operation_routes=(route,s.operation_routes[1]))
    report=verify_solution(p,c,s)
    assert not next(x for x in report.checks if x.code=='DANGER_ROUTE_INSIDE_SITE' and x.operation_id=='OP1').passed
    assert not next(x for x in report.checks if x.code=='SECOND_CRANE_CONFLICT').passed


def test_ambiguous_generic_routes_are_blocked():
    p=ready(); s=make_scenario()
    s.routes=[LiftRoute('WP1:unloading->work-1',(RouteWaypoint(-15,0,25,'radial'),RouteWaypoint(25,0,25,'radial')),25,(),''),
              LiftRoute('WP1:storage-1->work-1',(RouteWaypoint(-5,0,25,'radial'),RouteWaypoint(25,0,25,'radial')),25,(),'')]
    result=verify_candidate(p,s,expand_stage1_operations(p),bundle())
    assert not result.release_allowed
    assert any('AMBIGUOUS_OPERATION_ROUTE' in message for message in result.messages)


def test_nonfinite_tie_input_has_specific_blocker():
    from crane_plan.models import CraneConfiguration
    p=ready(); p.parapet_m=100; p.floors=30; p.tie_length_m=math.nan
    s=make_scenario(); q=s.placements[0]; q.required_hook_height_m=54.4; q.accepted_crane_height_m=54.4; q.tie_in_levels_m=[38.4]; q.tie_in_stage_sections=[2]
    config=CraneConfiguration(q.crane_id,q.model,1,60,6000,44.4,((60,1350),),'passport')
    result=verify_candidate(p,s,expand_stage1_operations(p),CatalogBundle((config,),CATALOG,'digest',(NORM,)))
    assert not result.release_allowed
    assert any(c.code=='TIE_PLAN_INVALID' and 'nan' in str(c.measured_value) for c in result.protocol.verification.checks)


def test_nonfinite_building_geometry_does_not_crash_tie_verification():
    from crane_plan.models import CraneConfiguration
    p=ready(); p.parapet_m=100; p.floors=30; p.site.building[0]=(math.nan,-10)
    s=make_scenario(); q=s.placements[0]; q.required_hook_height_m=54.4; q.accepted_crane_height_m=54.4; q.tie_in_levels_m=[38.4]; q.tie_in_stage_sections=[2]
    config=CraneConfiguration(q.crane_id,q.model,1,60,6000,44.4,((60,1350),),'passport')
    result=verify_candidate(p,s,expand_stage1_operations(p),CatalogBundle((config,),CATALOG,'digest',(NORM,)))
    assert not result.release_allowed
    assert any('TIE_PLAN_INVALID' in m and 'nan' in m for m in result.messages)


def test_unknown_source_token_cannot_claim_unloading_identity():
    p=ready(); req=replace(expand_stage1_operations(p)[0], request_id='W1-L1-unknown')
    result=verify_candidate(p,make_scenario(),(req,),bundle())
    assert not result.release_allowed


def test_nonfinite_verified_free_height_does_not_crash_tie_verification():
    p=ready(); s=make_scenario(); q=s.placements[0]; q.accepted_crane_height_m=54.4; q.tie_in_levels_m=[38.4]; q.tie_in_stage_sections=[2]
    result=verify_candidate(p,s,expand_stage1_operations(p),CatalogBundle((),(replace(CATALOG[0],max_free_standing_hook_height_m=math.nan),),'digest',(NORM,)))
    assert not result.release_allowed
    assert any('TIE_PLAN_INVALID' in m and 'nan' in m for m in result.messages)


def test_route_endpoint_hook_height_must_serve_manual_pickup():
    p=ready(); s=make_scenario(); request=replace(expand_stage1_operations(p)[0],source=LiftEndpoint(-15,0,25))
    s.routes=[LiftRoute('OP-W1-L1',(RouteWaypoint(-15,0,25,'radial'),RouteWaypoint(25,0,25,'radial')),25,(),'')]
    result=verify_candidate(p,s,(request,),bundle())
    check=next(c for c in result.protocol.verification.checks if c.code=='ROUTE_EXACT_CLEAR')
    assert not check.passed and 'endpoint elevations' in check.measured_value


def test_non_slew_edge_with_changing_heading_checks_both_boom_directions():
    from crane_plan.engine.domain import RestrictedZoneV3, RestrictedZoneTypeV3, OperationRouteV3, RouteWaypointV3
    from crane_plan.engine.verification import verify_solution
    from test_engine_verification import make_case
    p,c,s=make_case(); poly=((-1,20),(1,20),(1,22),(-1,22))
    zone=RestrictedZoneV3('z','obstacle',RestrictedZoneTypeV3.HEIGHT_OBSTACLE,poly,10,0,poly)
    p=replace(p,site=replace(p.site,restricted_zones=(zone,)),operations=(replace(p.operations[0],destination=LiftEndpoint(0,5,0)),))
    crane=replace(s.stages[0].placements[0],jib_bottom_m=12.99)
    stage=replace(s.stages[0],placements=(crane,))
    route=OperationRouteV3('OP1','C1',20,(RouteWaypointV3(5,0,20,'radial'),RouteWaypointV3(0,5,20,'radial')),'a','b')
    report=verify_solution(p,c,replace(s,stages=(stage,),operation_routes=(route,)))
    assert not next(x for x in report.checks if x.code=='ROUTE_EXACT_CLEAR').passed
