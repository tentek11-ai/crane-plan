"""Run reproducible, priority-neutral Stage 1 comparison for seven projects."""

from __future__ import annotations

import argparse
import csv
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
from typing import Iterable, Sequence


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.calculation_models import CalculationSettings, CatalogBundle  # noqa: E402
from crane_plan.engine.catalog import load_catalog_v3  # noqa: E402
from crane_plan.engine.domain import SourceKind, SourceLocator  # noqa: E402
from crane_plan.models import CraneConfiguration  # noqa: E402
from crane_plan.project_io import load_project  # noqa: E402
from crane_plan.stage1_workflow import load_accepted_stage1_settings, run_stage1  # noqa: E402


CSV_FIELDS = (
    "project_id", "variant_id", "rank", "model", "decision", "reason",
    "score", "crane_count", "configuration_ids", "catalog_digest",
    "algorithm_version", "seed",
)


def research_catalog_bundle(root: Path = ROOT) -> CatalogBundle:
    catalog_path = root / "02_processed_data/cranes/crane_configurations_research_v3.json"
    rules_path = root / "02_processed_data/regulations/fnp_461_rules.json"
    verified = tuple(replace(item, priority=0) for item in load_catalog_v3(catalog_path))
    optimizer = tuple(
        CraneConfiguration(
            id=item.id,
            model=item.model,
            priority=0,
            jib_length_m=item.jib_length_m,
            max_capacity_kg=max(point.capacity_kg for point in item.capacity_curve),
            max_free_standing_hook_height_m=item.max_free_standing_hook_height_m,
            capacity_curve=tuple(
                (point.radius_m, point.capacity_kg) for point in item.capacity_curve
            ),
            source=(
                f"PASSPORT: {item.source.document_id}; {item.source.locator}; "
                f"SHA-256 {item.source.sha256}"
            ),
        )
        for item in verified
    )
    digest = hashlib.sha256(
        b"\0".join((catalog_path.read_bytes(), rules_path.read_bytes()))
    ).hexdigest()
    normative = SourceLocator(
        SourceKind.NORMATIVE,
        "Приказ Ростехнадзора от 26.11.2020 № 461",
        "пункты 156, 164; приложение № 2, пункт 1, таблица 1",
        note="Локальная проверенная запись правил Stage 1",
        sha256=hashlib.sha256(rules_path.read_bytes()).hexdigest(),
    )
    return CatalogBundle(optimizer, verified, digest, (normative,))


def _decision(audit_line: str) -> tuple[str, str]:
    normalized = audit_line.strip()
    if ":" in normalized:
        normalized = normalized.split(":", 1)[1].strip()
    if normalized.startswith("выбран"):
        return "SELECTED", normalized
    if normalized.startswith("отклонён"):
        reason = normalized.split("—", 1)[1].strip() if "—" in normalized else normalized
        return "REJECTED", reason
    return "ELIGIBLE_NOT_SELECTED", normalized


def comparison_rows(
    project_id: str,
    run,
    models: Sequence[str],
    *,
    seed: int = 0,
) -> list[dict[str, object]]:
    """Flatten all model decisions, including alternatives not selected."""
    rows: list[dict[str, object]] = []
    variants = tuple(run.variants)
    if not variants:
        diagnostics = tuple(run.diagnostics or run.issues)
        reason = "; ".join(
            f"[{item.code}] {item.message}" for item in diagnostics
        ) or "[NO_FEASIBLE] Допустимый вариант не найден."
        for model in models:
            rows.append({
                "project_id": project_id,
                "variant_id": "",
                "rank": "",
                "model": model,
                "decision": "REJECTED",
                "reason": reason,
                "score": "",
                "crane_count": 0,
                "configuration_ids": "",
                "catalog_digest": run.catalog_digest,
                "algorithm_version": run.algorithm_version,
                "seed": seed,
            })
        return rows

    for variant in variants:
        candidate = variant.candidate
        audit_by_model = {
            line.split(":", 1)[0].strip(): line
            for line in candidate.selection_audit
            if ":" in line
        }
        configuration_ids = ", ".join(item.crane_id for item in candidate.placements)
        for model in models:
            line = audit_by_model.get(model, f"{model}: решение не зафиксировано")
            decision, reason = _decision(line)
            rows.append({
                "project_id": project_id,
                "variant_id": variant.candidate_id,
                "rank": variant.rank,
                "model": model,
                "decision": decision,
                "reason": reason,
                "score": variant.metrics.total_score,
                "crane_count": len(candidate.placements),
                "configuration_ids": configuration_ids,
                "catalog_digest": run.catalog_digest,
                "algorithm_version": run.algorithm_version,
                "seed": seed,
            })
    return rows


def write_comparison(
    output_dir: Path,
    rows: Iterable[dict[str, object]],
    *,
    catalog_digest: str,
) -> tuple[Path, Path]:
    rows = list(rows)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "research-crane-comparison.json"
    csv_path = output_dir / "research-crane-comparison.csv"
    payload = {
        "schema_version": 1,
        "catalog_mode": "research",
        "model_priority": "disabled",
        "catalog_digest": catalog_digest,
        "project_count": len({str(row["project_id"]) for row in rows}),
        "rows": rows,
    }
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return json_path, csv_path


def _project_dirs(root: Path) -> tuple[Path, ...]:
    folders = tuple(sorted(path.parent for path in root.glob("RCP-*/project.json")))
    folders = tuple(path for path in folders if "CONTROL" not in path.name.upper())
    if len(folders) != 7:
        raise ValueError(f"Ожидалось 7 проектов RCP-01…RCP-07, найдено {len(folders)}")
    return folders


def run_projects(
    projects_root: Path,
    *,
    seed: int,
    time_limit_s: float,
) -> tuple[list[dict[str, object]], str]:
    catalog = research_catalog_bundle()
    models = tuple(item.model for item in catalog.verified)
    rows: list[dict[str, object]] = []
    for folder in _project_dirs(projects_root):
        project = load_project(folder)
        try:
            base = load_accepted_stage1_settings(folder)
        except (OSError, ValueError):
            base = CalculationSettings()
        settings = replace(
            base,
            seed=seed,
            time_limit_s=time_limit_s,
            catalog_mode="research",
        )
        run = run_stage1(project, catalog, settings)
        project_id = folder.name.split(" — ", 1)[0]
        rows.extend(comparison_rows(project_id, run, models, seed=seed))
        print(
            json.dumps(
                {"project": project_id, "variants": len(run.variants), "rows": len(rows)},
                ensure_ascii=False,
            ),
            flush=True,
        )
    return rows, catalog.digest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Сравнить паспортные модели без модельного приоритета."
    )
    parser.add_argument("--projects", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--time-limit", type=float, default=120.0)
    args = parser.parse_args()
    rows, digest = run_projects(
        args.projects, seed=args.seed, time_limit_s=args.time_limit,
    )
    json_path, csv_path = write_comparison(args.output, rows, catalog_digest=digest)
    print(json.dumps({"json": str(json_path), "csv": str(csv_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
