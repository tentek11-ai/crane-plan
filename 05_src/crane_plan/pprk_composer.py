"""Deterministic composition and completeness checks for a full PPRk bundle.

The composer does not perform engineering calculations.  It selects already
verified context values, standard template sections and approved reference
assets, then assigns stable document identities and independent numbering
sequences for explanatory pages and graphical sheets.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Mapping, Sequence

from .pprk_assets import PPRKAssetRecord
from .pprk_context import PPRKContext
from .pprk_models import (
    CompletenessIssue,
    PPRKReleaseConfig,
    ReleaseStatus,
)
from .pprk_templates import (
    MISSING_VALUE_TEMPLATE,
    RenderedSection,
    TemplateSection,
    render_template_text,
)


@dataclass(frozen=True)
class PPRKSheet:
    sheet_id: str
    title: str
    kind: str
    page_number: int | None = None
    designation: str = ""
    section_id: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    approval_slots: tuple[tuple[str, str, str, str, str], ...] = ()
    asset_ids: tuple[str, ...] = ()
    reference_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class PPRKDocumentPart:
    part_id: str
    title: str
    kind: str
    sheets: tuple[PPRKSheet, ...]
    rendered_text: str = ""
    include_reason: str = ""


@dataclass(frozen=True)
class PPRKContentsEntry:
    target_id: str
    part_id: str
    title: str
    number: str
    kind: str


@dataclass(frozen=True)
class PPRKBundle:
    parts: tuple[PPRKDocumentPart, ...]
    contents: tuple[PPRKContentsEntry, ...]
    included_section_ids: tuple[str, ...]
    inclusion_reasons: tuple[tuple[str, str], ...]
    exclusion_reasons: tuple[tuple[str, str], ...]
    completeness_issues: tuple[CompletenessIssue, ...]
    requested_status: ReleaseStatus
    effective_status: ReleaseStatus
    production_allowed: bool
    preliminary_available: bool = True

    def part(self, part_id: str) -> PPRKDocumentPart:
        for item in self.parts:
            if item.part_id == part_id:
                return item
        raise KeyError(part_id)

    def sheet(self, sheet_id: str) -> PPRKSheet:
        for part in self.parts:
            for sheet in part.sheets:
                if sheet.sheet_id == sheet_id:
                    return sheet
        raise KeyError(sheet_id)


def check_completeness(bundle: PPRKBundle) -> tuple[CompletenessIssue, ...]:
    """Return the immutable issue register used to gate final production status."""

    return bundle.completeness_issues


def _is_present(value: object) -> bool:
    return value not in (None, "", (), [], {})


def _condition_met(condition: str, values: Mapping[str, object]) -> bool:
    if condition == "always":
        return True
    if condition == "has_load_longer_than_3m":
        value = values.get("max_load_length_m")
        return isinstance(value, (int, float)) and not isinstance(value, bool) and float(value) > 3.0
    if condition == "has_concrete_bucket":
        if _is_present(values.get("bucket_volume_m3")):
            return True
        return any(
            token in str(name).casefold()
            for name in values.get("active_loads", ()) or ()
            for token in ("бадь", "бетон")
        )
    if condition == "has_receiving_platforms":
        return _is_present(values.get("receiving_platform_ids"))
    if condition == "has_opening_delivery":
        return _is_present(values.get("opening_ids"))
    if condition == "has_joint_operations":
        count = values.get("crane_count", 0)
        return (isinstance(count, (int, float)) and count > 1) or _is_present(
            values.get("joint_work_schedule")
        )
    return False


def _approval_rows(config: PPRKReleaseConfig) -> tuple[tuple[str, str, str, str, str], ...]:
    return tuple(
        (slot.organization, slot.position, slot.full_name, slot.signature, slot.date)
        for slot in config.approvals
    )


def _with_page_numbers(parts: Sequence[PPRKDocumentPart]) -> tuple[PPRKDocumentPart, ...]:
    page = 1
    graphical = 1
    result: list[PPRKDocumentPart] = []
    for part in parts:
        sheets: list[PPRKSheet] = []
        for sheet in part.sheets:
            if part.kind == "graphical":
                sheets.append(replace(sheet, page_number=None, designation=f"ГЧ-{graphical:02d}"))
                graphical += 1
            else:
                sheets.append(replace(sheet, page_number=page))
                page += 1
        result.append(replace(part, sheets=tuple(sheets)))
    return tuple(result)


def _asset_for_appendix(reference: str, available: set[str]) -> tuple[str, ...]:
    mapping = {
        "SLINGING_CARDS": "slinging",
        "STORAGE_SCHEMES": "storage",
        "SAFETY_SIGNS": "safety_signs",
        "HAND_SIGNALS": "hand_signals",
        "FENCING_SCHEMES": "fencing",
        "PROTECTIVE_SCREENS": "protective_screens",
    }
    asset_id = mapping.get(reference)
    return (asset_id,) if asset_id in available else ()


def compose_pprk(
    context: PPRKContext,
    templates: Sequence[TemplateSection],
    assets: Sequence[PPRKAssetRecord],
    config: PPRKReleaseConfig,
) -> PPRKBundle:
    """Compose an immutable PPRk bundle from existing verified inputs."""

    values = dict(context.values)
    values.setdefault("object_name", context.object_name)
    values.setdefault("object_address", context.object_address)
    requested_status = ReleaseStatus(config.status)
    issues: list[CompletenessIssue] = list(context.completeness_issues)
    issue_keys = {(item.code, item.field_id, item.message) for item in issues}

    def issue(code: str, message: str, field_id: str, *, blocking: bool = True) -> None:
        key = (code, field_id, message)
        if key not in issue_keys:
            issues.append(CompletenessIssue(code, message, blocking, field_id))
            issue_keys.add(key)

    object_address = str(config.object_address or context.object_address).strip()
    if not object_address:
        object_address = MISSING_VALUE_TEMPLATE.format(name="object_address")
        issue("PPRK_ADDRESS_REQUIRED", "Не заполнен адрес объекта.", "object_address")
    values["object_address"] = object_address
    values["object_name"] = str(values.get("object_name") or context.object_name)

    service_parts = [
        PPRKDocumentPart(
            "service.title",
            "Титульный лист",
            "service",
            (
                PPRKSheet(
                    "service.title",
                    "Титульный лист",
                    "service",
                    fields=(
                        ("title", config.title),
                        ("object_name", str(values["object_name"])),
                        ("object_address", object_address),
                        ("organization", config.developer_organization or context.organization),
                        ("project_code", config.project_code or context.project_code),
                    ),
                ),
            ),
            include_reason="required",
        ),
        PPRKDocumentPart(
            "service.approvals",
            "Лист согласований",
            "service",
            (
                PPRKSheet(
                    "service.approvals",
                    "Лист согласований",
                    "service",
                    approval_slots=_approval_rows(config),
                ),
            ),
            include_reason="required",
        ),
        PPRKDocumentPart(
            "service.familiarization",
            "Лист регистрации ознакомления",
            "service",
            (PPRKSheet("service.familiarization", "Лист регистрации ознакомления", "service"),),
            include_reason="required",
        ),
        PPRKDocumentPart(
            "service.contents",
            "Состав проекта",
            "service",
            (PPRKSheet("service.contents", "Состав проекта", "service"),),
            include_reason="required",
        ),
    ]

    if len(config.approvals) != 8 or any(not any(row) for row in _approval_rows(config)):
        issue(
            "PPRK_APPROVALS_INCOMPLETE",
            "Лист согласований содержит незаполненные поля для ручного оформления.",
            "approvals",
            blocking=False,
        )

    manual_include = set(config.included_section_ids)
    manual_exclude = set(config.excluded_section_ids)
    included_sections: list[TemplateSection] = []
    inclusion_reasons: list[tuple[str, str]] = []
    exclusion_reasons: list[tuple[str, str]] = []
    rendered_sections: dict[str, RenderedSection] = {}
    for section in templates:
        condition_applies = _condition_met(section.inclusion_condition, values)
        required_now = section.inclusion_condition == "always" or condition_applies
        if section.section_id in manual_exclude and required_now:
            issue(
                "PPRK_REQUIRED_SECTION_EXCLUSION",
                f"Обязательный раздел «{section.title}» нельзя исключить без экспертного решения.",
                f"sections/{section.section_id}",
            )
            reason = "required:no_expert_decision"
            included = True
        elif section.section_id in manual_exclude:
            exclusion_reasons.append((section.section_id, "manual_exclude:not_applicable"))
            included = False
            reason = ""
        elif condition_applies:
            included = True
            reason = "required:always" if section.inclusion_condition == "always" else f"condition:{section.inclusion_condition}"
        elif section.section_id in manual_include:
            included = True
            reason = "manual_include"
        else:
            included = False
            reason = ""
            exclusion_reasons.append((section.section_id, f"condition_not_met:{section.inclusion_condition}"))
        if not included:
            continue
        included_sections.append(section)
        inclusion_reasons.append((section.section_id, reason))
        rendered = render_template_text(
            section.section_id,
            values,
            config.overrides,
            catalog=templates,
        )
        rendered_sections[section.section_id] = rendered
        for variable in rendered.missing_variables:
            issue(
                "PPRK_TEMPLATE_VALUE_REQUIRED",
                f"Для раздела «{section.title}» не заполнено значение {variable}.",
                f"sections/{section.section_id}/{variable}",
            )
        for conflict in rendered.override_conflicts:
            issue(
                "PPRK_OVERRIDE_CONFLICT",
                f"Ручная правка {conflict.paragraph_id} требует разрешения конфликта: {conflict.reason}.",
                f"overrides/{conflict.paragraph_id}",
            )

    available_assets = {asset.asset_id for asset in assets}
    section_parts: list[PPRKDocumentPart] = []
    sheet_link_order: list[str] = []
    appendix_link_order: list[str] = []
    for section in included_sections:
        for paragraph in section.paragraphs:
            for reference in paragraph.sheet_links:
                if reference not in sheet_link_order:
                    sheet_link_order.append(reference)
            for reference in paragraph.appendix_links:
                if reference not in appendix_link_order:
                    appendix_link_order.append(reference)
        section_assets: tuple[str, ...] = ()
        if section.section_id == "concrete_bucket":
            if "slinging" in available_assets:
                section_assets = ("slinging",)
            else:
                issue(
                    "PPRK_ASSET_REQUIRED",
                    "Для бетонной бадьи отсутствует проверенная карточка строповки.",
                    "assets/slinging",
                )
        rendered = rendered_sections[section.section_id]
        resolved_references = tuple(
            dict.fromkeys(
                [
                    f"drawing.{reference}"
                    for paragraph in section.paragraphs
                    for reference in paragraph.sheet_links
                ]
                + [
                    f"appendix.{reference}"
                    for paragraph in section.paragraphs
                    for reference in paragraph.appendix_links
                ]
            )
        )
        section_parts.append(
            PPRKDocumentPart(
                f"section.{section.section_id}",
                section.title,
                "note",
                (
                    PPRKSheet(
                        f"section.{section.section_id}",
                        section.title,
                        "note",
                        section_id=section.section_id,
                        asset_ids=section_assets,
                        reference_keys=resolved_references,
                    ),
                ),
                rendered_text=rendered.text,
                include_reason=dict(inclusion_reasons)[section.section_id],
            )
        )

    graphical_parts = [
        PPRKDocumentPart(
            f"drawing.{reference}",
            reference,
            "graphical",
            (PPRKSheet(f"drawing.{reference}", reference, "graphical"),),
            include_reason="template_reference",
        )
        for reference in sheet_link_order
    ]
    appendix_parts = [
        PPRKDocumentPart(
            f"appendix.{reference}",
            reference,
            "appendix",
            (
                PPRKSheet(
                    f"appendix.{reference}",
                    reference,
                    "appendix",
                    asset_ids=_asset_for_appendix(reference, available_assets),
                ),
            ),
            include_reason="template_reference",
        )
        for reference in appendix_link_order
    ]

    tie_levels = values.get("tie_levels_m", ()) or ()
    external_by_id = {document.document_id: document for document in config.external_documents}
    if tie_levels:
        tie_document = external_by_id.get("tie_in_project")
        if not tie_document or not tie_document.present or tie_document.verification_status != "VERIFIED":
            issue(
                "PPRK_TIE_PROJECT_REQUIRED",
                "Для окончательного выпуска требуется проверенный внешний проект крепления крана к зданию.",
                "external_documents/tie_in_project",
            )
    for document in config.external_documents:
        if document.required and (not document.present or document.verification_status != "VERIFIED"):
            issue(
                "PPRK_EXTERNAL_DOCUMENT_REQUIRED",
                f"Обязательный внешний документ «{document.title}» отсутствует или не проверен.",
                f"external_documents/{document.document_id}",
            )

    external_parts = [
        PPRKDocumentPart(
            f"external.{document.document_id}",
            document.title,
            "external",
            (
                PPRKSheet(
                    f"external.{document.document_id}",
                    document.title,
                    "external",
                    fields=(("attachment_path", document.attachment_path),),
                ),
            ),
            include_reason="configured_external_document",
        )
        for document in sorted(
            (item for item in config.external_documents if item.present),
            key=lambda item: (item.appendix_order is None, item.appendix_order or 0, item.document_id),
        )
    ]

    numbered_parts = _with_page_numbers(
        (*service_parts, *section_parts, *graphical_parts, *appendix_parts, *external_parts)
    )
    contents: list[PPRKContentsEntry] = []
    for part in numbered_parts:
        for sheet in part.sheets:
            number = sheet.designation or str(sheet.page_number or "")
            contents.append(PPRKContentsEntry(sheet.sheet_id, part.part_id, sheet.title, number, part.kind))
    contents_count = str(len(contents))
    numbered_parts = tuple(
        replace(
            part,
            sheets=tuple(
                replace(sheet, fields=(("entry_count", contents_count),))
                if sheet.sheet_id == "service.contents"
                else sheet
                for sheet in part.sheets
            ),
        )
        for part in numbered_parts
    )

    production_allowed = not any(item.blocking for item in issues)
    effective_status = (
        ReleaseStatus.PRELIMINARY
        if requested_status == ReleaseStatus.PRODUCTION and not production_allowed
        else requested_status
    )
    return PPRKBundle(
        numbered_parts,
        tuple(contents),
        tuple(section.section_id for section in included_sections),
        tuple(inclusion_reasons),
        tuple(exclusion_reasons),
        tuple(issues),
        requested_status,
        effective_status,
        production_allowed,
        True,
    )
