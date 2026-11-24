"""Russian user-facing presentation for internal PPRk release state."""

from __future__ import annotations

from .diagnostic_presentation import public_diagnostic
from .pprk_models import CompletenessIssue, ReleaseStatus


_STATUS_LABELS = {
    ReleaseStatus.PRELIMINARY: "Предварительный",
    ReleaseStatus.REVIEW: "На проверке",
    ReleaseStatus.COORDINATION: "На согласовании",
    ReleaseStatus.APPROVED: "Утверждён",
    ReleaseStatus.PRODUCTION: "Для производства работ",
}

_GATE_LABELS = {
    "CURRENT": "Актуально",
    "MISSING": "Не выполнено",
    "STALE": "Устарело",
    "CORRUPT": "Повреждено",
    "BLOCKED": "Заблокировано",
}

_SEARCH_STATUS_LABELS = {
    "COMPLETE": "Расчёт выполнен",
    "NO_FEASIBLE": "Допустимые варианты не найдены",
    "TIME_LIMITED": "Достигнут лимит времени",
    "CANCELLED": "Расчёт отменён",
    "BLOCKED": "Расчёт заблокирован",
}

_VERIFICATION_STATUS_LABELS = {
    "VERIFIED": "Проверен",
    "VERIFIED_WITH_CONDITIONS": "Проверен с условиями",
    "EXPERT_REVIEW_REQUIRED": "Требуется экспертная проверка",
    "REJECTED": "Отклонён",
}

_EXTERNAL_STATUS_LABELS = {
    "UNVERIFIED": "Не проверен",
    "VERIFIED": "Проверен",
}

_ISSUE_GROUPS = (
    "Расчёт",
    "Грузы",
    "Логистика",
    "Реквизиты",
    "Согласования",
    "Документы",
    "Оформление листов",
)


def release_status_label(status: ReleaseStatus) -> str:
    return _STATUS_LABELS[ReleaseStatus(status)]


def release_status_from_label(value: str) -> ReleaseStatus:
    for status, label in _STATUS_LABELS.items():
        if value == label or value == status.value:
            return status
    raise ValueError(f"Неизвестный статус выпуска: {value}")


def gate_status_label(value: str) -> str:
    return _GATE_LABELS.get(str(value), str(value))


def search_status_label(value: object) -> str:
    raw = getattr(value, "value", value)
    return _SEARCH_STATUS_LABELS.get(str(raw), "Состояние расчёта неизвестно")


def verification_status_label(value: object) -> str:
    raw = getattr(value, "value", value)
    return _VERIFICATION_STATUS_LABELS.get(str(raw), "Статус проверки неизвестен")


def external_status_label(value: object) -> str:
    return _EXTERNAL_STATUS_LABELS.get(str(value), "Не проверен")


def external_status_from_label(value: str) -> str:
    for status, label in _EXTERNAL_STATUS_LABELS.items():
        if value in {status, label}:
            return status
    raise ValueError("Неизвестный статус проверки документа")


def issue_group(issue: CompletenessIssue) -> str:
    token = f"{issue.code} {issue.field_id}".lower()
    if any(value in token for value in ("load", "rigging", "груз")):
        return "Грузы"
    if any(value in token for value in ("logistic", "route", "zone", "unloading", "storage")):
        return "Логистика"
    if "approval" in token:
        return "Согласования"
    if any(value in token for value in ("document", "external", "asset", "appendix")):
        return "Документы"
    if any(value in token for value in ("drawing", "sheet", "stamp", "title.")):
        return "Оформление листов"
    if any(value in token for value in (
        "address", "organization", "project_code", "developer", "manager",
        "issue_", "object_", "requisite",
    )):
        return "Реквизиты"
    return "Расчёт"


def issue_level(issue: CompletenessIssue, requested_status: ReleaseStatus) -> str:
    del requested_status
    return "BLOCKING" if issue.blocking else "LATER"


def issue_presentation(
    issues: tuple[CompletenessIssue, ...] | list[CompletenessIssue],
    requested_status: ReleaseStatus,
) -> tuple[tuple[str, str, str], ...]:
    labels = {
        "BLOCKING": "Блокирует выпуск",
        "LATER": "Нужно заполнить позднее",
        "READY": "Готово",
    }
    grouped = {group: [] for group in _ISSUE_GROUPS}
    for issue in issues:
        grouped[issue_group(issue)].append(issue)
    rows = []
    for group in _ISSUE_GROUPS:
        group_issues = grouped[group]
        if not group_issues:
            rows.append((group, labels["READY"], "Замечаний нет."))
            continue
        levels = [issue_level(issue, requested_status) for issue in group_issues]
        level = "BLOCKING" if "BLOCKING" in levels else "LATER"
        messages = tuple(dict.fromkeys(
            public_diagnostic(issue.code, issue.message)
            for issue in group_issues
        ))
        rows.append((group, labels[level], "\n".join(messages)))
    return tuple(rows)
