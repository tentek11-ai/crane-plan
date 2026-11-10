from dataclasses import replace
import pytest
from crane_plan.calculation_models import CatalogBundle
from crane_plan.engine.domain import LiftEndpoint, SourceKind, SourceLocator
from crane_plan.engine.operations import _operation_id
from crane_plan.models import LiftRoute, RouteWaypoint
from crane_plan.stage1_search import expand_stage1_operations, verify_candidate
from test_engine_integration import CATALOG, make_project, make_scenario
from test_stage1_safety_round1 import pair_case

NORM = SourceLocator(SourceKind.NORMATIVE, 'rule', 'clause', sha256='a'*64)

def prepare():
    p=make_project(); p.loads[0].rigging_verified=True; p.loads[0].rigging_evidence='passport'
    return p,make_scenario(),CatalogBundle((),CATALOG,'digest',(NORM,))

def route(id, start, end, height):
    return LiftRoute(id,(RouteWaypoint(*start,height,'radial'),RouteWaypoint(*end,height,'radial')),height,(),'')

@pytest.mark.parametrize('reverse',[False,True])
def test_duplicate_generic_storage_feeders_block_in_either_order(reverse):
    p,s,c=prepare()
    a=route('WP1:unloading->storage-1',(-15,0),(-5,0),25)
    b=route('WP1:unloading->storage-1',(-15,0),(-5,0),50)
    s.routes=([b,a] if reverse else [a,b])+[route('WP1:storage-1->work-1',(-5,0),(25,0),25)]
    r=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert not r.release_allowed
    assert any('AMBIGUOUS' in m for m in r.messages)

def test_jib_low_installed_height_is_rejected():
    p,s,c=prepare(); s.placements[0].jib_level_m=2
    s.routes=[route('OP-W1-L1',(-15,0),(25,0),35)]
    r=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert not r.release_allowed
    assert not next(x for x in r.protocol.verification.checks if x.code=='JIB_ELEVATION_SUPPORTED').passed

def test_stage1_requires_explicit_route_for_single_crane():
    p,s,c=prepare(); r=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert not r.release_allowed
    assert any(x.code=='STAGE1_ROUTE_REQUIRED' and not x.passed for x in r.protocol.verification.checks)

def test_old_digest_only_route_remains_recognized():
    p,s,c=prepare(); req=expand_stage1_operations(p)[0]
    old='OP-'+_operation_id(req).rsplit('-',1)[-1]
    s.routes=[route(old,(-15,0),(25,0),50)]
    r=verify_candidate(p,s,(req,),c)
    assert not r.release_allowed
    assert not next(x for x in r.protocol.verification.checks if x.code=='ROUTE_EXACT_CLEAR').passed

@pytest.mark.parametrize('sources', [(), (SourceLocator(SourceKind.PROJECT,'bad','locator',sha256='a'*64),)])
def test_normative_blocker_has_normative_evidence(sources):
    p,s,_=prepare(); r=verify_candidate(p,s,expand_stage1_operations(p),CatalogBundle((),CATALOG,'digest',sources))
    check=next(x for x in r.protocol.verification.checks if x.code=='RULE_SOURCE_UNVERIFIED')
    assert 'normative' in str(check.limit).lower()
    assert check.sources == sources

def test_load_jib_conflict_records_numeric_distance_and_envelope():
    from crane_plan.engine.domain import CranePlacementV3, OperationAssignment, OperationRouteV3, RouteWaypointV3
    from crane_plan.engine.verification import verify_solution
    p,c,s=pair_case(); op1=replace(p.operations[0],source=LiftEndpoint(15,19,0),destination=LiftEndpoint(15,21,0))
    op2=replace(p.operations[1],source=LiftEndpoint(5,20,0),destination=LiftEndpoint(10,20,0))
    p=replace(p,operations=(op1,op2))
    stage=replace(s.stages[0],placements=(replace(s.stages[0].placements[0],jib_bottom_m=20),CranePlacementV3('C2','S1','CFG',0,20,jib_bottom_m=27)),assignments=(OperationAssignment('OP1','C1'),OperationAssignment('OP2','C2')))
    routes=(OperationRouteV3('OP1','C1',30,(RouteWaypointV3(15,19,30,'radial'),RouteWaypointV3(15,21,30,'radial')),'a','b'),OperationRouteV3('OP2','C2',30,(RouteWaypointV3(5,20,30,'radial'),RouteWaypointV3(10,20,30,'radial')),'a','b'))
    result=verify_solution(p,c,replace(s,stages=(stage,),operation_routes=routes))
    check=next(x for x in result.checks if x.code=='PAIR_LOAD_JIB_CLEARANCE')
    assert check.measured_value == pytest.approx(0)
    assert check.limit == pytest.approx(1)
    assert not check.passed and check.sources

@pytest.mark.parametrize('reverse',[False, True])
def test_exact_feeder_precedes_generic_regardless_of_order(reverse):
    p,s,c=prepare()
    generic=route('WP1:unloading->storage-1',(-15,0),(-5,0),50)
    exact=route('OP-W1-L1:unloading->storage-1',(-15,0),(-5,0),25)
    s.routes=([generic,exact] if reverse else [exact,generic])+[route('WP1:storage-1->work-1',(-5,0),(25,0),25)]
    result=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert result.release_allowed, result.messages

@pytest.mark.parametrize('reverse',[False,True])
def test_unsafe_exact_feeder_cannot_be_hidden_by_safe_generic(reverse):
    p,s,c=prepare()
    generic=route('WP1:unloading->storage-1',(-15,0),(-5,0),25)
    exact=route('OP-W1-L1:unloading->storage-1',(-15,0),(-5,0),50)
    s.routes=([generic,exact] if reverse else [exact,generic])+[route('WP1:storage-1->work-1',(-5,0),(25,0),50)]
    result=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert not result.release_allowed
    assert not next(x for x in result.protocol.verification.checks if x.code=='ROUTE_EXACT_CLEAR').passed


def test_missing_stage1_route_protocol_identifies_operation_and_crane():
    p,s,c=prepare(); req=expand_stage1_operations(p)[0]
    result=verify_candidate(p,s,(req,),c)
    check=next(x for x in result.protocol.verification.checks if x.code=='STAGE1_ROUTE_REQUIRED')
    assert check.operation_id == result.protocol.project.operations[0].id
    assert check.crane_id == 'SCENARIO-1-CRANE-1'
    assert req.source_locator in check.sources

@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('failure', ['short', 'xy_gap', 'height_gap'])
def test_exact_feeder_must_form_continuous_two_leg_route(reverse, failure):
    p,s,c=prepare()
    generic=route('WP1:unloading->storage-1',(-15,0),(-15,0),25)
    if failure == 'short':
        feeder=LiftRoute('OP-W1-L1:unloading->storage-1',(RouteWaypoint(-15,0,25,'radial'),),25,(),'')
    elif failure == 'xy_gap':
        feeder=route('OP-W1-L1:unloading->storage-1',(-15,0),(-14,0),50)
    else:
        feeder=LiftRoute('OP-W1-L1:unloading->storage-1',(RouteWaypoint(-15,0,25,'radial'),RouteWaypoint(-15,0,25.5,'radial')),25.5,(),'')
    terminal=route('WP1:storage-1->work-1',(-15,0),(25,0),25)
    s.routes=([generic,feeder] if reverse else [feeder,generic])+[terminal]
    result=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert not result.release_allowed
    assert any('FEEDER_ROUTE_INVALID' in message for message in result.messages)
    assert not result.protocol.solution.operation_routes


@pytest.mark.parametrize('reverse',[False, True])
@pytest.mark.parametrize('height, passed', [(25,True),(50,False)])
def test_connected_exact_feeder_is_joined_and_verified(reverse, height, passed):
    p,s,c=prepare()
    generic=route('WP1:unloading->storage-1',(-15,0),(-15,0),25)
    feeder=route('OP-W1-L1:unloading->storage-1',(-15,0),(-15,0),height)
    terminal=route('WP1:storage-1->work-1',(-15,0),(25,0),height)
    s.routes=([generic,feeder] if reverse else [feeder,generic])+[terminal]
    result=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert len(result.protocol.solution.operation_routes[0].waypoints)==4
    assert result.release_allowed == passed
    check=next(check for check in result.protocol.verification.checks if check.code=='ROUTE_EXACT_CLEAR')
    assert check.passed == passed

@pytest.mark.parametrize('gap, allowed', [(0.5, True), (0.501, False)])
def test_feeder_join_uses_project_route_tolerance(gap, allowed):
    p,s,c=prepare()
    feeder=route('OP-W1-L1:unloading->storage-1',(-15,0),(-15+gap,0),25)
    terminal=route('WP1:storage-1->work-1',(-15,0),(25,0),25)
    s.routes=[feeder,terminal]
    result=verify_candidate(p,s,expand_stage1_operations(p),c)
    assert result.release_allowed == allowed
    if not allowed:
        assert any('FEEDER_ROUTE_INVALID' in message for message in result.messages)
