import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.pprk_assets import load_asset_manifest  # noqa: E402
from crane_plan.pprk_composer import (  # noqa: E402
    compose_pprk,
    check_completeness,
)
from crane_plan.pprk_context import PPRKContext  # noqa: E402
from crane_plan.pprk_models import (  # noqa: E402
    ExternalDocument,
    PPRKReleaseConfig,
    ReleaseStatus,
    TemplateOverride,
)
from crane_plan.pprk_templates import MISSING_VALUE_TEMPLATE, load_template_catalog  # noqa: E402


def complete_values(**changes):
    values = {
        "object_name": "Жилой дом",
        "object_address": "г. Москва, ул. Проектная, д. 1",
        "crane_model": "Liebherr 130 EC-B 6",
        "crane_count": 1,
        "crane_configurations": ("Liebherr 130 EC-B 6; стрела 60 м",),
        "building_height_m": 61.0,
        "floors": 20,
        "jib_length_m": (60.0,),
        "hook_height_m": (63.4,),
        "max_capacity_t": 6.0,
        "work_radii_m": (42.0,),
        "tower_sections": (4,),
        "tie_levels_m": (),
        "active_loads": ("Опалубка",),
        "load_masses_kg": (1800.0,),
        "rigging_masses_kg": (120.0,),
        "lift_counts": (120,),
        "max_load_length_m": 2.5,
        "storage_zone_count": 1,
        "unloading_zone": ((0.0, 0.0), (3.0, 0.0), (3.0, 5.0)),
        "sozr_points": ("Т1", "Т2"),
        "route_register": ("OP-W1-L1",),
        "project_basis": "Задание заказчика",
        "plan_sheet_refs": "ГЧ-01, ГЧ-02",
        "responsible_fire_safety": "назначается приказом",
        "max_wind_speed_m_s": 10.0,
        "fall_protection_system": "страховочная система с анкерной линией",
        "power_supply_scheme": "от ВРУ по самостоятельной линии",
        "waste_plan": "контейнерный вывоз по графику",
        "external_document_register": "паспорта и акты по ведомости",
    }
    values.update(changes)
    return values


def make_context(**value_changes):
    values = complete_values(**value_changes)
    return PPRKContext(
        object_name=str(values["object_name"]),
        object_address=str(values["object_address"]),
        organization="ООО Проект",
        project_code="ППРК-01",
        verification_status="VERIFIED",
        protocol_run_id="RUN-1",
        protocol_input_sha256="a" * 64,
        protocol_result_sha256="b" * 64,
        crane_ids=tuple(f"CRANE-{index + 1}" for index in range(int(values["crane_count"]))),
        operation_ids=("OP-W1-L1",),
        values=values,
        traces=(),
        completeness_issues=(),
    )


def compose(context=None, config=None):
    return compose_pprk(
        context or make_context(),
        load_template_catalog(),
        load_asset_manifest(),
        config or PPRKReleaseConfig(),
    )


class PPRKComposerTests(unittest.TestCase):
    def test_first_four_service_pages_and_numbering_are_exact(self):
        bundle = compose()

        self.assertEqual(
            tuple(part.part_id for part in bundle.parts[:4]),
            ("service.title", "service.approvals", "service.familiarization", "service.contents"),
        )
        approvals = bundle.sheet("service.approvals")
        self.assertEqual(len(approvals.approval_slots), 8)
        note_sheets = [sheet for part in bundle.parts if part.kind != "graphical" for sheet in part.sheets]
        self.assertEqual([sheet.page_number for sheet in note_sheets], list(range(1, len(note_sheets) + 1)))
        graphical = [sheet for part in bundle.parts if part.kind == "graphical" for sheet in part.sheets]
        self.assertEqual(
            [sheet.designation for sheet in graphical],
            [f"ГЧ-{index:02d}" for index in range(1, len(graphical) + 1)],
        )
        self.assertTrue(graphical)
        self.assertTrue(all(sheet.page_number is None for sheet in graphical))
        target_ids = {sheet.sheet_id for part in bundle.parts for sheet in part.sheets}
        self.assertEqual({entry.target_id for entry in bundle.contents}, target_ids)
        referenced_ids = {
            reference
            for part in bundle.parts
            for sheet in part.sheets
            for reference in sheet.reference_keys
        }
        self.assertTrue(referenced_ids)
        self.assertTrue(referenced_ids <= target_ids)

    def test_conditional_sections_and_cards_follow_project_values(self):
        baseline = compose()
        extended = compose(
            make_context(
                crane_count=2,
                crane_configurations=("130 EC-B 6", "130 EC-B 6"),
                max_load_length_m=6.0,
                bucket_volume_m3=1.0,
                receiving_platform_ids=("ПП-1",),
                opening_ids=("ПР-1",),
                joint_work_schedule=("Этап 1",),
            )
        )

        self.assertNotIn("concrete_bucket", baseline.included_section_ids)
        self.assertNotIn("long_loads", baseline.included_section_ids)
        self.assertIn("concrete_bucket", extended.included_section_ids)
        self.assertIn("long_loads", extended.included_section_ids)
        self.assertIn("joint_operations", extended.included_section_ids)
        self.assertIn("receiving_platforms", extended.included_section_ids)
        self.assertIn("opening_delivery", extended.included_section_ids)
        bucket_part = extended.part("section.concrete_bucket")
        self.assertIn("slinging", {asset for sheet in bucket_part.sheets for asset in sheet.asset_ids})
        self.assertIn(("long_loads", "condition:has_load_longer_than_3m"), extended.inclusion_reasons)
        self.assertIn(("concrete_bucket", "condition:has_concrete_bucket"), extended.inclusion_reasons)

    def test_recomposition_has_no_stale_or_gapped_references(self):
        with_optional = compose(make_context(bucket_volume_m3=1.0, max_load_length_m=4.0))
        rebuilt = compose(make_context(bucket_volume_m3=None, max_load_length_m=2.0))

        self.assertIn("concrete_bucket", with_optional.included_section_ids)
        self.assertNotIn("concrete_bucket", rebuilt.included_section_ids)
        self.assertNotIn("long_loads", rebuilt.included_section_ids)
        rebuilt_ids = {sheet.sheet_id for part in rebuilt.parts for sheet in part.sheets}
        self.assertTrue(all(entry.target_id in rebuilt_ids for entry in rebuilt.contents))
        note_pages = [
            sheet.page_number
            for part in rebuilt.parts
            if part.kind != "graphical"
            for sheet in part.sheets
        ]
        self.assertEqual(note_pages, list(range(1, len(note_pages) + 1)))

    def test_missing_address_is_visible_and_prevents_production_status(self):
        config = PPRKReleaseConfig(status=ReleaseStatus.PRODUCTION)
        bundle = compose(make_context(object_address=""), config)

        title = bundle.sheet("service.title")
        self.assertEqual(dict(title.fields)["object_address"], MISSING_VALUE_TEMPLATE.format(name="object_address"))
        self.assertFalse(bundle.production_allowed)
        self.assertTrue(bundle.preliminary_available)
        self.assertEqual(bundle.effective_status, ReleaseStatus.PRELIMINARY)
        self.assertIn("PPRK_ADDRESS_REQUIRED", {issue.code for issue in check_completeness(bundle)})

    def test_missing_tie_project_blocks_only_final_production_release(self):
        context = make_context(tie_levels_m=(38.4,))
        preliminary = compose(context, PPRKReleaseConfig(status=ReleaseStatus.PRELIMINARY))
        final = compose(context, PPRKReleaseConfig(status=ReleaseStatus.PRODUCTION))
        supplied = compose(
            context,
            PPRKReleaseConfig(
                status=ReleaseStatus.PRODUCTION,
                external_documents=[
                    ExternalDocument(
                        "tie_in_project",
                        "Проект крепления крана к зданию",
                        required=True,
                        present=True,
                        verification_status="VERIFIED",
                    )
                ],
            ),
        )

        self.assertTrue(preliminary.preliminary_available)
        self.assertEqual(preliminary.effective_status, ReleaseStatus.PRELIMINARY)
        self.assertIn("PPRK_TIE_PROJECT_REQUIRED", {issue.code for issue in check_completeness(preliminary)})
        self.assertFalse(final.production_allowed)
        self.assertEqual(final.effective_status, ReleaseStatus.PRELIMINARY)
        self.assertNotIn("PPRK_TIE_PROJECT_REQUIRED", {issue.code for issue in check_completeness(supplied)})
        self.assertTrue(supplied.production_allowed)
        self.assertEqual(supplied.effective_status, ReleaseStatus.PRODUCTION)

    def test_required_section_cannot_be_silently_excluded(self):
        config = PPRKReleaseConfig(excluded_section_ids=["general"])
        bundle = compose(config=config)

        self.assertIn("general", bundle.included_section_ids)
        self.assertIn("PPRK_REQUIRED_SECTION_EXCLUSION", {issue.code for issue in check_completeness(bundle)})
        self.assertIn(("general", "required:no_expert_decision"), bundle.inclusion_reasons)

    def test_user_override_is_preserved_in_composed_section(self):
        replacement = "Пользовательский текст для {object_name}; кран {crane_model}."
        config = PPRKReleaseConfig(
            overrides=[TemplateOverride("general.purpose", "1.0", replacement)]
        )
        bundle = compose(config=config)

        part = bundle.part("section.general")
        self.assertIn("Пользовательский текст для Жилой дом", part.rendered_text)
        self.assertFalse(any(issue.code == "PPRK_OVERRIDE_CONFLICT" for issue in check_completeness(bundle)))


if __name__ == "__main__":
    unittest.main()
