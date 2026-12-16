from __future__ import annotations

from types import SimpleNamespace

from crane_plan.app import CranePlanApp
from crane_plan.calculation_models import CalculationSettings
from crane_plan.stage1_report import (
    RESEARCH_MODE_MARKER,
    Stage1ReportMetadata,
    _metadata_lines,
)
from crane_plan.calculation_models import SearchStatus


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


def _metadata(mode: str) -> Stage1ReportMetadata:
    return Stage1ReportMetadata(
        search_status=SearchStatus.COMPLETE,
        catalog_digest="a" * 64,
        catalog_version="catalog-test",
        algorithm_version="algorithm-test",
        catalog_mode=mode,
    )


def test_research_mode_is_off_by_default():
    assert CalculationSettings().catalog_mode == "commercial"


def test_gui_settings_explicitly_select_research_catalog():
    app = SimpleNamespace(
        stage1_time_limit=_Var("120"),
        priority=_Var("balanced"),
        research_catalog_mode=_Var(True),
        _stage1_restored_settings=None,
    )

    settings = CranePlanApp._stage1_settings(app)

    assert settings.catalog_mode == "research"


def test_research_report_metadata_contains_unambiguous_marker():
    variant = SimpleNamespace(
        candidate_id="VAR-1",
        rank=1,
        candidate=SimpleNamespace(placements=()),
    )

    research_lines = _metadata_lines(variant, (), _metadata("research"))
    commercial_lines = _metadata_lines(variant, (), _metadata("commercial"))

    assert research_lines[0] == RESEARCH_MODE_MARKER
    assert RESEARCH_MODE_MARKER not in commercial_lines
    assert "ПРИОРИТЕТ МОДЕЛИ ОТКЛЮЧЁН" in RESEARCH_MODE_MARKER


def test_research_marker_and_switch_text_are_user_visible_in_gui_source():
    source = __import__("inspect").getsource(CranePlanApp._build_calculation_tab)

    assert "Исследовательский подбор — без приоритета модели" in source
    assert "не для коммерческого выпуска" in source
