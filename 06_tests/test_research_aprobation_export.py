from __future__ import annotations

import csv
import json
from types import SimpleNamespace

from tools.run_research_aprobation import comparison_rows, write_comparison


def test_export_contains_selected_and_rejected_models_with_reasons(tmp_path):
    candidate = SimpleNamespace(
        placements=(SimpleNamespace(crane_id="CFG-A", model="Model A"),),
        selection_audit=(
            "Model A: выбран в варианте.",
            "Model B: отклонён — недостаточна грузоподъёмность.",
        ),
    )
    variant = SimpleNamespace(
        candidate_id="VAR-1",
        rank=1,
        candidate=candidate,
        metrics=SimpleNamespace(total_score=1.25),
    )
    run = SimpleNamespace(
        variants=(variant,),
        diagnostics=(),
        issues=(),
        catalog_digest="d" * 64,
        algorithm_version="stage1-test",
    )

    rows = comparison_rows("RCP-X", run, ("Model A", "Model B"))

    assert [row["decision"] for row in rows] == ["SELECTED", "REJECTED"]
    assert rows[1]["reason"] == "недостаточна грузоподъёмность."
    assert rows[0]["score"] == 1.25

    json_path, csv_path = write_comparison(tmp_path, rows, catalog_digest=run.catalog_digest)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        csv_rows = list(csv.DictReader(stream))

    assert payload["catalog_mode"] == "research"
    assert payload["catalog_digest"] == "d" * 64
    assert payload["rows"] == rows
    assert {row["model"] for row in csv_rows} == {"Model A", "Model B"}


def test_no_result_exports_each_model_with_structured_diagnostic():
    issue = SimpleNamespace(code="SEARCH_GEOMETRY", message="Нет допустимой позиции")
    run = SimpleNamespace(
        variants=(), diagnostics=(issue,), issues=(),
        catalog_digest="e" * 64, algorithm_version="stage1-test",
    )

    rows = comparison_rows("RCP-Y", run, ("Model A", "Model B"))

    assert len(rows) == 2
    assert all(row["decision"] == "REJECTED" for row in rows)
    assert all("SEARCH_GEOMETRY" in row["reason"] for row in rows)
