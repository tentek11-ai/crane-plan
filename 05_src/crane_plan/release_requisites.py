"""Administrative completeness checks for a preliminary PPRk release."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IncompleteReleaseRequisite:
    field_id: str
    label: str
    reason: str


_FIELDS = (
    ("title", "Название документа"),
    ("object_name", "Название объекта"),
    ("object_address", "Адрес объекта"),
    ("organization", "Организация-разработчик"),
    ("project_code", "Шифр проекта"),
    ("developer_position", "Должность разработчика"),
    ("developer_name", "ФИО разработчика"),
    ("developer_date", "Дата разработки"),
    ("manager_position", "Должность руководителя"),
    ("manager_name", "ФИО руководителя"),
    ("manager_date", "Дата утверждения"),
    ("issue_city", "Город выпуска"),
    ("issue_year", "Год выпуска"),
    ("issue_date", "Дата выпуска"),
)


def _effective_values(project) -> dict[str, object]:
    config = project.pprk_release
    return {
        "title": config.title,
        "object_name": project.name,
        "object_address": config.object_address,
        "organization": config.developer_organization or project.organization,
        "project_code": config.project_code or project.project_code,
        "developer_position": config.developer_position,
        "developer_name": config.developer_name,
        "developer_date": config.developer_date,
        "manager_position": config.manager_position,
        "manager_name": config.manager_name,
        "manager_date": config.manager_date,
        "issue_city": config.issue_city,
        "issue_year": config.issue_year,
        "issue_date": config.issue_date,
    }


def find_incomplete_release_requisites(project) -> tuple[IncompleteReleaseRequisite, ...]:
    """Return administrative gaps without blocking engineering calculation."""

    values = _effective_values(project)
    issues: list[IncompleteReleaseRequisite] = []
    for field_id, label in _FIELDS:
        text = str(values.get(field_id, "") or "").strip()
        if not text:
            issues.append(IncompleteReleaseRequisite(field_id, label, "не заполнено"))
        elif "требует подтверждения" in text.casefold():
            issues.append(IncompleteReleaseRequisite(field_id, label, "требует подтверждения"))
    return tuple(issues)


def format_preliminary_release_prompt(
    issues: tuple[IncompleteReleaseRequisite, ...],
) -> str:
    rows = "\n".join(f"• {item.label} — {item.reason}" for item in issues)
    return (
        "Для окончательного выпуска необходимо уточнить реквизиты:\n\n"
        f"{rows}\n\n"
        "Сформировать предварительный комплект с серой надписью «Не заполнено» "
        "и отметкой на титульном листе?"
    )
