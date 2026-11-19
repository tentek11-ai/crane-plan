from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from crane_plan.stability.domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityLimit,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
    VariantStabilityResult,
)
from crane_plan.stability.serialization import (
    ProtocolFreshness,
    StabilityProtocolMetadata,
    read_stability_protocol,
    validate_stability_protocol,
    write_stability_protocol,
)


def settings():
    return StabilitySettings((StabilityTolerance(
        StabilityParameter.LOAD_MASS, 100.0, "kg",
        StabilitySourceKind.PROJECT_DOCUMENT, "Ведомость, лист 2",
    ),))


def results():
    limit = StabilityLimit(
        StabilityParameter.LOAD_MASS, 1.2, 1.21, 0.01,
        120.0, 121.0, "kg", False, "CAPACITY", "OP-1", "K1",
        1120.0, 1125.0, 10,
    )
    return (VariantStabilityResult(
        "V1", AnalysisStatus.COMPLETE, GuaranteeLevel.CONSERVATIVE_INTERVAL,
        limit, (limit,), (), "a" * 64, "b" * 64,
    ),)


def metadata(**changes):
    values = {
        "stage1_sha256": "1" * 64,
        "catalog_digest": "2" * 64,
        "variant_fingerprints": (("V1", "3" * 64),),
        "algorithm_version": "STABILITY-1.0",
        "created_at": "2026-11-19T12:00:00+00:00",
    }
    values.update(changes)
    return StabilityProtocolMetadata(**values)


def test_deterministic_utf8_round_trip_and_checksums(tmp_path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_stability_protocol(first, settings(), results(), metadata())
    write_stability_protocol(second, settings(), results(), metadata())
    assert first.read_bytes() == second.read_bytes()
    assert "Ведомость" in first.read_text(encoding="utf-8")
    assert b"NaN" not in first.read_bytes() and b"Infinity" not in first.read_bytes()
    protocol = read_stability_protocol(first)
    assert protocol.settings == settings()
    assert protocol.results == results()
    assert len(protocol.input_sha256) == 64
    assert len(protocol.result_sha256) == 64
    assert protocol.metadata.created_at == "2026-11-19T12:00:00+00:00"


def test_project_discovers_optional_sidecar_without_project_schema_fields(tmp_path):
    from crane_plan.project_io import load_project_stability_protocol

    assert load_project_stability_protocol(tmp_path) is None
    target = tmp_path / "reports" / "stability_analysis.json"
    write_stability_protocol(target, settings(), results(), metadata())
    assert load_project_stability_protocol(tmp_path) == read_stability_protocol(target)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("stage1_sha256", "9" * 64),
        ("catalog_digest", "8" * 64),
        ("variant_fingerprints", {"V1": "7" * 64}),
        ("algorithm_version", "STABILITY-2.0"),
    ],
)
def test_freshness_detects_every_external_identity_change(tmp_path, field, value):
    path = tmp_path / "stability_analysis.json"
    write_stability_protocol(path, settings(), results(), metadata())
    protocol = read_stability_protocol(path)
    current = {
        "stage1_sha256": "1" * 64,
        "catalog_digest": "2" * 64,
        "variant_fingerprints": {"V1": "3" * 64},
        "algorithm_version": "STABILITY-1.0",
    }
    assert validate_stability_protocol(protocol, **current) is ProtocolFreshness.CURRENT
    current[field] = value
    assert validate_stability_protocol(protocol, **current) is ProtocolFreshness.STALE


def test_reader_rejects_invalid_json_and_tampered_hash(tmp_path):
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        read_stability_protocol(invalid)

    path = tmp_path / "stability_analysis.json"
    write_stability_protocol(path, settings(), results(), metadata())
    value = json.loads(path.read_text(encoding="utf-8"))
    value["results"][0]["variant_id"] = "TAMPERED"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError, match="Контроль"):
        read_stability_protocol(path)


def test_failed_atomic_replace_keeps_previous_file_and_removes_temporary(tmp_path, monkeypatch):
    from crane_plan.stability import serialization

    path = tmp_path / "stability_analysis.json"
    write_stability_protocol(path, settings(), results(), metadata())
    before = path.read_bytes()

    def fail_replace(*_args):
        raise OSError("disk failure")

    monkeypatch.setattr(serialization.os, "replace", fail_replace)
    with pytest.raises(OSError):
        write_stability_protocol(
            path, settings(), results(), metadata(created_at="2026-11-19T13:00:00+00:00"),
        )
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))


def test_invalid_non_finite_result_is_never_published(tmp_path):
    invalid_limit = replace(results()[0].joint_limit, measured_value=float("nan"))
    invalid_result = replace(
        results()[0], joint_limit=invalid_limit, individual_limits=(invalid_limit,),
    )
    path = tmp_path / "stability_analysis.json"
    with pytest.raises(ValueError):
        write_stability_protocol(path, settings(), (invalid_result,), metadata())
    assert not path.exists()

