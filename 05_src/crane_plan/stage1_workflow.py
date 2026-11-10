"""GUI-free orchestration for Stage 1 calculation and acceptance."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
import shutil
from types import MappingProxyType
from typing import Callable, Mapping
from uuid import uuid4

from pypdf import PdfReader, PdfWriter

from .calculation_models import (
    CalculationPackage,
    CalculationSettings,
    CatalogBundle,
    RankedVariant,
    SearchOutcome,
    SearchProgress,
    Stage1Issue,
)
from .calculation_package import build_calculation_package, canonical_input_snapshot, package_status
from .engine.service import ENGINE_VERSION
from .engine.verification import VerificationCheck
from .models import ProjectInput
from .project_io import load_project_calculation_package, save_project_calculation_package
from .stage1_report import Stage1ReportMetadata, generate_stage1_report
from .stage1_search import expand_stage1_operations, search_candidates, verify_candidate
from .stage1_validation import validate_stage1_inputs
from .variant_ranking import rank_balanced, select_diverse


ALGORITHM_VERSION = f"stage1-workflow-1.0/{ENGINE_VERSION}"


@dataclass(frozen=True)
class WarningAcknowledgement:
    user_name: str
    comment: str
    warning_codes: tuple[str, ...]


@dataclass(frozen=True)
class CalculationRun:
    project: ProjectInput
    current_project: ProjectInput
    settings: CalculationSettings
    catalog_digest: str
    catalog_version: str
    algorithm_version: str
    input_snapshot: dict[str, object]
    issues: tuple[Stage1Issue, ...]
    issue_summary: tuple[str, ...]
    search: SearchOutcome | None
    ranked: tuple[RankedVariant, ...]
    variants: tuple[RankedVariant, ...]
    protocols: Mapping[str, tuple[VerificationCheck, ...]]
    warning_codes: Mapping[str, tuple[str, ...]]
    no_result_reason: str
    metadata: Stage1ReportMetadata | None


@dataclass(frozen=True)
class Stage2Gate:
    unlocked: bool
    status: str
    reason: str
    package_path: Path | None = None


def _catalog_version(catalog: CatalogBundle) -> str:
    values = sorted({
        f"{item.source.document_id}@{item.source.locator}"
        for item in catalog.verified
        if item.source.document_id.strip() and item.source.locator.strip()
    })
    return "; ".join(values) or "catalog-bundle-v1"


def _issue_summary(issues: tuple[Stage1Issue, ...]) -> tuple[str, ...]:
    grouped: dict[str, int] = {}
    examples: dict[str, str] = {}
    for issue in issues:
        grouped[issue.code] = grouped.get(issue.code, 0) + 1
        examples.setdefault(issue.code, issue.message)
    return tuple(
        f"{code} ({grouped[code]}): {examples[code]}"
        for code in sorted(grouped)[:5]
    )


def _verification_checks(project, candidate, catalog) -> tuple[VerificationCheck, ...]:
    verification = verify_candidate(project, candidate, expand_stage1_operations(project), catalog)
    report = verification.engine_result.verification if verification.engine_result else None
    return tuple(report.checks) if report is not None else ()


def _warning_codes(checks: tuple[VerificationCheck, ...]) -> tuple[str, ...]:
    return tuple(sorted({
        check.code for check in checks
        if check.passed and (check.conditional or check.review_required)
    }))


def _no_result_reason(search: SearchOutcome | None, count: int, issue_count: int = 0) -> str:
    if issue_count:
        return f"Расчёт не запущен: обнаружено инженерных проблем — {issue_count}."
    if search is None:
        return "Расчёт не запускался."
    if count == 0:
        return (
            f"Допустимые варианты не найдены после проверки {search.checked} кандидатов; "
            f"статус поиска {search.status.value}."
        )
    if count < 3:
        return f"Найдено {count} инженерно уникальных вариантов из 3."
    return ""


def run_stage1(
    project: ProjectInput,
    catalog: CatalogBundle,
    settings: CalculationSettings,
    *,
    progress: Callable[[SearchProgress], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> CalculationRun:
    """Validate, search, independently verify, rank and shortlist Stage 1 variants."""

    frozen_project = deepcopy(project)
    catalog_version = _catalog_version(catalog)
    issues = validate_stage1_inputs(frozen_project, catalog)
    if issues:
        return CalculationRun(
            frozen_project, project, settings, catalog.digest, catalog_version, ALGORITHM_VERSION,
            {}, issues, _issue_summary(issues), None, (), (),
            MappingProxyType({}), MappingProxyType({}),
            _no_result_reason(None, 0, len(issues)), None,
        )

    snapshot = canonical_input_snapshot(frozen_project, settings, catalog.digest)
    outcome = search_candidates(
        frozen_project, catalog, settings, progress=progress, cancelled=cancelled,
    )
    protocols: dict[str, tuple[VerificationCheck, ...]] = {}
    # Ranking assigns stable IDs. Re-verification here preserves the exact
    # protocol used for acceptance and report generation.
    ranked = rank_balanced(frozen_project, outcome.candidates, settings)
    for item in ranked:
        protocols[item.candidate_id] = _verification_checks(frozen_project, item.candidate, catalog)
    variants = select_diverse(ranked, limit=3, min_axis_shift_m=5.0, require_two_crane=True)
    warnings = {item.candidate_id: _warning_codes(protocols.get(item.candidate_id, ())) for item in variants}
    metadata = Stage1ReportMetadata.from_search_outcome(
        outcome,
        catalog_digest=catalog.digest,
        catalog_version=catalog_version,
        algorithm_version=ALGORITHM_VERSION,
    )
    result_explanation = _no_result_reason(outcome, len(variants))
    result_summary = (result_explanation,) if not variants and result_explanation else ()
    return CalculationRun(
        frozen_project, project, settings, catalog.digest, catalog_version, ALGORITHM_VERSION,
        snapshot, (), result_summary, outcome, ranked, variants,
        MappingProxyType(protocols), MappingProxyType(warnings),
        result_explanation, metadata,
    )


def _check_snapshot(check: VerificationCheck) -> dict[str, object]:
    sources = []
    for source in check.sources:
        digest = source.sha256.lower()
        if len(digest) == 64 and all(char in "0123456789abcdef" for char in digest):
            sources.append({
                "kind": source.kind.value,
                "document_id": source.document_id,
                "locator": source.locator,
                "note": source.note,
                "sha256": digest,
            })
    return {
        "code": check.code,
        "status": "PASS" if check.passed else "FAIL",
        "passed": check.passed,
        "measured_value": check.measured_value,
        "limit": check.limit,
        "units": check.units,
        "operation_id": check.operation_id,
        "crane_id": check.crane_id,
        "sources": sources,
        "conditional": check.conditional,
        "review_required": check.review_required,
    }


def _split_report(report: Path, staging: Path, expected_pages: int) -> dict[str, Path]:
    reader = PdfReader(str(report))
    if len(reader.pages) != expected_pages:
        expected = "три листа" if expected_pages == 3 else "два листа"
        raise ValueError(f"Расчётный PDF должен содержать {expected}")
    roles = ("plan", "section", "joint_work")
    result: dict[str, Path] = {}
    staging.mkdir(parents=True, exist_ok=False)
    for index, page in enumerate(reader.pages):
        writer = PdfWriter()
        writer.add_page(page)
        target = staging / f"{roles[index]}.pdf"
        with target.open("wb") as stream:
            writer.write(stream)
        result[roles[index]] = target
    return result


def _validate_acknowledgement(
    warnings: tuple[str, ...], acknowledgement: WarningAcknowledgement | None,
) -> dict[str, str]:
    if not warnings:
        if acknowledgement is not None and acknowledgement.warning_codes:
            raise ValueError("Подтверждение предупреждений не соответствует выбранному варианту")
        return {}
    if acknowledgement is None:
        raise ValueError("Экспертные предупреждения требуют подтверждения пользователя и комментария")
    if not acknowledgement.user_name.strip() or not acknowledgement.comment.strip():
        raise ValueError("Подтверждение предупреждений требует пользователя и комментария")
    if tuple(sorted(set(acknowledgement.warning_codes))) != warnings:
        raise ValueError("Подтверждение предупреждений должно точно соответствовать их кодам")
    return {
        "warning_user": acknowledgement.user_name.strip(),
        "warning_comment": acknowledgement.comment.strip(),
        "warning_codes": ",".join(warnings),
    }


def accept_stage1_variant(
    run: CalculationRun,
    variant_id: str,
    report_path: Path,
    project_dir: Path,
    warning_ack: WarningAcknowledgement | None = None,
) -> CalculationPackage:
    """Generate sheets, freeze the selected variant and persist an accepted package."""

    matches = [item for item in run.variants if item.candidate_id == variant_id]
    if len(matches) != 1:
        raise ValueError("Выбранный вариант отсутствует в текущем расчёте")
    selected = matches[0]
    if not selected.candidate.stage1_release_verified:
        raise ValueError("Вариант не прошёл независимую проверку")
    checks = tuple(run.protocols.get(variant_id, ()))
    if not checks:
        raise ValueError("Для варианта отсутствует протокол независимой проверки")
    if any(not check.passed for check in checks):
        raise ValueError("Критические ошибки проверки нельзя подтвердить комментарием")
    envelope = _validate_acknowledgement(run.warning_codes.get(variant_id, ()), warning_ack)
    frozen_snapshot = canonical_input_snapshot(run.project, run.settings, run.catalog_digest)
    current_snapshot = canonical_input_snapshot(run.current_project, run.settings, run.catalog_digest)
    if frozen_snapshot != run.input_snapshot or current_snapshot != run.input_snapshot:
        raise ValueError("Инженерные исходные данные изменены после расчёта")
    if run.metadata is None:
        raise ValueError("Метаданные расчётного запуска отсутствуют")

    project_dir = Path(project_dir)
    report_path = Path(report_path)
    project_dir.mkdir(parents=True, exist_ok=True)
    staging = project_dir / "calculation" / f".stage1-{uuid4().hex}"
    try:
        generated = generate_stage1_report(
            report_path, run.project, selected, checks, metadata=run.metadata,
        )
        expected_pages = 3 if len(selected.candidate.placements) == 2 else 2
        sheet_files = _split_report(Path(generated), staging, expected_pages)
        package = build_calculation_package(
            run.input_snapshot, run.variants, variant_id,
            tuple(_check_snapshot(check) for check in checks),
            sheet_files, run.algorithm_version,
        )
        package = replace(package, envelope=envelope)
        save_project_calculation_package(project_dir, package)
        return load_project_calculation_package(project_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def stage2_gate(
    project_dir: Path,
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
    algorithm_version: str,
) -> Stage2Gate:
    package_path = Path(project_dir) / "calculation" / "accepted-package.json"
    if not package_path.is_file():
        return Stage2Gate(False, "MISSING", "Примите расчётный вариант этапа 1.", package_path)
    try:
        package = load_project_calculation_package(project_dir)
    except ValueError:
        return Stage2Gate(False, "CORRUPT", "Расчётный пакет или его листы повреждены.", package_path)
    status = package_status(package, project, settings, catalog_digest, algorithm_version)
    if status == "CURRENT":
        return Stage2Gate(True, status, "Расчётный вариант принят; этап 2 доступен.", package_path)
    reason = (
        "Инженерные данные, каталог или версия алгоритма изменились; повторите расчёт."
        if status == "STALE" else "Расчётный пакет или его листы повреждены."
    )
    return Stage2Gate(False, status, reason, package_path)
