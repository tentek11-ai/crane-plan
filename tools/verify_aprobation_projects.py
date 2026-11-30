"""Capture and verify the seven immutable CranePlan aprobation projects."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.accepted_release import resolve_accepted_release_inputs  # noqa: E402
from crane_plan.calculation_models import CatalogBundle  # noqa: E402
from crane_plan.engine.catalog import load_catalog_v3  # noqa: E402
from crane_plan.engine.domain import SourceKind, SourceLocator  # noqa: E402
from crane_plan.models import CraneConfiguration  # noqa: E402
from crane_plan.project_io import load_project  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _project_dirs(root: Path) -> tuple[Path, ...]:
    result = tuple(sorted(path.parent for path in root.glob("RCP-*/project.json")))
    if len(result) != 7:
        raise ValueError(f"Ожидалось 7 проектов, найдено {len(result)}")
    return result


def _placements(protocol: dict[str, object]) -> list[dict[str, object]]:
    catalog = {item["id"]: item for item in protocol["catalog"]}
    rows = []
    for stage in protocol["solution"]["stages"]:
        for item in stage["placements"]:
            config = catalog[item["configuration_id"]]
            rows.append({
                "crane_id": item["id"],
                "configuration_id": item["configuration_id"],
                "model": config["model"],
                "jib_length_m": config["jib_length_m"],
                "x_m": item["x_m"],
                "y_m": item["y_m"],
                "accepted_height_m": item["accepted_height_m"],
                "jib_bottom_m": item["jib_bottom_m"],
            })
    return rows


def capture(root: Path) -> dict[str, object]:
    projects = []
    for folder in _project_dirs(root):
        project_path = folder / "project.json"
        package_path = folder / "calculation" / "accepted-package.json"
        protocol_path = folder / "reports" / "calculation_protocol_v21.json"
        project = json.loads(project_path.read_text(encoding="utf-8"))
        package = json.loads(package_path.read_text(encoding="utf-8"))
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        checks = protocol["verification"]["checks"]
        projects.append({
            "id": folder.name.split(" — ", 1)[0],
            "folder_name": folder.name,
            "project_sha256": _sha256(project_path),
            "accepted_package_sha256": _sha256(package_path),
            "protocol_sha256": _sha256(protocol_path),
            "project_schema_version": project.get("schema_version"),
            "protocol_schema_version": protocol.get("schema_version"),
            "engine_version": protocol.get("algorithm_version"),
            "catalog_version": protocol.get("catalog_version"),
            "input_sha256": protocol.get("input_sha256"),
            "result_sha256": protocol.get("result_sha256"),
            "verification_status": protocol["verification"]["status"],
            "failed_check_count": sum(not bool(check["passed"]) for check in checks),
            "review_check_count": sum(bool(check.get("review_required")) for check in checks),
            "condition_codes": [check["code"] for check in checks if check.get("review_required")],
            "condition_reasons": [check.get("measured_value") for check in checks if check.get("review_required")],
            "selected_variant_id": package["canonical"]["selected_id"],
            "canonical_sha256": package["canonical"]["canonical_sha256"],
            "placements": _placements(protocol),
        })
    return {
        "baseline_release": "3.4.5",
        "engine_version": "3.2.7",
        "project_count": len(projects),
        "projects": projects,
    }


def _catalog_bundle() -> CatalogBundle:
    catalog_path = ROOT / "02_processed_data" / "cranes" / "crane_configurations_v3.json"
    rules_path = ROOT / "02_processed_data" / "regulations" / "fnp_461_rules.json"
    verified = tuple(load_catalog_v3(catalog_path))
    optimizer = tuple(
        CraneConfiguration(
            id=config.id,
            model=config.model,
            priority=config.priority,
            jib_length_m=config.jib_length_m,
            max_capacity_kg=max(point.capacity_kg for point in config.capacity_curve),
            max_free_standing_hook_height_m=config.max_free_standing_hook_height_m,
            capacity_curve=tuple((point.radius_m, point.capacity_kg) for point in config.capacity_curve),
            source=(
                f"PASSPORT: {config.source.document_id}; {config.source.locator}; "
                f"SHA-256 {config.source.sha256}"
            ),
        )
        for config in verified
    )
    digest = hashlib.sha256(catalog_path.read_bytes() + b"\0" + rules_path.read_bytes()).hexdigest()
    normative = SourceLocator(
        SourceKind.NORMATIVE,
        "Приказ Ростехнадзора от 26.11.2020 № 461",
        "пункты 156, 164; приложение № 2, пункт 1, таблица 1",
        note="Локальная проверенная запись правил Stage 1",
        sha256=_sha256(rules_path),
    )
    return CatalogBundle(optimizer, verified, digest, (normative,))


def verify(root: Path, baseline: dict[str, object]) -> dict[str, object]:
    current = capture(root)
    expected_by_id = {item["id"]: item for item in baseline["projects"]}
    current_by_id = {item["id"]: item for item in current["projects"]}
    comparisons = []
    catalog = _catalog_bundle()
    immutable_fields = (
        "accepted_package_sha256", "protocol_sha256", "engine_version",
        "catalog_version", "input_sha256", "result_sha256", "verification_status",
        "failed_check_count", "review_check_count", "condition_codes",
        "condition_reasons", "selected_variant_id", "canonical_sha256", "placements",
    )
    for project_id in sorted(expected_by_id):
        expected = expected_by_id[project_id]
        actual = current_by_id[project_id]
        differences = [name for name in immutable_fields if actual.get(name) != expected.get(name)]
        folder = root / actual["folder_name"]
        resolved = resolve_accepted_release_inputs(folder, load_project(folder), catalog)
        runtime_placements = [
            {
                "model": item.model,
                "jib_length_m": item.jib_length_m,
                "x_m": item.x,
                "y_m": item.y,
                "accepted_height_m": item.accepted_crane_height_m,
            }
            for item in resolved.scenario.placements
        ]
        baseline_runtime = [
            {key: row[key] for key in runtime_placements[0]}
            for row in expected["placements"]
        ] if runtime_placements else []
        if runtime_placements != baseline_runtime:
            differences.append("runtime_placements")
        if resolved.verification.status.value not in {"VERIFIED_WITH_CONDITIONS", "VALID_WITH_CONDITIONS"}:
            differences.append("runtime_verification_status")
        comparisons.append({
            "id": project_id,
            "passed": not differences,
            "differences": differences,
            "runtime_status": resolved.verification.status.value,
            "runtime_release_allowed": resolved.verification.release_allowed,
            **({"expected_placements": baseline_runtime, "runtime_placements": runtime_placements}
               if "runtime_placements" in differences else {}),
        })
    return {
        "release_under_test": "3.4.6",
        "project_count": len(comparisons),
        "passed": all(item["passed"] for item in comparisons),
        "comparisons": comparisons,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--projects", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.mode == "capture":
        result = capture(args.projects)
    else:
        if args.baseline is None:
            raise SystemExit("--baseline is required for verify")
        result = verify(args.projects, json.loads(args.baseline.read_text(encoding="utf-8")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "passed": result.get("passed", True)}, ensure_ascii=False))
    return 0 if result.get("passed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
