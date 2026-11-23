"""Public logistics-neutral verification boundary for Stage 1."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace

from .calculation_models import CatalogBundle
from .engine.integration import IntegrationStatus, ScenarioVerificationV21
from .engine.protocol import sha256_hex
from .engine.verification import VerificationCheck, VerificationReport, VerificationStatus
from .models import ProjectInput, ScenarioResult
from .stage1_search import (
    expand_stage1_operations,
    is_deferred_stage1_check,
    verify_candidate,
)


@dataclass(frozen=True)
class Stage1TechnicalVerification:
    raw_verification: ScenarioVerificationV21
    checks: tuple[VerificationCheck, ...]
    technical_feasible: bool
    deferred_codes: tuple[str, ...]
    messages: tuple[str, ...]


def normalized_stage1_release_verification(
    result: Stage1TechnicalVerification,
) -> ScenarioVerificationV21:
    """Return canonical release evidence with registered Stage 2 checks deferred."""
    raw = result.raw_verification
    if not result.technical_feasible:
        return raw
    engine = getattr(raw, "engine_result", None)
    protocol = getattr(raw, "protocol", None)
    if engine is None or protocol is None:
        return raw
    conditional = any(check.conditional or check.review_required for check in result.checks)
    report = VerificationReport(
        VerificationStatus.VALID_WITH_CONDITIONS if conditional else VerificationStatus.VALID,
        result.checks,
    )
    result_sha256 = sha256_hex({
        "placement_evaluations": protocol.placement_evaluations,
        "solution": protocol.solution,
        "verification": report,
    })
    normalized_protocol = replace(
        protocol,
        verification=report,
        result_sha256=result_sha256,
    )
    normalized_engine = replace(
        engine,
        accepted_solution=protocol.solution,
        verification=report,
        protocol=normalized_protocol,
    )
    return replace(
        raw,
        status=(
            IntegrationStatus.VERIFIED_WITH_CONDITIONS
            if conditional else IntegrationStatus.VERIFIED
        ),
        release_allowed=True,
        engine_result=normalized_engine,
        protocol=normalized_protocol,
    )


def _deferred_category(code: str) -> str:
    normalized = code.upper()
    if (
        "ROUTE" in normalized
        or "FEEDER" in normalized
        or normalized == "CONTINUOUS_SERVICE_REGION"
    ):
        return "STAGE2_LOGISTICS_REQUIRED"
    return "STAGE2_EVIDENCE_REQUIRED"


def verify_stage1_candidate(
    project: ProjectInput,
    scenario: ScenarioResult,
    catalog: CatalogBundle,
) -> Stage1TechnicalVerification:
    """Verify mandatory crane constraints and defer only registered Stage 2 checks."""
    technical_project = deepcopy(project)
    technical_project.site.unloading_zone = []
    technical_project.site.storage_zones = []
    technical_project.site.entrances = []
    technical_project.site.unloading_proposals = []
    raw = verify_candidate(
        technical_project,
        scenario,
        expand_stage1_operations(technical_project),
        catalog,
    )
    engine = getattr(raw, "engine_result", None)
    report = getattr(engine, "verification", None) if engine is not None else None
    if report is None:
        return Stage1TechnicalVerification(
            raw, (), False, (), tuple(getattr(raw, "messages", ()))
        )

    checks: list[VerificationCheck] = []
    deferred: set[str] = set()
    mandatory_failed = False
    for check in report.checks:
        code = str(check.code)
        if check.passed or not is_deferred_stage1_check(check):
            checks.append(check)
            if not check.passed:
                mandatory_failed = True
            continue
        deferred.add(code)
        checks.append(replace(
            check,
            code=f"{_deferred_category(code)}:{code}",
            passed=True,
            conditional=True,
            review_required=True,
        ))
    return Stage1TechnicalVerification(
        raw,
        tuple(checks),
        not mandatory_failed,
        tuple(sorted(deferred)),
        tuple(getattr(raw, "messages", ())),
    )
