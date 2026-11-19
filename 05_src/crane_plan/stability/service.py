"""Interval stability analysis using only the public Stage 1 verifier."""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
import json
from typing import Callable, Iterable

from ..calculation_models import CatalogBundle
from ..calculation_package import stage1_engineering_sha256
from ..models import ProjectInput, ScenarioResult
from ..stage1_verification import verify_stage1_candidate
from .domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityLimit,
    StabilityParameter,
    StabilitySettings,
    StabilityTolerance,
    VariantStabilityResult,
)
from .perturbations import build_perturbed_cases


@dataclass(frozen=True)
class StabilityEvaluation:
    passed: bool
    critical_code: str = ""
    critical_operation_id: str = ""
    critical_crane_id: str = ""
    measured_value: float | None = None
    limit_value: float | None = None
    unit: str = ""
    indeterminate: bool = False
    message: str = ""


@dataclass(frozen=True)
class StabilityProgress:
    variant_id: str
    parameter: StabilityParameter
    completed_checks: int
    total_estimate: int
    message: str


class _AnalysisCancelled(Exception):
    pass


def _empty_limit(
    parameter: StabilityParameter,
    evaluation: StabilityEvaluation,
    *,
    evaluation_count: int,
) -> StabilityLimit:
    return StabilityLimit(
        parameter, None, None, None, None, None, evaluation.unit, False,
        evaluation.critical_code, evaluation.critical_operation_id,
        evaluation.critical_crane_id, evaluation.measured_value,
        evaluation.limit_value, evaluation_count,
    )


def find_stability_limit(
    evaluate: Callable[[float], StabilityEvaluation],
    parameter: StabilityParameter,
    settings: StabilitySettings,
) -> StabilityLimit:
    """Find a reproducible pass/fail interval and reject non-monotone evidence."""
    parameter = StabilityParameter(parameter)
    observations: dict[float, StabilityEvaluation] = {}

    def at(alpha: float) -> StabilityEvaluation:
        key = round(float(alpha), 12)
        if key not in observations:
            observations[key] = evaluate(key)
        return observations[key]

    nominal = at(0.0)
    if nominal.indeterminate:
        return _empty_limit(parameter, nominal, evaluation_count=len(observations))
    if not nominal.passed:
        return StabilityLimit(
            parameter, None, 0.0, 0.0, None, 0.0, nominal.unit, False,
            nominal.critical_code, nominal.critical_operation_id,
            nominal.critical_crane_id, nominal.measured_value,
            nominal.limit_value, len(observations),
        )

    maximum = at(settings.alpha_max)
    audit_alpha = min(1.0, settings.alpha_max / 2.0)
    if 0.0 < audit_alpha < settings.alpha_max:
        at(audit_alpha)

    def non_monotone() -> bool:
        failed_seen = False
        for _, observation in sorted(observations.items()):
            if observation.indeterminate:
                return True
            if not observation.passed:
                failed_seen = True
            elif failed_seen:
                return True
        return False

    if non_monotone():
        return _empty_limit(
            parameter,
            StabilityEvaluation(False, "NON_MONOTONE", indeterminate=True),
            evaluation_count=len(observations),
        )
    indeterminate = next((item for item in observations.values() if item.indeterminate), None)
    if indeterminate is not None:
        return _empty_limit(parameter, indeterminate, evaluation_count=len(observations))
    if maximum.passed:
        return StabilityLimit(
            parameter, settings.alpha_max, None, None,
            settings.alpha_max, None, maximum.unit, True,
            "", "", "", maximum.measured_value, maximum.limit_value,
            len(observations),
        )

    passing = max(alpha for alpha, item in observations.items() if item.passed)
    failing = min(alpha for alpha, item in observations.items() if not item.passed)
    iterations = 0
    while failing - passing > settings.alpha_tolerance and iterations < settings.max_iterations:
        midpoint = (passing + failing) / 2.0
        observation = at(midpoint)
        iterations += 1
        if observation.indeterminate:
            return _empty_limit(parameter, observation, evaluation_count=len(observations))
        if observation.passed:
            passing = midpoint
        else:
            failing = midpoint
        if non_monotone():
            return _empty_limit(
                parameter,
                StabilityEvaluation(False, "NON_MONOTONE", indeterminate=True),
                evaluation_count=len(observations),
            )
    failure = observations[round(failing, 12)]
    return StabilityLimit(
        parameter, passing, failing, failing - passing,
        passing, failing, failure.unit, False,
        failure.critical_code, failure.critical_operation_id,
        failure.critical_crane_id, failure.measured_value,
        failure.limit_value, len(observations),
    )


def _technical_scenario(scenario: ScenarioResult) -> dict[str, object]:
    value = scenario.to_dict()
    for key in (
        "suggested_logistics_zones", "unloading_proposal_ids",
        "operation_source_zone_ids", "routes", "route_failures",
    ):
        value.pop(key, None)
    return value


def _case_key(project: ProjectInput, scenario: ScenarioResult, catalog_digest: str) -> str:
    payload = {
        "project": stage1_engineering_sha256(project, catalog_digest),
        "scenario": _technical_scenario(scenario),
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _input_sha256(
    project: ProjectInput,
    scenario: ScenarioResult,
    catalog: CatalogBundle,
    settings: StabilitySettings,
) -> str:
    payload = {
        "case": _case_key(project, scenario, catalog.digest),
        "settings": settings.to_dict(),
    }
    return sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")).hexdigest()


def _failed_evaluation(verification) -> StabilityEvaluation:
    failed = next((check for check in verification.checks if not check.passed), None)
    if failed is None:
        return StabilityEvaluation(False, "TECHNICAL_INVALID")
    measured = failed.measured_value if isinstance(failed.measured_value, (int, float)) else None
    limit = failed.limit if isinstance(failed.limit, (int, float)) else None
    return StabilityEvaluation(
        False, str(failed.code), failed.operation_id or "", failed.crane_id or "",
        measured, limit, failed.units,
    )


def _with_absolute(limit: StabilityLimit, tolerance: StabilityTolerance) -> StabilityLimit:
    return replace(
        limit,
        absolute_last_pass=(
            tolerance.value * limit.last_pass_alpha
            if limit.last_pass_alpha is not None else None
        ),
        absolute_first_fail=(
            tolerance.value * limit.first_fail_alpha
            if limit.first_fail_alpha is not None else None
        ),
        unit=tolerance.unit,
    )


def _result_hash(result: VariantStabilityResult) -> str:
    payload = result.to_dict()
    payload["result_sha256"] = ""
    return sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")).hexdigest()


def _make_result(
    variant_id: str,
    status: AnalysisStatus,
    guarantee: GuaranteeLevel,
    joint: StabilityLimit | None,
    limits: tuple[StabilityLimit, ...],
    messages: tuple[str, ...],
    input_sha256: str,
) -> VariantStabilityResult:
    result = VariantStabilityResult(
        variant_id, status, guarantee, joint, limits, messages, input_sha256, "",
    )
    return replace(result, result_sha256=_result_hash(result))


def analyse_variant_stability(
    project: ProjectInput,
    scenario: ScenarioResult,
    catalog: CatalogBundle,
    settings: StabilitySettings,
    *,
    variant_id: str,
    cancelled: Callable[[], bool] | None = None,
    progress: Callable[[StabilityProgress], None] | None = None,
) -> VariantStabilityResult:
    """Analyse one immutable variant; never invoke search or mutate caller data."""
    input_hash = _input_sha256(project, scenario, catalog, settings)
    if not settings.active_tolerances:
        return _make_result(
            variant_id, AnalysisStatus.BLOCKED, GuaranteeLevel.NOT_AVAILABLE,
            None, (), ("Не выбраны параметры анализа.",), input_hash,
        )
    cache: dict[str, StabilityEvaluation] = {}
    completed = 0
    total_estimate = len(settings.active_tolerances) * (settings.max_iterations + 3) * 8

    def stopped() -> bool:
        return bool(cancelled and cancelled())

    limits: list[StabilityLimit] = []
    try:
        for tolerance in settings.active_tolerances:
            def evaluate(alpha: float, current=tolerance) -> StabilityEvaluation:
                nonlocal completed
                if stopped():
                    raise _AnalysisCancelled
                cases = build_perturbed_cases(project, scenario, (current,), alpha)
                if not cases:
                    return StabilityEvaluation(
                        False, "PERTURBATION_NOT_AVAILABLE", indeterminate=True,
                    )
                for case in cases:
                    if case.issue_code:
                        return StabilityEvaluation(
                            False, case.issue_code, indeterminate=True,
                            message="Возмущённая геометрия требует дополнительного исследования.",
                        )
                    if stopped():
                        raise _AnalysisCancelled
                    key = _case_key(case.project, case.scenario, catalog.digest)
                    if key not in cache:
                        verification = verify_stage1_candidate(case.project, case.scenario, catalog)
                        cache[key] = (
                            StabilityEvaluation(True)
                            if verification.technical_feasible
                            else _failed_evaluation(verification)
                        )
                        completed += 1
                        if progress is not None:
                            progress(StabilityProgress(
                                variant_id, current.parameter, completed, total_estimate,
                                f"Проверен параметр {current.parameter.value}, α={alpha:.4f}",
                            ))
                    if not cache[key].passed:
                        return cache[key]
                return StabilityEvaluation(True)

            limit = find_stability_limit(evaluate, tolerance.parameter, settings)
            limits.append(_with_absolute(limit, tolerance))
    except _AnalysisCancelled:
        return _make_result(
            variant_id, AnalysisStatus.CANCELLED, GuaranteeLevel.NOT_AVAILABLE,
            None, tuple(limits), ("Анализ безопасно остановлен.",), input_hash,
        )

    if any(item.critical_code in {"NON_MONOTONE", "PERTURBATION_GEOMETRY_INVALID", "PERTURBATION_NOT_AVAILABLE"}
           or item.critical_code.startswith("PAIR_") for item in limits):
        status = AnalysisStatus.INDETERMINATE
        guarantee = GuaranteeLevel.NOT_AVAILABLE
        messages = ("Требуется дополнительное исследование; численный запас не публикуется.",)
        joint = None
    elif any(item.first_fail_alpha == 0.0 and item.last_pass_alpha is None for item in limits):
        status = AnalysisStatus.BLOCKED
        guarantee = GuaranteeLevel.NOT_AVAILABLE
        messages = ("Номинальный вариант не прошёл обязательную техническую проверку.",)
        joint = None
    else:
        status = AnalysisStatus.COMPLETE
        directional = (
            len(scenario.placements) == 2
            or any(item.parameter in {
                StabilityParameter.AXIS_POSITION,
                StabilityParameter.PLAN_SCALE,
                StabilityParameter.PAIR_RELATIVE_POSITION,
                StabilityParameter.PAIR_VERTICAL_SEPARATION,
            } for item in limits)
        )
        guarantee = (
            GuaranteeLevel.SCENARIO_EVALUATED
            if directional else GuaranteeLevel.CONSERVATIVE_INTERVAL
        )
        messages = ()
        joint = min(
            limits,
            key=lambda item: (
                item.first_fail_alpha
                if item.first_fail_alpha is not None else float("inf"),
                item.last_pass_alpha
                if item.last_pass_alpha is not None else float("inf"),
            ),
        )
    return _make_result(
        variant_id, status, guarantee, joint, tuple(limits), messages, input_hash,
    )


def analyse_variants_stability(
    project: ProjectInput,
    variants: Iterable,
    catalog: CatalogBundle,
    settings: StabilitySettings,
    *,
    cancelled: Callable[[], bool] | None = None,
    progress: Callable[[StabilityProgress], None] | None = None,
) -> tuple[VariantStabilityResult, ...]:
    """Analyse every displayed variant while isolating per-variant failures."""
    results = []
    for item in variants:
        variant_id = str(item.candidate_id)
        try:
            results.append(analyse_variant_stability(
                project, item.candidate, catalog, settings,
                variant_id=variant_id, cancelled=cancelled, progress=progress,
            ))
        except Exception as exc:  # isolation is part of the public batch contract
            input_hash = _input_sha256(project, item.candidate, catalog, settings)
            results.append(_make_result(
                variant_id, AnalysisStatus.ERROR, GuaranteeLevel.NOT_AVAILABLE,
                None, (), (f"Ошибка анализа варианта: {exc}",), input_hash,
            ))
    return tuple(results)

