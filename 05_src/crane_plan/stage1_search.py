from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import replace
from math import isfinite
import re
from time import monotonic

from .area_coverage import verify_capacity_coverage
from .calculation_models import (
    CatalogBundle,
    CalculationSettings,
    SearchOutcome,
    SearchProgress,
    SearchStatus,
    Stage1Issue,
    Stage1Readiness,
)
from .engine.domain import LiftEndpoint, SourceKind, SourceLocator
from .engine.integration import IntegrationStatus, ScenarioVerificationV21, verify_scenario_v21
from .engine.operations import OperationRequest
from .engine.protocol import build_protocol
from .engine.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationStatus,
    continuous_service_region_check,
)
from .geometry import distance_to_polygon, polygon_centroid
from .tieins import calculate_tie_in_plan
from .stage1_validation import _source_complete
from .stage1_validation import build_standard_area_requirement
from .models import CalculationInputMode, ProjectInput, ScenarioResult
from .optimizer import optimize, recalculate_operation_metrics
from .service_region import verify_service_region_coverage
from .unloading_zones import resolve_unloading_sources


_EVIDENCE_CHECK_CODES = {"SOURCE_EVIDENCE", "LOAD_DATA_EVIDENCE", "RIGGING_EVIDENCE"}
_CAPACITY_CHECK_TOKENS = ("CAPACITY", "HEIGHT", "REACH", "COVERAGE")
_DEFERRED_LOGISTICS_CHECK_TOKENS = ("ROUTE", "FEEDER")
_HARD_ROUTE_CHECK_TOKENS = ("DANGER", "CONTINUOUS_SERVICE_REGION", "SERVICE_REGION")


def is_deferred_stage1_check(code: object) -> bool:
    """Return whether a failed check belongs to evidence/logistics for Stage 2."""
    normalized = str(code).upper()
    return normalized in _EVIDENCE_CHECK_CODES or any(
        token in normalized for token in _DEFERRED_LOGISTICS_CHECK_TOKENS
    )


def classify_stage1_readiness(verification: ScenarioVerificationV21) -> Stage1Readiness:
    """Classify technical feasibility independently from evidence completeness."""
    engine = getattr(verification, "engine_result", None)
    report = getattr(engine, "verification", None) if engine is not None else None
    if report is None:
        return Stage1Readiness(False, False, False, False)
    geometry_ok = capacity_ok = routes_ok = evidence_ok = True
    for check in report.checks:
        code = str(check.code).upper()
        failed = not bool(check.passed)
        if code in _EVIDENCE_CHECK_CODES:
            if failed or bool(getattr(check, "review_required", False)):
                evidence_ok = False
            continue
        if not failed:
            continue
        if any(token in code for token in _HARD_ROUTE_CHECK_TOKENS):
            routes_ok = False
        elif is_deferred_stage1_check(code):
            evidence_ok = False
        elif any(token in code for token in _CAPACITY_CHECK_TOKENS):
            capacity_ok = False
        else:
            geometry_ok = False
    return Stage1Readiness(geometry_ok, capacity_ok, routes_ok, evidence_ok)


def _candidate_is_technically_feasible(verification: ScenarioVerificationV21) -> bool:
    return classify_stage1_readiness(verification).technical_feasible


def _run_optimizer_batch(
    project, configs, *, max_variants, step_m, candidate_points,
    passport_dimensions, checkpoint, progress,
    allowed_crane_counts: tuple[int, ...] = (1, 2),
):
    return optimize(project, list(configs), max_variants=max_variants, step_m=step_m,
                    candidate_points=candidate_points, passport_dimensions=passport_dimensions,
                    checkpoint=checkpoint, progress=progress,
                    allowed_crane_counts=allowed_crane_counts,
                    defer_logistics=bool(getattr(project, "_defer_stage1_logistics", False)))


def _candidate_key(candidate: ScenarioResult) -> tuple:
    return (tuple((p.crane_id, round(p.x, 6), round(p.y, 6), round(p.jib_length_m, 6),
                  round(p.accepted_crane_height_m, 6), tuple(p.tie_in_levels_m)) for p in candidate.placements),
            tuple(sorted(candidate.operation_assignment_slots.items())))


def _with_fixed_assignments(project: ProjectInput, candidate: ScenarioResult,
                            assignments: tuple[tuple[int, int, int], ...]) -> ScenarioResult | None:
    operation_slots = dict(candidate.operation_assignment_slots)
    for point_index, load_index, crane_slot in assignments:
        if not (0 <= point_index < len(project.work_points) and 0 <= load_index < len(project.loads)):
            return None
        if load_index not in project.work_points[point_index].assigned_load_indices():
            return None
        if not (1 <= crane_slot <= len(candidate.placements)):
            return None
        operation_id = f"OP-W{point_index + 1}-L{load_index + 1}"
        existing = operation_slots.get(operation_id)
        if existing is not None and existing != crane_slot:
            return None
        operation_slots[operation_id] = crane_slot
    for point_index, point in enumerate(project.work_points):
        owners = [
            slot for slot, placement in enumerate(candidate.placements, start=1)
            if point_index in placement.assigned_work_points
        ]
        if not owners:
            return None
        for load_index in point.assigned_load_indices():
            if 0 <= load_index < len(project.loads) and project.loads[load_index].active:
                operation_id = f"OP-W{point_index + 1}-L{load_index + 1}"
                operation_slots.setdefault(operation_id, owners[0])
    return replace(candidate, operation_assignment_slots=operation_slots)


def _passport_jibs_match(candidate: ScenarioResult, catalog: CatalogBundle, step_m: float) -> bool:
    allowed = {item.id: tuple(sorted(item.allowed_jib_lengths_m)) for item in catalog.verified}
    for placement in candidate.placements:
        lengths = allowed.get(placement.crane_id, ())
        if not lengths or not any(abs(placement.jib_length_m - value) <= 1e-6 for value in lengths):
            return False
        if abs((placement.jib_length_m / step_m) - round(placement.jib_length_m / step_m)) > 1e-6:
            return False
    return True


def _local_points(candidates: Sequence[ScenarioResult], grid_step: float, local_step: float) -> tuple[tuple[float, float], ...]:
    points = set()
    count = int(round(grid_step / local_step))
    for candidate in candidates:
        for placement in candidate.placements:
            for ix in range(-count, count + 1):
                for iy in range(-count, count + 1):
                    points.add((round(placement.x + ix * local_step, 9), round(placement.y + iy * local_step, 9)))
    return tuple(sorted(points))


def _diagnostic_code(message: str) -> str:
    normalized = message.casefold()
    categories = (
        ("SEARCH_REACH", ("reach", "jib", "вылет", "стрел")),
        ("SEARCH_CAPACITY", ("capacity", "грузопод", "масса", "weight")),
        ("SEARCH_HEIGHT", ("height", "высот")),
        ("SEARCH_ROUTE", ("route", "маршрут", "пронос")),
        ("SEARCH_GEOMETRY", ("geometry", "геометр", "boundary", "границ", "контур")),
        ("SEARCH_ASSIGNMENT", ("assignment", "назначен", "распредел")),
    )
    for code, tokens in categories:
        if any(token in normalized for token in tokens):
            return code
    return "SEARCH_REJECTED"


def _candidate_diagnostics(candidate: ScenarioResult, object_ref: str, extra=()) -> tuple[Stage1Issue, ...]:
    messages = [str(value) for value in candidate.reasons if str(value).strip()]
    messages.extend(str(item.message) for item in candidate.route_failures if str(item.message).strip())
    messages.extend(str(value) for value in extra if str(value).strip())
    if not messages:
        messages.append(f"Candidate rejected with status {candidate.status}")
    return tuple(Stage1Issue(_diagnostic_code(message), message, object_ref) for message in messages)


def _search_fixed_unloading(
    project: ProjectInput,
    catalog: CatalogBundle,
    settings: CalculationSettings,
    *,
    allowed_crane_counts: tuple[int, ...],
    progress: Callable[[SearchProgress], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> SearchOutcome:
    """Run deterministic bounded global and local searches and retain proven candidates only."""
    if settings.grid_step_m <= 0 or settings.local_step_m <= 0 or settings.jib_step_m <= 0:
        raise ValueError("search steps must be positive")
    if settings.time_limit_s <= 0:
        raise ValueError("time_limit_s must be positive")
    if settings.priority not in {"balanced", "speed", "cost"}:
        raise ValueError("unsupported search priority")
    start = monotonic()
    checked = 0
    accepted: dict[tuple, ScenarioResult] = {}
    diagnostics: list[Stage1Issue] = []
    legacy_candidate_points = tuple(getattr(project, "_legacy_candidate_points", ()))
    search_project = replace(project, priority=settings.priority)
    search_project._defer_stage1_logistics = bool(
        legacy_candidate_points or not project.site.unloading_zone
    )
    operations = expand_stage1_operations(search_project)
    passport_dimensions = {
        item.id: (item.tower_width_m, item.jib_structural_height_m)
        for item in catalog.verified
    }

    def elapsed() -> float:
        return max(0.0, monotonic() - start)

    def emit(phase: str, current_elapsed: float) -> None:
        if progress is not None:
            progress(SearchProgress(phase, checked, len(accepted), current_elapsed))

    def stop_status(current_elapsed: float) -> SearchStatus | None:
        if cancelled is not None and cancelled():
            return SearchStatus.CANCELLED
        if current_elapsed >= settings.time_limit_s:
            return SearchStatus.TIME_LIMITED
        return None

    def consume(batch: Sequence[ScenarioResult], phase: str) -> SearchStatus | None:
        nonlocal checked
        if not batch:
            current = elapsed()
            stopped = stop_status(current)
            emit(stopped.value.lower() if stopped else phase, current)
            return stopped
        for candidate in batch:
            current = elapsed()
            stopped = stop_status(current)
            if stopped is not None:
                emit(stopped.value.lower(), current)
                return stopped
            checked += 1
            object_ref = f"candidate[{checked}]"
            if candidate.status not in {"PASS", "PASS_WITH_CONDITIONS"}:
                diagnostics.extend(_candidate_diagnostics(candidate, object_ref))
                emit(phase, current)
                continue
            if len(candidate.placements) not in allowed_crane_counts:
                diagnostics.append(Stage1Issue(
                    "SEARCH_GEOMETRY",
                    "Candidate crane count is outside the active search phase",
                    object_ref,
                ))
                emit(phase, current)
                continue
            if not _passport_jibs_match(candidate, catalog, settings.jib_step_m):
                diagnostics.append(Stage1Issue(
                    "SEARCH_GEOMETRY", "Jib length is outside the verified passport series", object_ref,
                ))
                emit(phase, current)
                continue
            candidate = _with_fixed_assignments(search_project, candidate, settings.fixed_assignments)
            if candidate is None:
                diagnostics.append(Stage1Issue(
                    "SEARCH_ASSIGNMENT", "Fixed operation assignment is not feasible", object_ref,
                ))
                emit(phase, current)
                continue
            candidate = recalculate_operation_metrics(
                search_project, candidate, {item.id: item for item in catalog.optimizer},
            )
            verification = verify_candidate(search_project, candidate, operations, catalog)
            readiness = classify_stage1_readiness(verification)
            report = getattr(getattr(verification, "engine_result", None), "verification", None)
            technically_feasible = readiness.technical_feasible or (
                report is None and bool(getattr(verification, "release_allowed", False))
            )
            if technically_feasible:
                messages = tuple(str(item) for item in getattr(verification, "messages", ()) if str(item).strip())
                warnings = tuple(dict.fromkeys((*candidate.warnings, *messages)))
                candidate = replace(
                    candidate,
                    status=(
                        "PASS_WITH_CONDITIONS"
                        if report is not None and (not readiness.evidence_ok or warnings)
                        else candidate.status
                    ),
                    warnings=list(warnings),
                    stage1_release_verified=True,
                )
                accepted.setdefault(_candidate_key(candidate), candidate)
            else:
                diagnostics.extend(_candidate_diagnostics(
                    candidate, object_ref, getattr(verification, "messages", ()),
                ))
            emit(phase, current)
        return None

    if legacy_candidate_points:
        seed_kwargs = dict(
            max_variants=64, step_m=settings.local_step_m,
            candidate_points=legacy_candidate_points, passport_dimensions=passport_dimensions,
            checkpoint=lambda: stop_status(elapsed()) is not None,
            progress=lambda phase, _count: emit(f"legacy-{phase}", elapsed()),
        )
        if allowed_crane_counts != (1, 2):
            seed_kwargs["allowed_crane_counts"] = allowed_crane_counts
        stopped = consume(
            _run_optimizer_batch(search_project, catalog.optimizer, **seed_kwargs),
            "legacy",
        )
        if stopped is not None:
            return SearchOutcome(
                stopped, tuple(sorted(accepted.values(), key=_candidate_key)), checked, elapsed(),
                tuple(dict.fromkeys(diagnostics)),
            )

    if not accepted:
        global_base = checked
        def global_progress(phase: str, local_checked: int) -> None:
            nonlocal checked
            checked = max(checked, global_base + local_checked)
            emit(f"global-{phase}", elapsed())
        global_kwargs = dict(
            max_variants=64, step_m=settings.grid_step_m,
            candidate_points=None, passport_dimensions=passport_dimensions,
            checkpoint=lambda: stop_status(elapsed()) is not None,
            progress=global_progress,
        )
        if allowed_crane_counts != (1, 2):
            global_kwargs["allowed_crane_counts"] = allowed_crane_counts
        global_batch = _run_optimizer_batch(search_project, catalog.optimizer, **global_kwargs)
        stopped = consume(global_batch, "global")
        if stopped is not None:
            return SearchOutcome(
                stopped, tuple(sorted(accepted.values(), key=_candidate_key)), checked, elapsed(),
                tuple(dict.fromkeys(diagnostics)),
            )

    points = _local_points(tuple(accepted.values()), settings.grid_step_m, settings.local_step_m)
    if points:
        local_base = checked
        def local_progress(phase: str, local_checked: int) -> None:
            nonlocal checked
            checked = max(checked, local_base + local_checked)
            emit(f"local-{phase}", elapsed())
        local_kwargs = dict(
            max_variants=64, step_m=settings.local_step_m,
            candidate_points=points, passport_dimensions=passport_dimensions,
            checkpoint=lambda: stop_status(elapsed()) is not None,
            progress=local_progress,
        )
        if allowed_crane_counts != (1, 2):
            local_kwargs["allowed_crane_counts"] = allowed_crane_counts
        local_batch = _run_optimizer_batch(search_project, catalog.optimizer, **local_kwargs)
        stopped = consume(local_batch, "local")
        if stopped is not None:
            return SearchOutcome(
                stopped, tuple(sorted(accepted.values(), key=_candidate_key)), checked, elapsed(),
                tuple(dict.fromkeys(diagnostics)),
            )
    current = elapsed()
    status = SearchStatus.COMPLETE if accepted else SearchStatus.NO_FEASIBLE
    emit("complete", current)
    return SearchOutcome(
        status, tuple(sorted(accepted.values(), key=_candidate_key)), checked, current,
        tuple(dict.fromkeys(diagnostics)),
    )


def search_candidates(project: ProjectInput, catalog: CatalogBundle, settings: CalculationSettings,
                      *, progress: Callable[[SearchProgress], None] | None = None,
                      cancelled: Callable[[], bool] | None = None) -> SearchOutcome:
    """Search a fixed legacy project or phase standard-area proposals one crane first."""
    if project.calculation_input_mode is not CalculationInputMode.STANDARD_AREA:
        return _search_fixed_unloading(
            project, catalog, settings, allowed_crane_counts=(1, 2),
            progress=progress, cancelled=cancelled,
        )

    proposals = resolve_unloading_sources(project)
    if not proposals:
        return SearchOutcome(
            SearchStatus.NO_FEASIBLE, (), 0, 0.0,
            (Stage1Issue(
                "UNLOAD_ZONE_REQUIRED",
                "No usable unloading-zone proposal is available",
                "site.unloading_proposals",
            ),),
        )

    started = monotonic()
    deadline = started + settings.time_limit_s
    collected: dict[tuple, ScenarioResult] = {}
    issues: list[Stage1Issue] = []
    checked = 0

    def run_phase(counts: tuple[int, ...]) -> SearchStatus | None:
        nonlocal checked
        for proposal in proposals:
            if cancelled is not None and cancelled():
                return SearchStatus.CANCELLED
            remaining = deadline - monotonic()
            if remaining <= 0:
                return SearchStatus.TIME_LIMITED
            materialized = deepcopy(project)
            materialized.site.unloading_zone = list(proposal.working_polygon)
            outcome = _search_fixed_unloading(
                materialized,
                catalog,
                replace(settings, time_limit_s=max(remaining, 1e-6)),
                allowed_crane_counts=counts,
                progress=progress,
                cancelled=cancelled,
            )
            checked += outcome.checked
            issues.extend(outcome.issues)
            for candidate in outcome.candidates:
                tagged = replace(
                    candidate,
                    unloading_proposal_ids=[proposal.id],
                    operation_source_zone_ids={
                        operation_id: proposal.id
                        for operation_id in candidate.operation_assignment_slots
                    },
                )
                linked_key = (_candidate_key(tagged), tuple(tagged.unloading_proposal_ids))
                collected.setdefault(linked_key, tagged)
            if outcome.status in {SearchStatus.CANCELLED, SearchStatus.TIME_LIMITED}:
                return outcome.status
        return None

    stopped = run_phase((1,))
    if stopped is None and not collected:
        stopped = run_phase((2,))
    elapsed = max(0.0, monotonic() - started)
    status = stopped or (SearchStatus.COMPLETE if collected else SearchStatus.NO_FEASIBLE)
    return SearchOutcome(
        status,
        tuple(sorted(collected.values(), key=_candidate_key)),
        checked,
        elapsed,
        tuple(dict.fromkeys(issues)),
    )


def expand_stage1_operations(project: ProjectInput) -> tuple[OperationRequest, ...]:
    unloading_source = (
        LiftEndpoint(*polygon_centroid(project.site.unloading_zone), 0.0)
        if project.site.unloading_zone
        else None
    )
    requests = []
    for point_index, point in enumerate(project.work_points):
        for load_index in point.assigned_load_indices():
            if not 0 <= load_index < len(project.loads) or not project.loads[load_index].active:
                continue
            load = project.loads[load_index]
            # Without Stage 2 logistics, use the destination only as a
            # transient verification anchor. It is never written back to the
            # project and its ASSUMPTION evidence keeps the missing source
            # visible as a release condition.
            source = unloading_source or LiftEndpoint(point.x, point.y, point.level_m)
            source_locator = (
                SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'unloading zone')
                if unloading_source is not None
                else SourceLocator(
                    SourceKind.ASSUMPTION,
                    '',
                    '',
                    note='Stage 1 destination anchor; unloading source is not assigned',
                )
            )
            requests.append(OperationRequest(
                f'W{point_index + 1}-L{load_index + 1}-unloading', 'MAIN_STAGE',
                f'LOAD-L{load_index + 1}', source,
                LiftEndpoint(point.x, point.y, point.level_m), load.lifts,
                source_locator,
            ))
    return tuple(requests)


def _attach_standard_area_verification(
    project: ProjectInput,
    scenario: ScenarioResult,
    catalog: CatalogBundle,
    result: ScenarioVerificationV21,
) -> ScenarioVerificationV21:
    if (
        project.calculation_input_mode is not CalculationInputMode.STANDARD_AREA
        or not project.standard_area_case.enabled
        or result.engine_result is None
        or result.engine_result.verification is None
        or result.protocol is None
    ):
        return result
    requirement = build_standard_area_requirement(project)
    capacity = verify_capacity_coverage(requirement, scenario, catalog.optimizer)
    sources = (
        (polygon_centroid(project.site.unloading_zone),)
        if project.site.unloading_zone
        else ()
    )
    service = verify_service_region_coverage(
        project, requirement, scenario, capacity, sources
    )
    check = continuous_service_region_check(service)
    prior = result.engine_result.verification
    if not check.passed:
        status = VerificationStatus.INVALID
    elif check.review_required and prior.status is not VerificationStatus.INVALID:
        status = VerificationStatus.EXPERT_REVIEW_REQUIRED
    else:
        status = prior.status
    report = VerificationReport(status, prior.checks + (check,))
    protocol = build_protocol(
        result.protocol.project,
        result.protocol.catalog,
        result.protocol.placement_evaluations,
        result.protocol.solution,
        report,
        run_id=result.protocol.run_id,
        created_at=result.protocol.created_at,
        duration_seconds=result.protocol.duration_seconds,
        algorithm_version=result.protocol.algorithm_version,
    )
    engine = replace(
        result.engine_result,
        accepted_solution=(
            result.engine_result.accepted_solution if check.passed else None
        ),
        verification=report,
        protocol=protocol,
    )
    messages = result.messages
    if not check.passed:
        messages += (f"CONTINUOUS_SERVICE_REGION: {check.measured_value}",)
    return replace(
        result,
        status=result.status if check.passed else IntegrationStatus.REJECTED,
        release_allowed=result.release_allowed and check.passed,
        messages=messages,
        engine_result=engine,
        protocol=protocol,
    )


def verify_candidate(project: ProjectInput, scenario: ScenarioResult,
                     operations: Sequence[OperationRequest], catalog: CatalogBundle) -> ScenarioVerificationV21:
    for request in operations:
        match = re.fullmatch(r"W([1-9]\d*)-L([1-9]\d*)-(.+)", request.request_id)
        valid = bool(match)
        if match:
            point_index, load_index = int(match.group(1)) - 1, int(match.group(2)) - 1
            valid = (match.group(3) == "unloading" and point_index < len(project.work_points) and load_index < len(project.loads)
                     and load_index in project.work_points[point_index].assigned_load_indices()
                     and project.loads[load_index].active and request.load_template_id == f"LOAD-L{load_index + 1}"
                     and request.stage_id == "MAIN_STAGE" and not request.load_overrides
                     and request.destination == LiftEndpoint(project.work_points[point_index].x, project.work_points[point_index].y, project.work_points[point_index].level_m)
                     and request.count == project.loads[load_index].lifts)
        if not valid:
            return ScenarioVerificationV21(0, IntegrationStatus.REJECTED, False,
                                           (f"OPERATION_IDENTITY_MISMATCH: {request.request_id}",), None, None)
    if any(placement.tie_in_levels_m or placement.tie_in_stage_sections for placement in scenario.placements):
        serialized_tie_values = [coordinate for point in project.site.building for coordinate in point]
        serialized_tie_values.extend(config.max_free_standing_hook_height_m for config in catalog.verified)
        for placement in scenario.placements:
            serialized_tie_values.extend((placement.x, placement.y, placement.accepted_crane_height_m,
                                          placement.max_free_standing_height_m, *placement.tie_in_levels_m,
                                          *placement.tie_in_stage_sections))
            if placement.jib_level_m is not None:
                serialized_tie_values.append(placement.jib_level_m)
        bad = next((value for value in serialized_tie_values if not isfinite(value)), None)
        if bad is not None:
            return ScenarioVerificationV21(0, IntegrationStatus.REJECTED, False,
                                           (f"TIE_PLAN_INVALID: non-finite tie input: {bad}",), None, None)
    result = verify_scenario_v21(project, scenario, catalog.verified, scenario_index=0,
                                 run_id='STAGE1', created_at='1970-01-01T00:00:00Z',
                                 operations=operations, normative_sources=catalog.normative_sources)
    issues = []
    route_evidence = {}
    if result.protocol is not None and result.protocol.solution is not None:
        routed = {(route.operation_id, route.placement_id) for route in result.protocol.solution.operation_routes if len(route.waypoints) >= 2}
        for stage in result.protocol.solution.stages:
            for assignment in stage.assignments:
                if (assignment.operation_id, assignment.placement_id) not in routed:
                    message = f"STAGE1_ROUTE_REQUIRED: operation {assignment.operation_id}, crane {assignment.placement_id}"
                    operation = next(item for item in result.protocol.project.operations if item.id == assignment.operation_id)
                    route_evidence[message] = (assignment.operation_id, assignment.placement_id, operation.sources + operation.load.sources)
                    issues.append((0, message))
    if not catalog.normative_sources or any(not _source_complete(source, SourceKind.NORMATIVE) for source in catalog.normative_sources):
        issues.append((0, 'RULE_SOURCE_UNVERIFIED: complete normative evidence required'))
    validations = []
    for index, placement in enumerate(scenario.placements, start=1):
        if not placement.tie_in_levels_m and not placement.tie_in_stage_sections:
            continue
        config = next((item for item in catalog.optimizer if item.id == placement.crane_id), None)
        if config is None:
            issues.append((index, f'TIE_PLAN_CATALOG_REQUIRED: crane {index}: optimizer configuration missing'))
            continue
        try:
            finite_values = (project.pit_bottom_m, project.parapet_m, project.floors, project.tie_length_m,
                             project.tie_angle_deg, placement.x, placement.y, placement.required_hook_height_m,
                             placement.accepted_crane_height_m, config.max_free_standing_hook_height_m,
                             *placement.tie_in_levels_m, *placement.tie_in_stage_sections,
                             *(coordinate for point in project.section_building_contour for coordinate in point))
            if placement.jib_level_m is not None:
                finite_values += (placement.jib_level_m,)
            bad = next((value for value in finite_values if not isfinite(value)), None)
            if bad is not None:
                raise ValueError(f"non-finite tie input: {bad}")
            required = max(placement.required_hook_height_m,
                           (placement.jib_level_m or 0.0) if len(scenario.placements) > 1 else 0.0)
            plan = calculate_tie_in_plan(
                required, config.max_free_standing_hook_height_m,
                project.parapet_m - project.pit_bottom_m, project.floors,
                project.tie_length_m, project.tie_angle_deg,
                distance_to_polygon((placement.x, placement.y), project.site.building),
                project.section_building_contour, project.tie_ins_possible,
            )
            derived = (plan.required_height_m, plan.free_standing_height_m, plan.accepted_height_m,
                       plan.required_tie_length_m, *(stage.level_m for stage in plan.stages),
                       *(stage.accepted_height_m for stage in plan.stages))
            bad_derived = next((value for value in derived if not isfinite(value)), None)
            if bad_derived is not None:
                raise ValueError(f"non-finite tie result: {bad_derived}")
        except (ValueError, OverflowError) as exc:
            issues.append((index, f'TIE_PLAN_INVALID: crane {index}: {exc}'))
            continue
        actual_levels = tuple(placement.tie_in_levels_m)
        expected_levels = tuple(stage.level_m for stage in plan.stages)
        matches = (abs(placement.accepted_crane_height_m - plan.accepted_height_m) <= 1e-6
                   and len(actual_levels) == len(expected_levels)
                   and all(abs(actual - expected) <= 1e-6 for actual, expected in zip(actual_levels, expected_levels))
                   and tuple(placement.tie_in_stage_sections) == tuple(stage.sections_this_stage for stage in plan.stages)
                   and placement.tie_geometry_ok == plan.geometry_ok)
        if matches and plan.geometry_ok and not plan.reasons:
            validations.append((index, placement, plan, config))
        if not matches or not plan.geometry_ok or plan.reasons:
            issues.append((index, f'TIE_PLAN_MISMATCH: crane {index}: expected height {plan.accepted_height_m:g} m, '
                           f'levels {expected_levels}, sections {tuple(stage.sections_this_stage for stage in plan.stages)}; '
                           f'geometry_ok={plan.geometry_ok}; reasons={tuple(plan.reasons)}'))
    if issues or validations:
        status = (IntegrationStatus.REJECTED if result.status == IntegrationStatus.REJECTED else IntegrationStatus.EXPERT_REVIEW_REQUIRED) if issues else result.status
        engine = result.engine_result
        protocol = result.protocol
        if engine is not None and engine.verification is not None and protocol is not None:
            source = SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'tie geometry and schedule')
            checks = tuple(VerificationCheck(
                message.split(':', 1)[0], False, message,
                'complete normative evidence' if message.startswith('RULE_SOURCE_UNVERIFIED') else ('explicit operation route' if message.startswith('STAGE1_ROUTE_REQUIRED') else 'verified tie plan'),
                '', route_evidence[message][0] if message in route_evidence else None,
                route_evidence[message][1] if message in route_evidence else (f'SCENARIO-1-CRANE-{index}' if index else None),
                catalog.normative_sources if message.startswith('RULE_SOURCE_UNVERIFIED') else (route_evidence[message][2] if message in route_evidence else (source,)) + tuple(config.source for config in protocol.catalog),
                review_required=True,
            ) for index, message in issues)
            valid_checks = tuple(VerificationCheck(
                'TIE_PLAN_VERIFIED', True,
                f'height={placement.accepted_crane_height_m}; levels={tuple(placement.tie_in_levels_m)}; sections={tuple(placement.tie_in_stage_sections)}',
                f'height={plan.accepted_height_m}; levels={tuple(stage.level_m for stage in plan.stages)}; sections={tuple(stage.sections_this_stage for stage in plan.stages)}',
                '', None, f'SCENARIO-1-CRANE-{index}',
                (SourceLocator(SourceKind.PROJECT, project.name or 'PROJECT', 'tie geometry and schedule',
                               note=f'building_height={project.parapet_m - project.pit_bottom_m}; floors={project.floors}; tie_length={project.tie_length_m}; tie_angle={project.tie_angle_deg}; distance={distance_to_polygon((placement.x, placement.y), project.site.building)}; contour={project.section_building_contour}; permitted={project.tie_ins_possible}'),) + tuple(item.source for item in protocol.catalog),
            ) for index, placement, plan, config in validations)
            verified_status = ((VerificationStatus.INVALID if engine.verification.status == VerificationStatus.INVALID
                               else VerificationStatus.EXPERT_REVIEW_REQUIRED) if issues else engine.verification.status)
            report = VerificationReport(verified_status, engine.verification.checks + checks + valid_checks)
            protocol = build_protocol(protocol.project, protocol.catalog, protocol.placement_evaluations,
                                      protocol.solution, report, run_id=protocol.run_id,
                                      created_at=protocol.created_at, duration_seconds=protocol.duration_seconds,
                                      algorithm_version=protocol.algorithm_version)
            engine = replace(engine, accepted_solution=None if issues else engine.accepted_solution, verification=report, protocol=protocol)
        updated = replace(
            result,
            status=status,
            release_allowed=False if issues else result.release_allowed,
            messages=result.messages + tuple(message for _, message in issues),
            engine_result=engine,
            protocol=protocol,
        )
        return _attach_standard_area_verification(project, scenario, catalog, updated)
    return _attach_standard_area_verification(project, scenario, catalog, result)
