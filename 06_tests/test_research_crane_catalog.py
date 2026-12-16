import json
from pathlib import Path

from crane_plan.engine.catalog import load_catalog_v3


ROOT = Path(__file__).parents[1]
CATALOG = ROOT / "02_processed_data" / "cranes" / "crane_configurations_research_v3.json"


def test_research_catalog_contains_five_traceable_equal_priority_models():
    raw = json.loads(CATALOG.read_text(encoding="utf-8"))
    catalog = load_catalog_v3(CATALOG)

    assert raw["schema_version"] == 3
    assert raw["catalog_mode"] == "research"
    assert raw["commercial_release_allowed"] is False
    assert len(catalog) == 5
    assert len({item.id for item in catalog}) == 5
    assert len({item.model for item in catalog}) == 5
    assert {item.priority for item in catalog} == {0}
    for item in catalog:
        assert item.capacity_curve
        assert item.allowed_jib_lengths_m
        assert item.allowed_tower_section_heights_m
        assert item.tower_width_m > 0
        assert item.jib_structural_height_m > 0
        assert item.source.document_id.startswith("CRANE-CAT-")
        assert item.source.locator
        assert len(item.source.sha256) == 64


def test_research_catalog_keeps_commercial_catalog_unchanged():
    commercial = load_catalog_v3(
        ROOT / "02_processed_data" / "cranes" / "crane_configurations_v3.json"
    )

    assert tuple(item.id for item in commercial) == ("LIEBHERR-130-ECB-6-60-V3",)
    assert commercial[0].priority == 1

