"""Data model for a complete, editable PPRk release configuration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import unicodedata
from typing import Any, TypeVar


class ReleaseStatus(str, Enum):
    PRELIMINARY = "PRELIMINARY"
    REVIEW = "REVIEW"
    COORDINATION = "COORDINATION"
    APPROVED = "APPROVED"
    PRODUCTION = "PRODUCTION"


@dataclass
class ApprovalSlot:
    organization: str = ""
    position: str = ""
    full_name: str = ""
    signature: str = ""
    date: str = ""
    role: str = ""


def meaningful_evidence_text(value: object) -> bool:
    """A confirmation cannot turn an empty/sentinel value into evidence."""
    if not isinstance(value, str):
        return False
    cleaned = "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())
    if not cleaned or cleaned in {"нет", "нд", "na", "none", "null", "no"}:
        return False
    return not any(cleaned.startswith(prefix) for prefix in (
        "незаполн", "неуказ", "неподтвержд", "непровер", "непримен", "отсутств", "нетданных", "ожида", "уточн", "требуется",
        "tbd", "pending", "unknown", "notfilled", "notspecified", "unverified"))


@dataclass
class ExternalDocument:
    document_id: str
    title: str
    required: bool = False
    present: bool = False
    number: str = ""
    date: str = ""
    organization: str = ""
    verification_status: str = "UNVERIFIED"
    attachment_path: str = ""
    appendix_order: int | None = None
    verified_sha256: str = ""


@dataclass
class TemplateOverride:
    paragraph_id: str
    base_version: str
    replacement_text: str


@dataclass(frozen=True)
class CompletenessIssue:
    code: str
    message: str
    blocking: bool = True
    field_id: str = ""


T = TypeVar("T")


def _known_fields(model: type[T], value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if key in model.__dataclass_fields__}


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _blank_approval_slots() -> list[ApprovalSlot]:
    return [ApprovalSlot() for _ in range(8)]


@dataclass
class PPRKReleaseConfig:
    title: str = ""
    object_address: str = ""
    lifting_equipment_type: str = ""
    developer_organization: str = ""
    project_code: str = ""
    developer_position: str = ""
    developer_name: str = ""
    developer_date: str = ""
    manager_position: str = ""
    manager_name: str = ""
    manager_date: str = ""
    issue_city: str = ""
    issue_year: int | None = None
    issue_date: str = ""
    project_basis: str = ""
    plan_sheet_refs: str = ""
    responsible_fire_safety: str = ""
    max_wind_speed_m_s: float | None = None
    fall_protection_system: str = ""
    power_supply_scheme: str = ""
    waste_plan: str = ""
    external_document_register: str = ""
    receiving_platform_ids: list[str] = field(default_factory=list)
    opening_ids: list[str] = field(default_factory=list)
    bucket_volume_m3: float | None = None
    approvals: list[ApprovalSlot] = field(default_factory=_blank_approval_slots)
    included_section_ids: list[str] = field(default_factory=list)
    excluded_section_ids: list[str] = field(default_factory=list)
    overrides: list[TemplateOverride] = field(default_factory=list)
    external_documents: list[ExternalDocument] = field(default_factory=list)
    status: ReleaseStatus = ReleaseStatus.PRELIMINARY

    def to_dict(self) -> dict[str, Any]:
        return _plain(asdict(self))

    @classmethod
    def from_dict(cls, value: object) -> "PPRKReleaseConfig":
        fields = _known_fields(cls, value)
        raw_status = fields.get("status", ReleaseStatus.PRELIMINARY)
        try:
            fields["status"] = ReleaseStatus(raw_status)
        except (TypeError, ValueError):
            fields["status"] = ReleaseStatus.PRELIMINARY
        if "approvals" in fields:
            fields["approvals"] = [
                ApprovalSlot(**_known_fields(ApprovalSlot, item))
                for item in fields["approvals"]
                if isinstance(item, dict)
            ]
        if "external_documents" in fields:
            fields["external_documents"] = [
                ExternalDocument(**_known_fields(ExternalDocument, item))
                for item in fields["external_documents"]
                if isinstance(item, dict)
                and "document_id" in item
                and "title" in item
            ]
            for document in fields["external_documents"]:
                if document.verification_status == "VERIFIED" and not document.verified_sha256:
                    document.verification_status = "UNVERIFIED"
        if "overrides" in fields:
            fields["overrides"] = [
                TemplateOverride(**_known_fields(TemplateOverride, item))
                for item in fields["overrides"]
                if isinstance(item, dict)
                and all(key in item for key in ("paragraph_id", "base_version", "replacement_text"))
            ]
        for key in (
            "included_section_ids",
            "excluded_section_ids",
            "receiving_platform_ids",
            "opening_ids",
        ):
            if key in fields:
                fields[key] = [str(item) for item in fields[key]] if isinstance(fields[key], list) else []
        return cls(**fields)
