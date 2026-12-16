"""GUI-free orchestration for Stage 1 calculation and acceptance."""

from __future__ import annotations

from contextlib import contextmanager, ExitStack, nullcontext
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil
from threading import Lock, RLock
import time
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
from .calculation_package import (
    build_calculation_package,
    canonical_input_snapshot,
    canonical_ranked_variant_snapshot,
    package_status,
    ranked_variant_fingerprint,
)
from .engine.service import ENGINE_VERSION
from .engine.verification import VerificationCheck
from .models import ProjectInput
from .recalculation import engineering_input_sha256
from .project_io import (
    load_project_calculation_package,
    save_project_calculation_package,
    scenario_result_from_dict,
)
from .stage1_report import Stage1ReportMetadata, generate_stage1_report
from .stage1_search import search_candidates
from .stage1_verification import (
    normalized_stage1_release_verification,
    verify_stage1_candidate,
)
from .stage1_validation import validate_stage1_inputs
from .variant_ranking import rank_balanced, select_diverse
from .zone_postprocessor import attach_logistics_suggestions, accept_logistics_suggestions


ALGORITHM_VERSION = f"stage1-workflow-1.0/{ENGINE_VERSION}"

_PROJECT_ACCEPT_LOCKS_GUARD = Lock()
_PROJECT_ACCEPT_LOCKS: dict[Path, RLock] = {}


def _project_accept_lock(project_dir: Path) -> RLock:
    key = Path(project_dir).resolve(strict=False)
    with _PROJECT_ACCEPT_LOCKS_GUARD:
        return _PROJECT_ACCEPT_LOCKS.setdefault(key, RLock())


@contextmanager
def _project_accept_guard(project_dir: Path):
    """Serialize one project's accepted state across threads and processes."""
    project_dir = Path(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    with _project_accept_lock(project_dir):
        lock_path = project_dir / ".stage1-accept.lock"
        handle = lock_path.open("a+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                deadline = time.monotonic() + 60.0
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise OSError(
                                "Проект занят другим экземпляром КранПлан. "
                                "Закройте его или повторите сохранение позже."
                            )
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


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
    variant_snapshots: Mapping[str, bytes]
    variant_fingerprints: Mapping[str, str]
    diagnostics: tuple[Stage1Issue, ...]
    no_result_reason: str
    metadata: Stage1ReportMetadata | None
    catalog: CatalogBundle | None = None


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
    return verify_stage1_candidate(project, candidate, catalog).checks


def _verify_release_candidate(project, candidate, catalog):
    return verify_stage1_candidate(project, candidate, catalog)


def accepted_stage1_release_inputs(
    run: CalculationRun,
    variant_id: str,
):
    """Return the exact accepted scenario and its independently rebuilt protocol."""
    matches = [item for item in run.variants if item.candidate_id == variant_id]
    if len(matches) != 1:
        raise ValueError("Выбранный вариант отсутствует в текущем расчёте")
    scenario = deepcopy(matches[0].candidate)
    if run.catalog is None:
        raise ValueError("Каталог принятого расчёта недоступен")
    verification = _verify_release_candidate(run.project, scenario, run.catalog)
    if not verification.technical_feasible:
        raise ValueError("Принятый вариант не прошёл повторную инженерную проверку")
    return scenario, normalized_stage1_release_verification(verification)


def load_accepted_stage1_release_inputs(
    project_dir: Path,
    project: ProjectInput,
    catalog: CatalogBundle,
):
    """Restore and independently verify the accepted Stage 1 scenario after reopening."""
    package = load_project_calculation_package(project_dir)
    matches = [
        item for item in package.ranked_variants
        if item.get("candidate_id") == package.selected_id
    ]
    if len(matches) != 1:
        raise ValueError("Принятый расчётный вариант отсутствует в пакете")
    scenario = scenario_result_from_dict(matches[0]["candidate"])
    verification = _verify_release_candidate(project, scenario, catalog)
    if not verification.technical_feasible:
        raise ValueError("Сохранённый вариант не прошёл повторную инженерную проверку")
    return scenario, normalized_stage1_release_verification(verification)


def _warning_codes(candidate, checks: tuple[VerificationCheck, ...]) -> tuple[str, ...]:
    codes = {
        check.code for check in checks
        if check.passed and (check.conditional or check.review_required)
    }
    normalized_warnings = [" ".join(str(warning).split()) for warning in candidate.warnings]
    for normalized in normalized_warnings:
        if normalized:
            digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16].upper()
            codes.add(f"CANDIDATE_WARNING_{digest}")
    if candidate.status == "PASS_WITH_CONDITIONS" and not any(normalized_warnings):
        codes.add("CANDIDATE_PASS_WITH_CONDITIONS")
    return tuple(sorted(codes))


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
    errors = tuple(issue for issue in issues if issue.severity == "error")
    warnings_from_inputs = tuple(issue for issue in issues if issue.severity == "warning")
    if errors:
        return CalculationRun(
            frozen_project, project, settings, catalog.digest, catalog_version, ALGORITHM_VERSION,
            {}, issues, _issue_summary(errors), None, (), (),
            MappingProxyType({}), MappingProxyType({}),
            MappingProxyType({}), MappingProxyType({}), (),
            _no_result_reason(None, 0, len(issues)), None, catalog,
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
    # A candidate shown in the Stage 1 selector must be immediately usable by
    # preview and acceptance.  The optimizer can return a geometrically
    # feasible candidate which subsequently fails the independent protocol;
    # keeping it in the shortlist creates a contradictory "calculation
    # complete" result that the report generator then has to reject.
    release_ready = tuple(
        item for item in ranked
        if item.candidate.stage1_release_verified
        and protocols.get(item.candidate_id)
        and all(check.passed for check in protocols[item.candidate_id])
    )
    technical_variants = select_diverse(
        release_ready, limit=3, min_axis_shift_m=5.0, require_two_crane=True,
    )
    variants = tuple(
        replace(
            item,
            candidate=attach_logistics_suggestions(
                frozen_project, item.candidate_id, item.candidate,
            ),
        )
        for item in technical_variants
    )
    input_warning_codes = tuple(issue.code for issue in warnings_from_inputs)
    warnings = {
        item.candidate_id: tuple(sorted(set((
            *_warning_codes(item.candidate, protocols.get(item.candidate_id, ())),
            *input_warning_codes,
        ))))
        for item in variants
    }
    snapshots = {
        item.candidate_id: canonical_ranked_variant_snapshot(item)
        for item in variants
    }
    fingerprints = {
        item.candidate_id: ranked_variant_fingerprint(item)
        for item in variants
    }
    metadata = Stage1ReportMetadata.from_search_outcome(
        outcome,
        catalog_digest=catalog.digest,
        catalog_version=catalog_version,
        algorithm_version=ALGORITHM_VERSION,
        catalog_mode=settings.catalog_mode,
    )
    result_explanation = _no_result_reason(outcome, len(variants))
    diagnostics = tuple(outcome.issues)
    result_summary = _issue_summary(diagnostics) if not variants and diagnostics else (
        (result_explanation,) if not variants and result_explanation else ()
    )
    return CalculationRun(
        frozen_project, project, settings, catalog.digest, catalog_version, ALGORITHM_VERSION,
        snapshot, warnings_from_inputs, result_summary, outcome, ranked, variants,
        MappingProxyType(protocols), MappingProxyType(warnings),
        MappingProxyType(snapshots), MappingProxyType(fingerprints), diagnostics,
        result_explanation, metadata, catalog,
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


def _safe_report_target(report_path: Path, project_dir: Path) -> Path:
    target = Path(report_path)
    calculation_root = (Path(project_dir) / "calculation").resolve(strict=False)
    resolved = target.resolve(strict=False)
    if resolved == calculation_root or resolved.is_relative_to(calculation_root):
        raise ValueError("report_path cannot target the protected calculation store")
    return target


def _safe_preview_target(report_path: Path, project_dir: Path) -> Path:
    owner = Path(project_dir).resolve(strict=False)
    reports = (Path(project_dir) / "reports").resolve(strict=False)
    if reports == owner or not reports.is_relative_to(owner):
        raise ValueError("Preview reports directory must stay inside the owning project")
    resolved = Path(report_path).resolve(strict=False)
    if resolved == reports or not resolved.is_relative_to(reports):
        raise ValueError("Preview PDF must stay inside the owning project reports directory")
    return resolved


def _publish_report(staged_report: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        shutil.copy2(staged_report, temporary)
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()


def _write_transaction_manifest(backup_root: Path, manifest: Mapping[str, object]) -> None:
    target = backup_root / "transaction.json"
    temporary = backup_root / "transaction.json.tmp"
    temporary.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, target)


def _discard_committed_backup(backup_root: Path) -> None:
    """Move a committed backup out of recovery discovery before deleting it."""
    if not backup_root.exists():
        return
    cleanup = backup_root.with_name(f".stage1-cleanup-{uuid4().hex}")
    try:
        backup_root.replace(cleanup)
    except OSError:
        # The committed journal remains authoritative and recovery will retry
        # cleanup on the next open.  Publication itself already succeeded.
        return
    shutil.rmtree(cleanup, ignore_errors=True)


def _recover_interrupted_stage1_publish(project_dir: Path) -> None:
    """Roll back durable backup remnants left by an interrupted publication."""
    project_dir = Path(project_dir)
    errors: list[str] = []
    for backup_root in sorted(project_dir.glob(".stage1-backup-*")):
        backup_error_count = len(errors)
        manifest_path = backup_root / "transaction.json"
        manifest = None
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError):
                manifest = None
        if manifest and manifest.get("phase") == "committed":
            _discard_committed_backup(backup_root)
            continue
        backup_calculation = backup_root / "calculation"
        backup_project_json = backup_root / "project.json"
        destination = project_dir / "calculation"
        destination_project_json = project_dir / "project.json"
        entries = (
            (backup_calculation, destination, "had_calculation", True),
            (
                backup_project_json,
                destination_project_json,
                "had_project",
                bool(manifest is None or manifest.get("publishes_project", True)),
            ),
        )
        for backup, live, had_key, managed in entries:
            if not managed:
                continue
            had_previous = manifest.get(had_key) if manifest is not None else None
            if had_previous is False:
                try:
                    if live.is_dir():
                        shutil.rmtree(live)
                    elif live.exists():
                        live.unlink()
                except OSError as exc:
                    errors.append(f"{live}: {exc}")
                continue
            if not backup.exists():
                continue
            try:
                if live.is_dir():
                    shutil.rmtree(live)
                elif live.exists():
                    live.unlink()
                backup.replace(live)
            except OSError as exc:
                errors.append(f"{backup}: {exc}")
        if len(errors) == backup_error_count:
            manifest_path.unlink(missing_ok=True)
            for pattern in ("*.copying", "*.tmp"):
                for partial in backup_root.glob(pattern):
                    partial.unlink(missing_ok=True)
            if backup_root.exists() and not any(backup_root.iterdir()):
                backup_root.rmdir()
    if errors:
        raise OSError(
            "Не удалось восстановить прерванное принятие варианта: " + "; ".join(errors)
        )


def recover_interrupted_stage1_publish(project_dir: Path) -> None:
    """Recover an interrupted accepted-state transaction before project load."""
    with _project_accept_guard(project_dir):
        _recover_interrupted_stage1_publish(project_dir)


@contextmanager
def stage1_project_guard(project_dir: Path):
    """Hold the cross-process guard while reading and publishing accepted state."""
    with stage1_project_guards(project_dir):
        yield


@contextmanager
def stage1_project_guards(*project_dirs: Path):
    """Lock multiple project folders in canonical order for legacy split projects."""
    directories = sorted({Path(item).resolve(strict=False) for item in project_dirs})
    with ExitStack() as stack:
        for directory in directories:
            stack.enter_context(_project_accept_guard(directory))
        for directory in directories:
            _recover_interrupted_stage1_publish(directory)
        yield


def _publish_calculation_tree(staged_project: Path, project_dir: Path, *, _guarded: bool = False):
    """Publish the protected package and optional project.json as one rollback unit."""
    staged = staged_project / "calculation"
    destination = project_dir / "calculation"
    staged_project_json = staged_project / "project.json"
    publishes_project = staged_project_json.is_file()
    destination_project_json = project_dir / "project.json"
    backup_root = project_dir / f".stage1-backup-{uuid4().hex}"
    backup_calculation = backup_root / "calculation"
    backup_project_json = backup_root / "project.json"
    guard = nullcontext() if _guarded else _project_accept_guard(project_dir)
    with guard:
        _recover_interrupted_stage1_publish(project_dir)
        backup_root.mkdir(parents=False, exist_ok=False)
        manifest_path = backup_root / "transaction.json"
        manifest = {
            "schema": 1,
            "phase": "prepared",
            "had_calculation": destination.exists(),
            "had_project": destination_project_json.exists(),
            "publishes_project": publishes_project,
        }
        _write_transaction_manifest(backup_root, manifest)
        calculation_backed_up = False
        project_backed_up = False
        calculation_published = False
        project_published = False
        completed = False
        try:
            if destination.exists():
                destination.replace(backup_calculation)
                calculation_backed_up = True
            if publishes_project and destination_project_json.exists():
                copying_project_json = backup_root / "project.json.copying"
                shutil.copy2(destination_project_json, copying_project_json)
                copying_project_json.replace(backup_project_json)
                project_backed_up = True
            manifest["phase"] = "backed_up"
            _write_transaction_manifest(backup_root, manifest)
            staged.replace(destination)
            calculation_published = True
            if publishes_project:
                staged_project_json.replace(destination_project_json)
                project_published = True
            result = load_project_calculation_package(project_dir)
            manifest["phase"] = "committed"
            _write_transaction_manifest(backup_root, manifest)
            completed = True
        except Exception as original:
            rollback_errors: list[str] = []
            for published, live, backup, backed_up in (
                (calculation_published, destination, backup_calculation, calculation_backed_up),
                (project_published, destination_project_json, backup_project_json, project_backed_up),
            ):
                try:
                    if published and live.is_dir():
                        shutil.rmtree(live)
                    elif published and live.exists():
                        live.unlink()
                    if backed_up and backup.exists():
                        backup.replace(live)
                except OSError as exc:
                    rollback_errors.append(f"{live}: {exc}")
            if rollback_errors:
                raise OSError(
                    f"Сбой принятия варианта; резервная копия сохранена в {backup_root}: "
                    + "; ".join(rollback_errors)
                ) from original
            manifest_path.unlink(missing_ok=True)
            raise
        else:
            return result
        finally:
            if completed:
                _discard_committed_backup(backup_root)
            elif backup_root.exists() and not any(backup_root.iterdir()):
                backup_root.rmdir()


def stage1_run_is_current(
    run: CalculationRun,
    project: ProjectInput,
    settings: CalculationSettings,
) -> bool:
    """Return whether current engineering inputs still match a completed run."""
    return (
        canonical_input_snapshot(run.project, run.settings, run.catalog_digest) == run.input_snapshot
        and canonical_input_snapshot(project, settings, run.catalog_digest) == run.input_snapshot
    )


def _variant_for_report(
    run: CalculationRun,
    variant_id: str,
    current_project: ProjectInput,
    current_settings: CalculationSettings,
) -> tuple[RankedVariant, tuple[VerificationCheck, ...]]:
    if not stage1_run_is_current(run, current_project, current_settings):
        raise ValueError("Инженерные исходные данные изменены после расчёта")
    matches = [item for item in run.variants if item.candidate_id == variant_id]
    if len(matches) != 1:
        raise ValueError("Выбранный вариант отсутствует в текущем расчёте")
    selected = matches[0]
    expected_snapshot = run.variant_snapshots.get(variant_id)
    expected_fingerprint = run.variant_fingerprints.get(variant_id)
    if (
        expected_snapshot is None
        or expected_fingerprint is None
        or canonical_ranked_variant_snapshot(selected) != expected_snapshot
        or ranked_variant_fingerprint(selected) != expected_fingerprint
    ):
        raise ValueError("Выбранный вариант изменён после расчёта")
    if not selected.candidate.stage1_release_verified:
        raise ValueError("Вариант не прошёл независимую проверку")
    checks = tuple(run.protocols.get(variant_id, ()))
    if not checks:
        raise ValueError("Для варианта отсутствует протокол независимой проверки")
    if any(not check.passed for check in checks):
        raise ValueError("Критические ошибки проверки нельзя подтвердить комментарием")
    if run.metadata is None:
        raise ValueError("Метаданные расчётного запуска отсутствуют")
    return selected, checks


def preview_stage1_variant(
    run: CalculationRun,
    variant_id: str,
    report_path: Path,
    *,
    project_dir: Path,
    current_project: ProjectInput,
    current_settings: CalculationSettings,
) -> Path:
    """Render calculation sheets without persisting an accepted package."""
    selected, checks = _variant_for_report(
        run, variant_id, current_project, current_settings,
    )
    report_path = _safe_preview_target(Path(report_path), Path(project_dir))
    report_path.parent.mkdir(parents=True, exist_ok=True)
    transaction = report_path.parent / f".stage1-preview-{uuid4().hex}"
    try:
        transaction.mkdir(parents=False, exist_ok=False)
        staged_report = transaction / "preview.pdf"
        generated = generate_stage1_report(
            staged_report, run.project, selected, checks, metadata=run.metadata,
        )
        generated_path = Path(generated)
        if (
            generated_path.is_symlink()
            or not staged_report.is_file()
            or generated_path.resolve(strict=False) != staged_report.resolve(strict=False)
        ):
            raise ValueError("Report renderer escaped the Stage 1 preview transaction")
        expected_pages = 3 if len(selected.candidate.placements) == 2 else 2
        if len(PdfReader(str(staged_report)).pages) != expected_pages:
            expected = "три листа" if expected_pages == 3 else "два листа"
            raise ValueError(f"Расчётный PDF должен содержать {expected}")
        _publish_report(staged_report, report_path)
        return report_path
    finally:
        shutil.rmtree(transaction, ignore_errors=True)


def load_accepted_stage1_settings(project_dir: Path) -> CalculationSettings:
    """Restore the complete immutable settings snapshot from an accepted package."""
    package = load_project_calculation_package(project_dir)
    values = package.input_snapshot["settings"]
    return CalculationSettings(
        grid_step_m=float(values["grid_step_m"]),
        local_step_m=float(values["local_step_m"]),
        jib_step_m=float(values["jib_step_m"]),
        time_limit_s=float(values["time_limit_s"]),
        seed=int(values["seed"]),
        priority=values["priority"],
        catalog_mode=values.get("catalog_mode", "commercial"),
        fixed_assignments=tuple(tuple(int(item) for item in row) for row in values["fixed_assignments"]),
    )


def accept_stage1_variant(
    run: CalculationRun,
    variant_id: str,
    report_path: Path,
    project_dir: Path,
    warning_ack: WarningAcknowledgement | None = None,
    *,
    current_project: ProjectInput | None = None,
    current_settings: CalculationSettings | None = None,
    stage_project: Callable[..., None] | None = None,
) -> CalculationPackage:
    """Generate sheets, freeze the selected variant and persist an accepted package."""

    selected, checks = _variant_for_report(
        run,
        variant_id,
        current_project if current_project is not None else run.current_project,
        current_settings if current_settings is not None else run.settings,
    )
    accepted_project = current_project if current_project is not None else run.current_project
    envelope = _validate_acknowledgement(run.warning_codes.get(variant_id, ()), warning_ack)
    envelope["engineering_input_sha256"] = engineering_input_sha256(accepted_project)

    project_dir = Path(project_dir)
    report_path = _safe_report_target(Path(report_path), project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)
    transaction = project_dir / f".stage1-{uuid4().hex}"
    staged_project = transaction / "project"
    staged_accepted_project = deepcopy(accepted_project)
    with _project_accept_guard(project_dir):
        try:
            _recover_interrupted_stage1_publish(project_dir)
            transaction.mkdir(parents=False, exist_ok=False)
            calculation_root = project_dir / "calculation"
            if calculation_root.exists():
                shutil.copytree(calculation_root, staged_project / "calculation")
            else:
                staged_project.mkdir(parents=True)
            staged_report = transaction / "full-report.pdf"
            generated = generate_stage1_report(
                staged_report, run.project, selected, checks, metadata=run.metadata,
            )
            generated_path = Path(generated)
            if (
                generated_path.is_symlink()
                or not staged_report.is_file()
                or generated_path.resolve(strict=False) != staged_report.resolve(strict=False)
            ):
                raise ValueError("Report renderer escaped the Stage 1 transaction")
            expected_pages = 3 if len(selected.candidate.placements) == 2 else 2
            sheet_files = _split_report(staged_report, transaction / "sheets", expected_pages)
            package = build_calculation_package(
                run.input_snapshot, run.variants, variant_id,
                tuple(_check_snapshot(check) for check in checks),
                sheet_files, run.algorithm_version,
            )
            package = replace(package, envelope=envelope)
            save_project_calculation_package(staged_project, package)
            load_project_calculation_package(staged_project)
            accept_logistics_suggestions(staged_accepted_project, variant_id, selected.candidate)
            if stage_project is not None:
                try:
                    inspect.signature(stage_project).bind(
                        staged_project, package, staged_accepted_project,
                    )
                except TypeError:
                    stage_project(staged_project, package)
                else:
                    stage_project(staged_project, package, staged_accepted_project)
            published = _publish_calculation_tree(staged_project, project_dir, _guarded=True)
            accepted_project.site = deepcopy(staged_accepted_project.site)
            try:
                _publish_report(staged_report, report_path)
            except OSError:
                # The protected pair is authoritative; this convenience PDF
                # can be regenerated without invalidating the accepted choice.
                pass
            return published
        finally:
            shutil.rmtree(transaction, ignore_errors=True)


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
