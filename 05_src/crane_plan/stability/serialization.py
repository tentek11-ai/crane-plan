"""Deterministic, atomic persistence for optional stability protocols."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Mapping
from uuid import uuid4

from .domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityLimit,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
    VariantStabilityResult,
)


PROTOCOL_SCHEMA_VERSION = 1


class ProtocolFreshness(str, Enum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    CORRUPT = "CORRUPT"


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _canonical_bytes(value) -> bytes:
    try:
        text = json.dumps(
            _plain(value), ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Протокол содержит недопустимое числовое или структурное значение") from exc
    return (text + "\n").encode("utf-8")


def _digest(value) -> str:
    return sha256(_canonical_bytes(value)).hexdigest()


def _normalize_fingerprints(value) -> tuple[tuple[str, str], ...]:
    items = value.items() if isinstance(value, Mapping) else value
    normalized = tuple(sorted((str(key), str(digest)) for key, digest in items))
    if len({key for key, _ in normalized}) != len(normalized):
        raise ValueError("Идентификаторы вариантов в протоколе не должны повторяться")
    return normalized


@dataclass(frozen=True)
class StabilityProtocolMetadata:
    stage1_sha256: str
    catalog_digest: str
    variant_fingerprints: tuple[tuple[str, str], ...]
    algorithm_version: str
    created_at: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "variant_fingerprints", _normalize_fingerprints(self.variant_fingerprints),
        )
        try:
            timestamp = datetime.fromisoformat(self.created_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Дата протокола должна быть в формате ISO 8601") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() != timezone.utc.utcoffset(timestamp):
            raise ValueError("Дата протокола должна быть задана в UTC")
        if not self.stage1_sha256 or not self.catalog_digest or not self.algorithm_version:
            raise ValueError("Метаданные протокола неполны")

    def to_dict(self) -> dict[str, object]:
        return {
            "stage1_sha256": self.stage1_sha256,
            "catalog_digest": self.catalog_digest,
            "variant_fingerprints": {
                key: value for key, value in self.variant_fingerprints
            },
            "algorithm_version": self.algorithm_version,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class StabilityProtocol:
    metadata: StabilityProtocolMetadata
    settings: StabilitySettings
    results: tuple[VariantStabilityResult, ...]
    input_sha256: str
    result_sha256: str


def _input_payload(metadata: StabilityProtocolMetadata, settings: StabilitySettings):
    return {"metadata": metadata.to_dict(), "settings": settings.to_dict()}


def _result_payload(input_sha256: str, results: tuple[VariantStabilityResult, ...]):
    return {
        "input_sha256": input_sha256,
        "results": [item.to_dict() for item in results],
    }


def _protocol_dict(protocol: StabilityProtocol) -> dict[str, object]:
    return {
        "schema_version": PROTOCOL_SCHEMA_VERSION,
        "metadata": protocol.metadata.to_dict(),
        "settings": protocol.settings.to_dict(),
        "results": [item.to_dict() for item in protocol.results],
        "input_sha256": protocol.input_sha256,
        "result_sha256": protocol.result_sha256,
    }


def _build_protocol(
    settings: StabilitySettings,
    results: tuple[VariantStabilityResult, ...],
    metadata: StabilityProtocolMetadata,
) -> StabilityProtocol:
    input_digest = _digest(_input_payload(metadata, settings))
    result_digest = _digest(_result_payload(input_digest, results))
    return StabilityProtocol(metadata, settings, results, input_digest, result_digest)


def _parse_limit(value) -> StabilityLimit | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Недопустимая запись предела устойчивости")
    return StabilityLimit(
        StabilityParameter(value["parameter"]),
        value.get("last_pass_alpha"), value.get("first_fail_alpha"),
        value.get("accuracy_alpha"), value.get("absolute_last_pass"),
        value.get("absolute_first_fail"), str(value.get("unit", "")),
        bool(value.get("lower_bound_only", False)),
        str(value.get("critical_code", "")),
        str(value.get("critical_operation_id", "")),
        str(value.get("critical_crane_id", "")),
        value.get("measured_value"), value.get("limit_value"),
        int(value.get("evaluation_count", 0)),
    )


def _parse_settings(value) -> StabilitySettings:
    if not isinstance(value, dict):
        raise ValueError("Недопустимые настройки анализа")
    tolerances = tuple(StabilityTolerance(
        StabilityParameter(item["parameter"]), item["value"], item["unit"],
        StabilitySourceKind(item["source_kind"]), item["source_note"],
        bool(item.get("enabled", True)),
    ) for item in value.get("tolerances", ()))
    return StabilitySettings(
        tolerances,
        alpha_max=value.get("alpha_max", 2.0),
        alpha_tolerance=value.get("alpha_tolerance", 0.01),
        max_iterations=value.get("max_iterations", 24),
        axis_direction_count=value.get("axis_direction_count", 8),
    )


def _parse_result(value) -> VariantStabilityResult:
    if not isinstance(value, dict):
        raise ValueError("Недопустимый результат варианта")
    return VariantStabilityResult(
        str(value["variant_id"]), AnalysisStatus(value["status"]),
        GuaranteeLevel(value["guarantee_level"]),
        _parse_limit(value.get("joint_limit")),
        tuple(_parse_limit(item) for item in value.get("individual_limits", ())),
        tuple(str(item) for item in value.get("messages", ())),
        str(value.get("input_sha256", "")), str(value.get("result_sha256", "")),
        str(value.get("algorithm_version", "STABILITY-1.0")),
    )


def _parse_metadata(value) -> StabilityProtocolMetadata:
    if not isinstance(value, dict):
        raise ValueError("Недопустимые метаданные протокола")
    return StabilityProtocolMetadata(
        str(value["stage1_sha256"]), str(value["catalog_digest"]),
        _normalize_fingerprints(value.get("variant_fingerprints", {})),
        str(value["algorithm_version"]), str(value["created_at"]),
    )


def read_stability_protocol(path: Path) -> StabilityProtocol:
    """Read and cryptographically validate a complete protocol."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
        value = json.loads(
            raw,
            parse_constant=lambda token: (_ for _ in ()).throw(
                ValueError(f"Недопустимая константа {token}")
            ),
        )
        if not isinstance(value, dict) or value.get("schema_version") != PROTOCOL_SCHEMA_VERSION:
            raise ValueError("Неподдерживаемая схема протокола")
        metadata = _parse_metadata(value["metadata"])
        settings = _parse_settings(value["settings"])
        results = tuple(_parse_result(item) for item in value.get("results", ()))
        protocol = StabilityProtocol(
            metadata, settings, results,
            str(value["input_sha256"]), str(value["result_sha256"]),
        )
    except (KeyError, TypeError, json.JSONDecodeError, UnicodeError, OSError, ValueError) as exc:
        if isinstance(exc, ValueError) and "контроль" in str(exc):
            raise
        raise ValueError("Файл протокола устойчивости повреждён") from exc
    expected = _build_protocol(protocol.settings, protocol.results, protocol.metadata)
    if (
        protocol.input_sha256 != expected.input_sha256
        or protocol.result_sha256 != expected.result_sha256
    ):
        raise ValueError("Контрольная сумма протокола устойчивости не совпадает")
    return protocol


def write_stability_protocol(
    path: Path,
    settings: StabilitySettings,
    results: tuple[VariantStabilityResult, ...],
    metadata: StabilityProtocolMetadata,
) -> Path:
    """Validate a sibling temporary file, then atomically publish it."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    protocol = _build_protocol(settings, tuple(results), metadata)
    encoded = _canonical_bytes(_protocol_dict(protocol))
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        read_stability_protocol(temporary)
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target


def validate_stability_protocol(
    protocol: StabilityProtocol,
    *,
    stage1_sha256: str,
    catalog_digest: str,
    variant_fingerprints,
    algorithm_version: str,
) -> ProtocolFreshness:
    """Separate protocol integrity from current engineering identity."""
    expected = _build_protocol(protocol.settings, protocol.results, protocol.metadata)
    if (
        protocol.input_sha256 != expected.input_sha256
        or protocol.result_sha256 != expected.result_sha256
    ):
        return ProtocolFreshness.CORRUPT
    current_fingerprints = _normalize_fingerprints(variant_fingerprints)
    if (
        protocol.metadata.stage1_sha256 != stage1_sha256
        or protocol.metadata.catalog_digest != catalog_digest
        or protocol.metadata.variant_fingerprints != current_fingerprints
        or protocol.metadata.algorithm_version != algorithm_version
    ):
        return ProtocolFreshness.STALE
    return ProtocolFreshness.CURRENT

