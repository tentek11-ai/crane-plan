from pathlib import Path

from crane_plan.app import CranePlanApp
from crane_plan.calculation_models import CalculationSettings


ROOT = Path(__file__).parents[1]


def _app():
    app = object.__new__(CranePlanApp)
    app.resource_root = ROOT
    app.catalog_path = ROOT / "02_processed_data/cranes/crane_configurations.json"
    app.catalog_v3_path = ROOT / "02_processed_data/cranes/crane_configurations_v3.json"
    app.catalog_research_v3_path = ROOT / "02_processed_data/cranes/crane_configurations_research_v3.json"
    app.user_catalog_path = ROOT / "06_tests/fixtures/nonexistent-user-cranes.json"
    return app


def test_production_stage1_catalog_uses_the_verified_v3_ids_for_both_sides():
    """Catches the shipped legacy/V3 ID mismatch that blocks every GUI calculation."""
    app = _app()

    bundle = app._stage1_catalog()

    optimizer_ids = tuple(item.id for item in bundle.optimizer)
    verified_ids = tuple(item.id for item in bundle.verified)
    assert optimizer_ids == verified_ids == ("LIEBHERR-130-ECB-6-60-V3",)
    assert bundle.optimizer[0].capacity_curve[-1] == (60.0, 1350.0)


def test_research_stage1_catalog_exposes_all_models_with_neutral_priority():
    bundle = _app()._stage1_catalog("research")

    assert len(bundle.optimizer) == len(bundle.verified) == 5
    assert tuple(item.id for item in bundle.optimizer) == tuple(item.id for item in bundle.verified)
    assert {item.priority for item in bundle.optimizer} == {0}
    assert {item.priority for item in bundle.verified} == {0}
    assert {item.model for item in bundle.verified} == {
        "125 EC-B 6",
        "130 EC-B 6",
        "130 EC-B 8 FR.tronic",
        "150 EC-B 8 Litronic",
        "280 EC-H 12 Litronic",
    }


def test_calculation_settings_default_to_commercial_catalog():
    assert CalculationSettings().catalog_mode == "commercial"
