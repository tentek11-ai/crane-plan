from __future__ import annotations

from collections.abc import Sequence

from .calculation_models import CatalogBundle
from .engine.domain import LiftEndpoint, SourceKind, SourceLocator
from .engine.integration import ScenarioVerificationV21, verify_scenario_v21
from .engine.operations import OperationRequest
from .geometry import polygon_centroid
from .models import ProjectInput, ScenarioResult


def expand_stage1_operations(project: ProjectInput) -> tuple[OperationRequest, ...]:
    if not project.site.unloading_zone:
        raise ValueError('unloading polygon is required for stage 1 operations')
    x, y = polygon_centroid(project.site.unloading_zone)
    source = LiftEndpoint(x, y, 0.0)
    requests = []
    for point_index, point in enumerate(project.work_points):
        for load_index in point.assigned_load_indices():
            if not 0 <= load_index < len(project.loads) or not project.loads[load_index].active:
                continue
            load = project.loads[load_index]
            requests.append(OperationRequest(
                f'W{point_index + 1}-L{load_index + 1}-unloading', 'MAIN_STAGE',
                f'LOAD-L{load_index + 1}', source,
                LiftEndpoint(point.x, point.y, point.level_m), load.lifts,
                SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'unloading zone'),
            ))
    return tuple(requests)


def verify_candidate(project: ProjectInput, scenario: ScenarioResult,
                     operations: Sequence[OperationRequest], catalog: CatalogBundle) -> ScenarioVerificationV21:
    return verify_scenario_v21(project, scenario, catalog.verified, scenario_index=0,
                               run_id='STAGE1', created_at='1970-01-01T00:00:00Z',
                               operations=operations, normative_sources=catalog.normative_sources)
