"""Russian user-facing presentation for internal PPRk release state."""

from __future__ import annotations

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


def release_status_label(status: ReleaseStatus) -> str:
    return _STATUS_LABELS[ReleaseStatus(status)]


def release_status_from_label(value: str) -> ReleaseStatus:
    for status, label in _STATUS_LABELS.items():
        if value == label or value == status.value:
            return status
    raise ValueError(f"Неизвестный статус выпуска: {value}")


def gate_status_label(value: str) -> str:
    return _GATE_LABELS.get(str(value), str(value))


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
    labels = {"BLOCKING": "Требуется сейчас", "LATER": "Потребуется позже"}
    return tuple(
        (issue_group(issue), labels[issue_level(issue, requested_status)], issue.message)
        for issue in issues
    )
