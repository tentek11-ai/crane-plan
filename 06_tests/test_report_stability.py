from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from crane_plan.calculation_package import ranked_variant_fingerprint, stage1_engineering_sha256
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
    StabilityProtocolMetadata,
    read_stability_protocol,
    write_stability_protocol,
)
from test_stage1_report import _metadata, _project, _protocol, _variant


def _stability_protocol(tmp_path, project, variant, *, status=AnalysisStatus.COMPLETE):
    limit = None
    if status is AnalysisStatus.COMPLETE:
        limit = StabilityLimit(
            StabilityParameter.AXIS_POSITION,
            1.0, 1.125, 0.01, 0.25, 0.28125, "м", False,
            "CLEARANCE", "OP-W1-L1-K1", "K1", 3.1, 3.0, 8,
        )
    result = VariantStabilityResult(
        variant.candidate_id,
        status,
        GuaranteeLevel.SCENARIO_EVALUATED,
        limit,
        (limit,) if limit is not None else (),
        ("Сценарная проверка; не заменяет инженерную экспертизу",),
        "i" * 64,
        "r" * 64,
    )
    settings = StabilitySettings((StabilityTolerance(
        StabilityParameter.AXIS_POSITION,
        0.25,
        "м",
        StabilitySourceKind.MEASUREMENT,
        "Исполнительная геодезическая схема, лист 1",
    ),))
    report_metadata = _metadata()
    metadata = StabilityProtocolMetadata(
        stage1_engineering_sha256(project, report_metadata.catalog_digest),
        report_metadata.catalog_digest,
        ((variant.candidate_id, ranked_variant_fingerprint(variant)),),
        "STABILITY-1.0",
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    path = tmp_path / "stability.json"
    write_stability_protocol(path, settings, (result,), metadata)
    return read_stability_protocol(path)


def _page_text(path):
    reader = PdfReader(str(path))
    return reader, "\n".join(page.extract_text() or "" for page in reader.pages)


def test_stability_sheet_is_opt_in_and_adds_exactly_one_stage1_page(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    project = _project()
    variant = _variant(two=False)
    protocol = _stability_protocol(tmp_path, project, variant)
    baseline = generate_stage1_report(
        tmp_path / "base.pdf", project, variant, _protocol(), metadata=_metadata(),
    )
    selected = generate_stage1_report(
        tmp_path / "selected.pdf", project, variant, _protocol(), metadata=_metadata(),
        stability_protocol=protocol, include_stability_sheet=True,
    )

    baseline_reader, baseline_text = _page_text(baseline)
    selected_reader, selected_text = _page_text(selected)
    assert len(selected_reader.pages) == len(baseline_reader.pages) + 1
    assert "Сценарная оценка устойчивости" not in baseline_text
    assert "Сценарная оценка устойчивости" in selected_text
    assert "ρ: [1.000; 1.125]" in selected_text
    assert "CLEARANCE" in selected_text
    assert "OP-W1-L1-K1" in selected_text
    assert "Исполнительная геодезическая схема" in selected_text
    assert "STABILITY-1.0" in selected_text
    assert "не заменяет инженерную экспертизу" in selected_text


def test_stale_or_corrupt_stability_protocol_does_not_change_stage1_report(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    project = _project()
    variant = _variant(two=False)
    current = _stability_protocol(tmp_path, project, variant)
    stale = replace(current, metadata=replace(current.metadata, stage1_sha256="0" * 64))
    corrupt = replace(current, result_sha256="0" * 64)

    for number, protocol in enumerate((stale, corrupt), 1):
        output = generate_stage1_report(
            tmp_path / f"ignored-{number}.pdf",
            project,
            variant,
            _protocol(),
            metadata=_metadata(),
            stability_protocol=protocol,
            include_stability_sheet=True,
        )
        reader, text = _page_text(output)
        assert len(reader.pages) == 2
        assert "Сценарная оценка устойчивости" not in text


def test_blocked_stability_sheet_never_prints_false_reserve(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    project = _project()
    variant = _variant(two=False)
    protocol = _stability_protocol(tmp_path, project, variant, status=AnalysisStatus.BLOCKED)
    output = generate_stage1_report(
        tmp_path / "blocked.pdf",
        project,
        variant,
        _protocol(),
        metadata=_metadata(),
        stability_protocol=protocol,
        include_stability_sheet=True,
    )

    reader, text = _page_text(output)
    assert len(reader.pages) == 3
    assert "АНАЛИЗ ЗАБЛОКИРОВАН" in text
    assert "ρ:" not in text
    assert "ρ >=" not in text


def test_full_pprk_report_appends_selected_current_stability_sheet(tmp_path):
    from crane_plan.report import generate_report

    project = _project()
    variant = _variant(two=False)
    protocol = _stability_protocol(tmp_path, project, variant)
    project.accepted_stage1_sha256 = protocol.metadata.stage1_sha256
    output = tmp_path / "pprk.pdf"

    def base_renderer(path, *_args, **_kwargs):
        canvas = Canvas(str(path))
        canvas.drawString(50, 800, "BASE PPRK")
        canvas.save()
        return path

    with patch("crane_plan.report._generate_report", side_effect=base_renderer):
        generate_report(
            output,
            project,
            [variant.candidate],
            bundle=SimpleNamespace(parts=()),
            stability_protocol=protocol,
            stability_variant_id=variant.candidate_id,
        )

    reader, text = _page_text(output)
    assert len(reader.pages) == 2
    assert "BASE PPRK" in text
    assert "Сценарная оценка устойчивости" in text
