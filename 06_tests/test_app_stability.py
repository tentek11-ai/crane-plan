from __future__ import annotations

from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from crane_plan.app import CranePlanApp, _stability_settings_from_rows
from crane_plan.stability.domain import AnalysisStatus, StabilityParameter


class Widget:
    def __init__(self):
        self.options = {}

    def configure(self, **options):
        self.options.update(options)


class Var:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Coordinator:
    def __init__(self):
        self.changed = 0

    def mark_changed(self):
        self.changed += 1


def _row(**overrides):
    value = {
        "parameter": StabilityParameter.AXIS_POSITION,
        "enabled": True,
        "value": "0,25",
        "unit": "м",
        "source_kind": "MEASUREMENT",
        "source_note": "Контрольная геодезическая съёмка",
    }
    value.update(overrides)
    return value


def test_stability_settings_require_complete_positive_auditable_inputs():
    settings = _stability_settings_from_rows([_row()])

    assert settings.active_tolerances[0].value == pytest.approx(0.25)
    assert settings.active_tolerances[0].unit == "м"

    for overrides in (
        {"value": "0"},
        {"unit": ""},
        {"source_kind": ""},
        {"source_note": ""},
    ):
        with pytest.raises(ValueError):
            _stability_settings_from_rows([_row(**overrides)])


def test_stability_settings_require_at_least_one_active_parameter():
    with pytest.raises(ValueError, match="хотя бы один"):
        _stability_settings_from_rows([_row(enabled=False)])


def _availability_shell(*, verified=True, stale=False):
    app = object.__new__(CranePlanApp)
    candidate = SimpleNamespace(stage1_release_verified=verified)
    app._stage1_run = SimpleNamespace(variants=(SimpleNamespace(candidate=candidate),))
    app._stability_future = None
    app._stability_input_stale = stale
    app.stability_button = Widget()
    return app


def test_stability_button_requires_current_verified_stage1_variants():
    assert _availability_shell()._stability_available() is True
    assert _availability_shell(verified=False)._stability_available() is False
    assert _availability_shell(stale=True)._stability_available() is False


@pytest.mark.parametrize(
    ("status", "limit", "expected"),
    (
        (AnalysisStatus.BLOCKED, None, "анализ заблокирован"),
        (AnalysisStatus.ERROR, None, "требуется дополнительное исследование"),
        (AnalysisStatus.COMPLETE, SimpleNamespace(lower_bound_only=False, first_fail_alpha=0.8), "пограничное решение"),
        (AnalysisStatus.COMPLETE, SimpleNamespace(lower_bound_only=False, first_fail_alpha=1.2), "достаточный запас"),
        (AnalysisStatus.COMPLETE, SimpleNamespace(lower_bound_only=True, first_fail_alpha=None), "высокий запас"),
    ),
)
def test_stability_categories_are_engineering_readable(status, limit, expected):
    result = SimpleNamespace(status=status, joint_limit=limit)
    assert CranePlanApp._stability_category(result) == expected


def test_stability_result_table_includes_limits_evidence_version_and_messages():
    limit = SimpleNamespace(
        parameter=StabilityParameter.AXIS_POSITION,
        lower_bound_only=False,
        last_pass_alpha=1.0,
        first_fail_alpha=1.125,
        critical_code="CLEARANCE",
        critical_operation_id="WP-1",
        critical_crane_id="CR-1",
    )
    result = SimpleNamespace(
        variant_id="V-1",
        status=AnalysisStatus.COMPLETE,
        joint_limit=limit,
        individual_limits=(limit,),
        guarantee_level=SimpleNamespace(value="SCENARIO_EVALUATED"),
        algorithm_version="STABILITY-1.0",
        messages=("Проверено восемь направлений",),
    )

    text = "\n".join(CranePlanApp._stability_result_lines(result))

    assert "достаточный запас" in text
    assert "ρ ∈ [1.000; 1.125]" in text
    assert "Смещение оси крана" in text
    assert "критическое расчётное условие" in text
    assert "CLEARANCE" not in text
    assert "WP-1" not in text
    assert "CR-1" not in text
    assert "SCENARIO_EVALUATED" not in text
    assert "проверено расчётными сценариями" in text
    assert "STABILITY-1.0" not in text
    assert "Проверено восемь направлений" in text


def test_engineering_change_clears_stability_but_logistics_change_preserves_it():
    app = _availability_shell()
    app._stability_revision = 0
    app._stability_cancel_event = None
    app._stability_results = ("result",)
    app._stability_protocol = object()
    app._invalidate_release = lambda: None
    app.recalculation = Coordinator()
    app.after_idle = lambda callback: callback()
    app._refresh_stage2_gate = lambda: None
    app.stage2_gate_var = object()
    app.report_page_order = [1]
    app.report_excluded_pages = {2}

    app._mark_logistics_changed()
    assert app._stability_results == ("result",)
    assert app._stability_input_stale is False

    app._mark_calculation_changed()
    assert app._stability_results == ()
    assert app._stability_protocol is None
    assert app._stability_input_stale is True
    assert app.stability_button.options["state"] == "disabled"
    assert app.recalculation.changed == 1


def test_stability_worker_exception_does_not_replace_stage1_variants():
    app = _availability_shell()
    original_run = app._stage1_run
    app._stability_revision = 3
    app.stability_cancel_button = Widget()
    app.stage1_progress_var = Var()
    future = Future()
    future.set_exception(RuntimeError("локальная ошибка анализа"))

    app._finish_stability_analysis(3, future, None, None)

    assert app._stage1_run is original_run
    assert "локальная ошибка анализа" in app.stage1_progress_var.get()
    assert app.stability_cancel_button.options["state"] == "disabled"


def test_protocol_persistence_is_independent_from_optional_pdf_sheet(
    monkeypatch, tmp_path,
):
    from crane_plan import app as app_module
    from crane_plan.stability import reporting

    app = object.__new__(CranePlanApp)
    protocol = SimpleNamespace(settings="settings", results="results", metadata="metadata")
    app._stability_protocol = protocol
    app._accepted_stage1_variant_id = "V-1"
    app.accepted_stage1_sha256 = "a" * 64
    app.include_stability_sheet_var = Var(False)
    monkeypatch.setattr(
        reporting, "select_current_stability_result", lambda *args, **kwargs: object(),
    )
    calls = []
    monkeypatch.setattr(
        app_module,
        "write_stability_protocol",
        lambda path, settings, results, metadata: calls.append(
            (path, settings, results, metadata)
        ),
    )

    assert app._release_stability_kwargs() == {}
    app._persist_current_stability_protocol(tmp_path)

    assert calls == [(
        tmp_path / "reports" / "stability_analysis.json",
        "settings", "results", "metadata",
    )]
