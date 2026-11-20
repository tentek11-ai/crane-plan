"""Public logistics-neutral verification boundary for Stage 1."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace

from .calculation_models import CatalogBundle
from .engine.integration import ScenarioVerificationV21
from .engine.verification import VerificationCheck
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
