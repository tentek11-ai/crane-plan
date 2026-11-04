import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.pprk_models import TemplateOverride  # noqa: E402
from crane_plan.pprk_templates import (  # noqa: E402
    TemplateCatalogError,
    load_template_catalog,
    render_template_text,
)


EXPECTED_SECTION_IDS = (
    "general",
    "basis_and_regulations",
    "object_characteristics",
    "crane_characteristics",
    "preparatory_measures",
    "work_procedure",
    "construction_stages",
    "safe_crane_operations",
    "lifting_accessories",
    "loading_operations",
    "long_loads",
    "storage",
    "concrete_bucket",
    "receiving_platforms",
    "opening_delivery",
    "joint_operations",
    "fire_safety",
    "storm_and_weather",
    "work_at_height",
    "electrical_safety",
    "environmental_protection",
    "external_documents",
)


class PPRKTemplateCatalogTests(unittest.TestCase):
    def test_catalog_contains_all_spec_sections_and_unique_stable_ids(self):
        catalog = load_template_catalog()

        self.assertEqual(tuple(section.section_id for section in catalog), EXPECTED_SECTION_IDS)
        paragraph_ids = [paragraph.paragraph_id for section in catalog for paragraph in section.paragraphs]
        self.assertEqual(len(paragraph_ids), len(set(paragraph_ids)))
        self.assertTrue(all(paragraph.version for section in catalog for paragraph in section.paragraphs))
        self.assertTrue(all(paragraph.origin_status for section in catalog for paragraph in section.paragraphs))
        self.assertTrue(all(section.source_pages for section in catalog))

    def test_every_section_declares_condition_variables_and_normative_keys(self):
        catalog = load_template_catalog()

        self.assertTrue(all(section.inclusion_condition for section in catalog))
        self.assertTrue(all(isinstance(section.required_variables, tuple) for section in catalog))
        self.assertTrue(all(isinstance(section.normative_keys, tuple) for section in catalog))
        self.assertGreater(sum(len(section.normative_keys) for section in catalog), 15)
        for section in catalog:
            declared = set(section.required_variables)
            used = {name for paragraph in section.paragraphs for name in paragraph.placeholders}
            self.assertLessEqual(used, declared, section.section_id)

    def test_catalog_contains_no_reference_project_identifiers(self):
        raw = (ROOT / "05_src/crane_plan/assets/pprk/sections.json").read_text(encoding="utf-8").lower()

        for forbidden in ("тружеников", "хамовник", "ac-trz", "архиком", "вл.12", "27.06-23"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, raw)

    def test_loader_rejects_placeholder_not_declared_by_section(self):
        payload = {
            "schema_version": 1,
            "sections": [
                {
                    "id": "bad",
                    "title": "Bad",
                    "condition": "always",
                    "origin_status": "test",
                    "required_variables": ["object_name"],
                    "normative_keys": [],
                    "source_pages": [5],
                    "paragraphs": [
                        {"id": "bad.p1", "version": "1.0", "text": "{object_name}: {undeclared}"}
                    ],
                }
            ],
        }
        temp_root = ROOT / "tmp" / "test-temp"
        temp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp_root) as tmp:
            path = Path(tmp) / "sections.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(TemplateCatalogError, "undeclared"):
                load_template_catalog(path)

    def test_missing_required_value_is_visible_and_reported(self):
        rendered = render_template_text("general", {"crane_model": "Liebherr 130 EC-B 6"}, [])

        self.assertIn("object_name", rendered.missing_variables)
        self.assertIn("⟦НЕ ЗАПОЛНЕНО: object_name⟧", rendered.text)
        self.assertIn("Liebherr 130 EC-B 6", rendered.text)

    def test_matching_override_survives_context_changes(self):
        catalog = load_template_catalog()
        paragraph = next(item for item in catalog[0].paragraphs if item.paragraph_id == "general.purpose")
        override = TemplateOverride(paragraph.paragraph_id, paragraph.version, "Согласованный пользователем текст.")

        first = render_template_text("general", {"object_name": "Корпус 1", "crane_model": "Кран 1"}, [override])
        second = render_template_text("general", {"object_name": "Корпус 2", "crane_model": "Кран 2"}, [override])

        self.assertIn("Согласованный пользователем текст.", first.text)
        self.assertIn("Согласованный пользователем текст.", second.text)
        self.assertEqual(first.override_conflicts, ())
        self.assertEqual(second.override_conflicts, ())

    def test_changed_base_version_reports_conflict_and_keeps_base_text(self):
        stale = TemplateOverride("general.purpose", "0.1", "Устаревшая ручная редакция")

        rendered = render_template_text(
            "general",
            {"object_name": "Корпус", "crane_model": "Liebherr 130 EC-B 6"},
            [stale],
        )

        self.assertEqual(len(rendered.override_conflicts), 1)
        self.assertEqual(rendered.override_conflicts[0].paragraph_id, "general.purpose")
        self.assertNotIn("Устаревшая ручная редакция", rendered.text)
        self.assertIn("Корпус", rendered.text)


if __name__ == "__main__":
    unittest.main()
