from pathlib import Path

from crane_plan.app import CranePlanApp


ROOT = Path(__file__).parents[1]


def test_production_stage1_catalog_uses_the_verified_v3_ids_for_both_sides():
    """Catches the shipped legacy/V3 ID mismatch that blocks every GUI calculation."""
    app = object.__new__(CranePlanApp)
    app.resource_root = ROOT
    app.catalog_path = ROOT / "02_processed_data/cranes/crane_configurations.json"
    app.catalog_v3_path = ROOT / "02_processed_data/cranes/crane_configurations_v3.json"
    app.user_catalog_path = ROOT / "06_tests/fixtures/nonexistent-user-cranes.json"

    bundle = app._stage1_catalog()

    optimizer_ids = tuple(item.id for item in bundle.optimizer)
    verified_ids = tuple(item.id for item in bundle.verified)
    assert optimizer_ids == verified_ids == ("LIEBHERR-130-ECB-6-60-V3",)
    assert bundle.optimizer[0].capacity_curve[-1] == (60.0, 1350.0)
