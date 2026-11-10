"""Canonical, tamper-evident boundary between Stage 1 and Stage 2."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from dataclasses import asdict, is_dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Iterable, Mapping
from uuid import uuid4

from .calculation_models import (
    CalculationPackage,
    CalculationSettings,
    RankedVariant,
    SheetArtifact,
)
from .models import ProjectInput, RestrictedZone


PACKAGE_SCHEMA_VERSION = 1


def _require_mapping(value, label: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    return value


def _require_sequence(value, label: str) -> list | tuple:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{label} must be an array")
    return value


def _require_fields(value: Mapping, fields: Iterable[str], label: str) -> None:
    missing = [field for field in fields if field not in value]
    if missing:
        raise ValueError(f"{label}: missing fields {', '.join(missing)}")


def _validate_snapshot(snapshot) -> None:
    snapshot = _require_mapping(snapshot, "snapshot")
    _require_fields(
        snapshot,
        ("snapshot_schema", "catalog_digest", "settings", "vertical", "site", "loads",
         "work_points", "operation", "tie_inputs", "calibration"),
        "snapshot",
    )
    if snapshot["snapshot_schema"] != 1 or not isinstance(snapshot["catalog_digest"], str) or not snapshot["catalog_digest"].strip():
        raise ValueError("snapshot schema/catalog_digest is invalid")
    settings = _require_mapping(snapshot["settings"], "snapshot.settings")
    _require_fields(settings, ("grid_step_m", "local_step_m", "jib_step_m", "time_limit_s", "seed", "priority", "fixed_assignments"), "snapshot.settings")
    _require_sequence(settings["fixed_assignments"], "snapshot.settings.fixed_assignments")
    vertical = _require_mapping(snapshot["vertical"], "snapshot.vertical")
    _require_fields(vertical, ("pit_bottom_m", "parapet_m", "floors", "section_building_contour"), "snapshot.vertical")
    _require_sequence(vertical["section_building_contour"], "snapshot.vertical.section_building_contour")
    site = _require_mapping(snapshot["site"], "snapshot.site")
    _require_fields(
        site,
        ("boundary", "building", "restricted_zones", "unloading_zone", "storage_zones",
         "min_crane_to_building_m", "max_crane_to_building_m"),
        "snapshot.site",
    )
    for key in ("boundary", "building", "restricted_zones", "unloading_zone", "storage_zones"):
        _require_sequence(site[key], f"snapshot.site.{key}")
    for index, zone in enumerate(site["restricted_zones"]):
        zone = _require_mapping(zone, f"snapshot.site.restricted_zones[{index}]")
        _require_fields(zone, ("id", "kind", "polygon", "height_m", "horizontal_clearance_m", "verified", "source_refs"), f"snapshot.site.restricted_zones[{index}]")
        _require_sequence(zone["polygon"], f"snapshot.site.restricted_zones[{index}].polygon")
        _require_sequence(zone["source_refs"], f"snapshot.site.restricted_zones[{index}].source_refs")
    loads = _require_sequence(snapshot["loads"], "snapshot.loads")
    work_points = _require_sequence(snapshot["work_points"], "snapshot.work_points")
    for index, load in enumerate(loads):
        load = _require_mapping(load, f"snapshot.loads[{index}]")
        _require_fields(load, ("name", "load_kg", "rigging_kg", "length_m", "width_m", "height_m", "lifts", "active"), f"snapshot.loads[{index}]")
    for index, point in enumerate(work_points):
        point = _require_mapping(point, f"snapshot.work_points[{index}]")
        _require_fields(point, ("x", "y", "level_m", "load_index", "critical_load_indices"), f"snapshot.work_points[{index}]")
        _require_sequence(point["critical_load_indices"], f"snapshot.work_points[{index}].critical_load_indices")
    operation = _require_mapping(snapshot["operation"], "snapshot.operation")
    _require_fields(operation, ("hours_per_day", "utilization", "route_angle_step_deg", "route_radius_step_m", "vertical_clearance_m"), "snapshot.operation")
    ties = _require_mapping(snapshot["tie_inputs"], "snapshot.tie_inputs")
    _require_fields(ties, ("tie_ins_possible", "tie_length_m", "tie_angle_deg", "floors", "section_building_contour"), "snapshot.tie_inputs")
    _require_sequence(ties["section_building_contour"], "snapshot.tie_inputs.section_building_contour")
    calibration = _require_mapping(snapshot["calibration"], "snapshot.calibration")
    _require_fields(calibration, ("plan_m_per_pixel", "plan_crop_box", "section_m_per_pixel", "section_crop_box"), "snapshot.calibration")
    _require_sequence(calibration["plan_crop_box"], "snapshot.calibration.plan_crop_box")
    _require_sequence(calibration["section_crop_box"], "snapshot.calibration.section_crop_box")
    _canonical_bytes(snapshot)


def _validate_ranked_variants(ranked_variants) -> None:
    ranked_variants = _require_sequence(ranked_variants, "ranked_variants")
    if not ranked_variants:
        raise ValueError("ranked_variants must not be empty")
    for index, item in enumerate(ranked_variants):
        item = _require_mapping(item, f"ranked_variants[{index}]")
        _require_fields(item, ("candidate_id", "candidate", "metrics", "rank", "selection_explanation"), f"ranked_variants[{index}]")
        if not isinstance(item["candidate_id"], str) or not item["candidate_id"].strip():
            raise ValueError(f"ranked_variants[{index}].candidate_id is invalid")
        candidate = _require_mapping(item["candidate"], f"ranked_variants[{index}].candidate")
        _require_fields(candidate, ("status", "placements", "reasons", "warnings", "operation_assignment_slots", "stage1_release_verified"), f"ranked_variants[{index}].candidate")
        _require_sequence(candidate["placements"], f"ranked_variants[{index}].candidate.placements")
        _require_sequence(candidate["reasons"], f"ranked_variants[{index}].candidate.reasons")
        _require_sequence(candidate["warnings"], f"ranked_variants[{index}].candidate.warnings")
        _require_mapping(candidate["operation_assignment_slots"], f"ranked_variants[{index}].candidate.operation_assignment_slots")
        for placement_index, placement in enumerate(candidate["placements"]):
            placement = _require_mapping(placement, f"ranked_variants[{index}].candidate.placements[{placement_index}]")
            _require_fields(placement, ("crane_id", "model", "x", "y", "jib_length_m", "accepted_crane_height_m", "tie_in_levels_m", "tie_in_stage_sections"), f"ranked_variants[{index}].candidate.placements[{placement_index}]")
            _require_sequence(placement["tie_in_levels_m"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_levels_m")
            _require_sequence(placement["tie_in_stage_sections"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_stage_sections")
        metrics = _require_mapping(item["metrics"], f"ranked_variants[{index}].metrics")
        _require_fields(metrics, ("priority", "weights", "raw", "normalized", "weighted", "total_score", "commercial_cost_available", "cost_basis", "cost_note"), f"ranked_variants[{index}].metrics")
        _require_sequence(metrics["weights"], f"ranked_variants[{index}].metrics.weights")
        for key in ("raw", "normalized", "weighted"):
            _require_mapping(metrics[key], f"ranked_variants[{index}].metrics.{key}")
    _canonical_bytes(ranked_variants)


def _validate_checks(checks) -> None:
    checks = _require_sequence(checks, "checks")
    for index, check in enumerate(checks):
        check = _require_mapping(check, f"checks[{index}]")
        if not isinstance(check.get("code"), str) or not check["code"].strip():
            raise ValueError(f"checks[{index}].code is invalid")
        if "status" not in check and "passed" not in check:
            raise ValueError(f"checks[{index}] requires status or passed")
    _canonical_bytes(checks)


def _valid_sha(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _validate_sheets(sheets) -> None:
    sheets = _require_sequence(sheets, "sheets")
    if not sheets:
        raise ValueError("sheets must not be empty")
    roles: list[str] = []
    for index, sheet in enumerate(sheets):
        if not isinstance(sheet, SheetArtifact):
            raise ValueError(f"sheets[{index}] is invalid")
        if not sheet.logical_role.strip() or not sheet.path or not _valid_sha(sheet.sha256) or not isinstance(sheet.size_bytes, int) or sheet.size_bytes < 0:
            raise ValueError(f"sheets[{index}] is invalid")
        roles.append(sheet.logical_role)
    if len(set(roles)) != len(roles):
        raise ValueError("sheet roles must be unique")


def _validate_package_structure(package: CalculationPackage) -> None:
    if not isinstance(package, CalculationPackage):
        raise ValueError("calculation package type is invalid")
    _validate_snapshot(package.input_snapshot)
    _validate_ranked_variants(package.ranked_variants)
    _validate_checks(package.checks)
    _validate_sheets(package.sheets)
    if not isinstance(package.selected_id, str) or not package.selected_id.strip():
        raise ValueError("selected_id is invalid")
    if not isinstance(package.algorithm_version, str) or not package.algorithm_version.strip():
        raise ValueError("algorithm_version is invalid")
    if not isinstance(package.catalog_digest, str) or not package.catalog_digest.strip():
        raise ValueError("catalog_digest is invalid")
    for label, value in (("input_sha256", package.input_sha256), ("canonical_sha256", package.canonical_sha256), ("sheet_manifest_sha256", package.sheet_manifest_sha256)):
        if not _valid_sha(value):
            raise ValueError(f"{label} is invalid")
    envelope = _require_mapping(package.envelope, "envelope")
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in envelope.items()):
        raise ValueError("envelope values must be strings")


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Canonical calculation values must be finite")
        if value == 0.0:
            return 0.0
        return float(format(value, ".15g"))
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise ValueError(f"Unsupported canonical value: {type(value).__name__}")


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        _plain(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zone_snapshot(zone: RestrictedZone) -> dict[str, object]:
    return {
        "id": zone.id,
        "kind": zone.kind.value,
        "polygon": zone.polygon,
        "height_m": zone.height_m,
        "horizontal_clearance_m": zone.horizontal_clearance_m,
        "verified": zone.verified,
        "source_refs": zone.source_refs,
    }


def canonical_input_snapshot(
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
) -> dict[str, object]:
    """Return only inputs that can alter the Stage 1 engineering result."""
    if not str(catalog_digest).strip():
        raise ValueError("catalog_digest is required")
    site = project.site
    snapshot = {
        "snapshot_schema": 1,
        "catalog_digest": str(catalog_digest),
        "settings": asdict(settings),
        "vertical": {
            "pit_bottom_m": project.pit_bottom_m,
            "parapet_m": project.parapet_m,
            "floors": project.floors,
            "section_building_contour": project.section_building_contour,
        },
        "site": {
            "boundary": site.boundary,
            "building": site.building,
            "restricted_zones": [_zone_snapshot(zone) for zone in site.restricted_zones],
            "unloading_zone": site.unloading_zone,
            "storage_zones": site.storage_zones,
            "min_crane_to_building_m": site.min_crane_to_building_m,
            "max_crane_to_building_m": site.max_crane_to_building_m,
        },
        "loads": [asdict(load) for load in project.loads],
        "work_points": [asdict(point) for point in project.work_points],
        "operation": {
            "hours_per_day": project.hours_per_day,
            "utilization": project.utilization,
            "protective_screen_possible": project.protective_screen_possible,
            "commercial_offer_present": project.commercial_offer_present,
            "commercial_offer_daily_cost": project.commercial_offer_daily_cost,
            "restricted_zones_confirmed": project.restricted_zones_confirmed,
            "loads_verified": project.loads_verified,
            "route_angle_step_deg": project.route_angle_step_deg,
            "route_radius_step_m": project.route_radius_step_m,
            "vertical_clearance_m": project.vertical_clearance_m,
        },
        "tie_inputs": {
            "tie_ins_possible": project.tie_ins_possible,
            "tie_length_m": project.tie_length_m,
            "tie_angle_deg": project.tie_angle_deg,
            "floors": project.floors,
            "section_building_contour": project.section_building_contour,
        },
        "calibration": {
            "plan_origin_x_px": project.plan_origin_x_px,
            "plan_origin_y_px": project.plan_origin_y_px,
            "plan_m_per_pixel": project.plan_m_per_pixel,
            "plan_crop_box": project.plan_crop_box,
            "section_origin_x_px": project.section_origin_x_px,
            "section_origin_y_px": project.section_origin_y_px,
            "section_axis_dx": project.section_axis_dx,
            "section_axis_dy": project.section_axis_dy,
            "section_m_per_pixel": project.section_m_per_pixel,
            "section_crop_box": project.section_crop_box,
        },
    }
    normalized = _plain(snapshot)
    _validate_snapshot(normalized)
    return normalized


def _ranked_snapshot(item: RankedVariant) -> dict[str, object]:
    if not isinstance(item, RankedVariant):
        raise ValueError("ranked variant must be RankedVariant")
    return _plain({
        "candidate_id": item.candidate_id,
        "candidate": item.candidate,
        "metrics": item.metrics,
        "rank": item.rank,
        "selection_explanation": item.selection_explanation,
    })


def _sheet_items(sheet_files) -> list[tuple[str, Path]]:
    if isinstance(sheet_files, Mapping):
        result = [(str(role), Path(path)) for role, path in sheet_files.items()]
    else:
        result = [(Path(path).stem, Path(path)) for path in sheet_files]
    result.sort(key=lambda item: item[0])
    if len({role for role, _ in result}) != len(result):
        raise ValueError("Sheet logical roles must be unique")
    return result


def _calculation_block(
    snapshot: dict[str, object],
    ranked_variants: Iterable[dict[str, object]],
    selected_id: str,
    checks: Iterable[dict[str, object]],
    algorithm_version: str,
) -> dict[str, object]:
    return {
        "input_snapshot": snapshot,
        "ranked_variants": list(ranked_variants),
        "selected_id": selected_id,
        "checks": list(checks),
        "algorithm_version": algorithm_version,
    }


def _manifest(sheets: Iterable[SheetArtifact]) -> list[dict[str, object]]:
    return [
        {"logical_role": sheet.logical_role, "sha256": sheet.sha256, "size_bytes": sheet.size_bytes}
        for sheet in sorted(sheets, key=lambda item: item.logical_role)
    ]


def build_calculation_package(
    snapshot: dict[str, object],
    ranked: Iterable[RankedVariant],
    selected_id: str,
    checks,
    sheet_files,
    algorithm_version: str,
) -> CalculationPackage:
    if not str(algorithm_version).strip():
        raise ValueError("algorithm_version is required")
    normalized_snapshot = _plain(snapshot)
    _validate_snapshot(normalized_snapshot)
    catalog_digest = str(normalized_snapshot.get("catalog_digest", ""))
    if not catalog_digest:
        raise ValueError("snapshot catalog_digest is required")
    ranked_snapshots = tuple(_ranked_snapshot(item) for item in ranked)
    _validate_ranked_variants(ranked_snapshots)
    ids = [str(item.get("candidate_id", "")) for item in ranked_snapshots]
    if not selected_id or ids.count(selected_id) != 1:
        raise ValueError("selected_id must identify exactly one ranked variant")
    normalized_checks = tuple(_plain(item) for item in checks)
    _validate_checks(normalized_checks)
    sheets: list[SheetArtifact] = []
    for role, path in _sheet_items(sheet_files):
        if not role.strip() or not path.is_file():
            raise ValueError(f"Stage 1 sheet is missing: {role}")
        sheets.append(SheetArtifact(role, str(path.resolve()), _sha256_file(path), path.stat().st_size))
    input_sha = _sha256_bytes(_canonical_bytes(normalized_snapshot))
    block = _calculation_block(
        normalized_snapshot, ranked_snapshots, selected_id, normalized_checks, str(algorithm_version)
    )
    canonical_sha = _sha256_bytes(_canonical_bytes(block))
    manifest_sha = _sha256_bytes(_canonical_bytes(_manifest(sheets)))
    package = CalculationPackage(
        PACKAGE_SCHEMA_VERSION,
        normalized_snapshot,
        input_sha,
        ranked_snapshots,
        selected_id,
        normalized_checks,
        str(algorithm_version),
        catalog_digest,
        canonical_sha,
        tuple(sheets),
        manifest_sha,
        {},
    )
    _validate_package_structure(package)
    return package


def _package_dict(package: CalculationPackage) -> dict[str, object]:
    return {
        "schema_version": package.schema_version,
        "canonical": {
            "input_snapshot": package.input_snapshot,
            "input_sha256": package.input_sha256,
            "ranked_variants": list(package.ranked_variants),
            "selected_id": package.selected_id,
            "checks": list(package.checks),
            "algorithm_version": package.algorithm_version,
            "catalog_digest": package.catalog_digest,
            "canonical_sha256": package.canonical_sha256,
        },
        "sheets": [asdict(sheet) for sheet in package.sheets],
        "sheet_manifest_sha256": package.sheet_manifest_sha256,
        "envelope": package.envelope,
    }


def _sheet_path(sheet: SheetArtifact, base_dir: Path | None = None) -> Path:
    path = Path(sheet.path)
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    return path


def _integrity_errors(
    package: CalculationPackage,
    *,
    verify_files: bool = True,
    base_dir: Path | None = None,
) -> list[str]:
    errors: list[str] = []
    try:
        _validate_package_structure(package)
        if package.schema_version != PACKAGE_SCHEMA_VERSION:
            errors.append("unsupported schema")
        if package.catalog_digest != str(package.input_snapshot.get("catalog_digest", "")):
            errors.append("catalog digest mismatch")
        if package.input_sha256 != _sha256_bytes(_canonical_bytes(package.input_snapshot)):
            errors.append("input digest mismatch")
        block = _calculation_block(
            package.input_snapshot, package.ranked_variants, package.selected_id,
            package.checks, package.algorithm_version,
        )
        if package.canonical_sha256 != _sha256_bytes(_canonical_bytes(block)):
            errors.append("canonical digest mismatch")
        ids = [str(item["candidate_id"]) for item in package.ranked_variants]
        if ids.count(package.selected_id) != 1:
            errors.append("selected variant mismatch")
        roles = [sheet.logical_role for sheet in package.sheets]
        if not roles or len(set(roles)) != len(roles):
            errors.append("sheet role mismatch")
        if package.sheet_manifest_sha256 != _sha256_bytes(_canonical_bytes(_manifest(package.sheets))):
            errors.append("sheet manifest mismatch")
        if verify_files:
            for sheet in package.sheets:
                path = _sheet_path(sheet, base_dir)
                if not path.is_file():
                    errors.append(f"missing sheet {sheet.logical_role}")
                elif path.stat().st_size != sheet.size_bytes or _sha256_file(path) != sheet.sha256:
                    errors.append(f"sheet digest mismatch {sheet.logical_role}")
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        errors.append("malformed canonical content")
    return errors


def package_status(
    package: CalculationPackage,
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
    algorithm_version: str,
) -> str:
    if _integrity_errors(package):
        return "CORRUPT"
    current = canonical_input_snapshot(project, settings, catalog_digest)
    if (
        package.algorithm_version != algorithm_version
        or package.catalog_digest != catalog_digest
        or package.input_sha256 != _sha256_bytes(_canonical_bytes(current))
    ):
        return "STALE"
    return "CURRENT"


def _archive_path(target: Path) -> Path:
    for index in range(1, 10000):
        candidate = target.with_name(f"{target.stem}.archive.{index:03d}{target.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("Calculation package archive limit exceeded")


def _portable_package(target: Path, package: CalculationPackage) -> CalculationPackage:
    artifact_dir = target.parent / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    portable: list[SheetArtifact] = []
    for sheet in package.sheets:
        source = _sheet_path(sheet)
        suffix = source.suffix.lower() or ".bin"
        destination = artifact_dir / f"{sheet.sha256}{suffix}"
        if destination.exists():
            if destination.stat().st_size != sheet.size_bytes or _sha256_file(destination) != sheet.sha256:
                raise ValueError(f"Immutable sheet artifact is corrupt: {sheet.logical_role}")
        else:
            temporary = artifact_dir / f".{destination.name}.{uuid4().hex}.tmp"
            try:
                shutil.copy2(source, temporary)
                if temporary.stat().st_size != sheet.size_bytes or _sha256_file(temporary) != sheet.sha256:
                    raise ValueError(f"Sheet changed while packaging: {sheet.logical_role}")
                temporary.replace(destination)
            finally:
                if temporary.exists():
                    temporary.unlink()
        relative = destination.relative_to(target.parent).as_posix()
        portable.append(replace(sheet, path=relative))
    result = replace(package, sheets=tuple(portable))
    if _integrity_errors(result, base_dir=target.parent):
        raise ValueError("Cannot persist calculation package artifacts")
    return result


def save_calculation_package(path: Path, package: CalculationPackage) -> None:
    target = Path(path)
    if _integrity_errors(package):
        raise ValueError("Cannot save a corrupt calculation package")
    target.parent.mkdir(parents=True, exist_ok=True)
    portable_package = _portable_package(target, package)
    serialized = json.dumps(
        _plain(_package_dict(portable_package)), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False,
    )
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(serialized, encoding="utf-8")
        if target.exists():
            shutil.copy2(target, _archive_path(target))
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_calculation_package(path: Path) -> CalculationPackage:
    source = Path(path)
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid calculation package JSON") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != PACKAGE_SCHEMA_VERSION:
        raise ValueError("Unsupported calculation package schema")
    try:
        canonical = _require_mapping(raw["canonical"], "canonical")
        sheets = tuple(SheetArtifact(**item) for item in raw["sheets"])
        package = CalculationPackage(
            int(raw["schema_version"]),
            canonical["input_snapshot"],
            str(canonical["input_sha256"]),
            tuple(canonical["ranked_variants"]),
            str(canonical["selected_id"]),
            tuple(canonical["checks"]),
            str(canonical["algorithm_version"]),
            str(canonical["catalog_digest"]),
            str(canonical["canonical_sha256"]),
            sheets,
            str(raw["sheet_manifest_sha256"]),
            dict(raw.get("envelope", {})),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Malformed calculation package") from exc
    if _integrity_errors(package, base_dir=source.parent):
        raise ValueError("Corrupt calculation package")
    resolved_sheets = tuple(
        replace(sheet, path=str(_sheet_path(sheet, source.parent).resolve()))
        for sheet in package.sheets
    )
    return replace(package, sheets=resolved_sheets)
