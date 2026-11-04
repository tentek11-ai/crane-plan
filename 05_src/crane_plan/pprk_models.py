"""Data model for a complete, editable PPRk release configuration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import unicodedata
import re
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


_EVIDENCE_LABELS = ("типоснастки", "тип", "номерстропа", "номер", "паспорт", "строп", "документ", "passport")
_EVIDENCE_SEPARATOR = r"[\W_]*"
_WORD_START, _WORD_END = r"(?<![^\W_])", r"(?![^\W_])"
_RIGGING_FIELD_LABELS = {
    "rigging_type": ("типоснастки", "тип", "оснастка"),
    "sling_identification": ("номерстропа", "номер", "строп", "идентификатор"),
    "rigging_evidence": ("подтверждающийдокумент", "документ", "паспорт", "passport", "осмотр", "акт"),
}


def _evidence_phrase_pattern(value):
    return _EVIDENCE_SEPARATOR.join(re.escape(char) for char in value)


_EVIDENCE_SENTINEL_PATTERN = re.compile(
    _WORD_START + r"(?:(?:" + "|".join(map(_evidence_phrase_pattern, _EVIDENCE_LABELS)) + ")" + _EVIDENCE_SEPARATOR + r")?(?:"
    # Russian stems accept case/gender endings without enumerating suffixes.
    # Boundaries keep these phrases out of unrelated identifiers.
    + "|".join(_evidence_phrase_pattern(stem) + r"[а-я]*" for stem in (
        "отсутств", "незаполнен", "неуказан", "неподтвержден", "непроверен", "неприменим", "непредоставлен",
        "ожида", "уточня", "уточнени", "подлежитуточнени", "требуется"))
    + "|" + "|".join(map(_evidence_phrase_pattern, (
        "нд", "na", "none", "null", "tbd", "pending", "unknown", "unverified", "notfilled", "notspecified",
        "notprovided", "notapplicable", "notverified", "нетданных", "нетсведений", "уточнить")))
    + ")" + _WORD_END)

# These statements negate defects, not the existence/verification of evidence.
# Remove only the bounded quality phrase: independent missing references are
# still checked, and the selected field must retain identifying information.
_QUALITY_NOUN = r"(?:дефект|замечани|повреждени|недостатк|нарушени)[а-я]*"
_QUALITY_GAP = r"[^\w.,:;!?\n]*"
_QUALITY_PREFIX_GAP = r"[^\S\r\n]*"
_ABSENCE_QUALIFIER = r"(?:пока|еще|уже|вообще|совсем|также)"
_QUALITY_ABSENCE_GAP = _QUALITY_GAP + "(?:" + _ABSENCE_QUALIFIER + _QUALITY_GAP + ")*"
_QUALITY_PREFIX_ABSENCE_GAP = _QUALITY_PREFIX_GAP + "(?:" + _ABSENCE_QUALIFIER + _QUALITY_PREFIX_GAP + ")*"
_QUALITY_SUBJECT = r"(?:(?:ни)?каки[а-я]*(?:[\W_]+либо)?" + _QUALITY_GAP + ")?" + _QUALITY_NOUN
_QUALITY_NOUN_LIST = _QUALITY_SUBJECT + r"(?:(?:\s+(?:и|или)\s+|[ \t]*,[ \t]*)" + _QUALITY_SUBJECT + ")*"
_QUALITY_COMMENT_PATTERN = re.compile(_WORD_START + r"(?:"
    + r"нет" + _QUALITY_PREFIX_ABSENCE_GAP + _QUALITY_NOUN_LIST
    + "|" + _QUALITY_NOUN_LIST + _QUALITY_ABSENCE_GAP + r"(?:нет|отсутств[а-я]*)"
    # A leading absence predicate must directly govern its quality subject;
    # punctuation can instead terminate a missing passport/equipment clause.
    + r"|отсутств[а-я]*" + _QUALITY_PREFIX_ABSENCE_GAP + _QUALITY_NOUN_LIST
    + r"|не\s*применим[а-я]*" + _QUALITY_GAP + r"элемент[а-я]*" + _QUALITY_GAP + r"нет"
    + ")" + _WORD_END)
_EVIDENCE_TARGET = r"(?:схем|оснастк|строп|паспорт|документ|ведомост|идентификатор|номер|тип|сведени|данн|подтверждени)[а-я]*"
_EVIDENCE_TARGET_PHRASE = _EVIDENCE_TARGET + r"(?:\s+строповк[а-я]*)?"
_QUALITY_REMAINDER_LABELS = re.compile(_WORD_START + "(?:" + _EVIDENCE_TARGET
    + r"|к|по|на|для|от|и|или|с|в|при)" + _WORD_END)
_ABSENCE_FILLER_PATTERN = re.compile(_WORD_START + _ABSENCE_QUALIFIER + _WORD_END)
_TARGET_ABSENCE_GAP = _EVIDENCE_SEPARATOR + "(?:" + _ABSENCE_QUALIFIER + _EVIDENCE_SEPARATOR + ")*"
_TARGETED_NET_PATTERN = re.compile(_WORD_START + r"(?:"
    + _EVIDENCE_TARGET_PHRASE + _TARGET_ABSENCE_GAP + _evidence_phrase_pattern("нет")
    + "|" + _evidence_phrase_pattern("нет") + _TARGET_ABSENCE_GAP + _EVIDENCE_TARGET_PHRASE
    + ")" + _WORD_END)
_FIELD_LABEL_PATTERNS = {
    field_id: re.compile(_WORD_START + "(?:" + "|".join(map(_evidence_phrase_pattern, labels)) + ")" + _WORD_END)
    for field_id, labels in _RIGGING_FIELD_LABELS.items()
}


def meaningful_evidence_text(value: object, *, field_id: str = "") -> bool:
    """Check identity and missing-data semantics in the selected field's scope."""
    if not isinstance(value, str):
        return False
    normalized = unicodedata.normalize("NFKC", value).casefold().replace("ё", "е")
    cleaned = "".join(c for c in normalized if c.isalnum())
    if not cleaned or cleaned in {"нет", "нд", "na", "none", "null", "no"}:
        return False
    if not field_id:
        # Approval names are not inspection statements; keep their strict
        # generic placeholder check without rigging quality allowances.
        return (_EVIDENCE_SENTINEL_PATTERN.search(normalized) is None
                and re.search(_WORD_START + _evidence_phrase_pattern("нет") + _WORD_END, normalized) is None)
    if field_id not in _FIELD_LABEL_PATTERNS:
        return False
    evidence, quality_comments = _QUALITY_COMMENT_PATTERN.subn(" ", normalized)
    if _EVIDENCE_SENTINEL_PATTERN.search(evidence) or _TARGETED_NET_PATTERN.search(evidence):
        return False
    identity = _FIELD_LABEL_PATTERNS[field_id].sub(" ", evidence)
    identity = _ABSENCE_FILLER_PATTERN.sub(" ", identity)
    if quality_comments:
        # A remark or its generic subject/field label does not identify a
        # particular type, sling or evidence document on its own.
        identity = _QUALITY_REMAINDER_LABELS.sub(" ", identity)
    cleaned = "".join(c for c in identity if c.isalnum())
    return bool(cleaned and cleaned not in {"нет", "нд", "na", "none", "null", "no"})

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
