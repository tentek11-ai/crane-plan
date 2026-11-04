"""Headless tests of the same release boundary used by the report tab."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import crane_plan.pprk_release_workflow as app
from crane_plan.app import CranePlanApp
from crane_plan.pprk_models import ApprovalSlot, ExternalDocument, ReleaseStatus, TemplateOverride
from test_pprk_context import _fixture


class ReleaseEditorTests(unittest.TestCase):
    def test_approval_operations_keep_eight_without_fabricating_signatures(self):
        signed = ApprovalSlot("Организация", "Инженер", "Имя", "Внесено вручную", "01.11")
        rows = app.approval_rows([signed], "add")
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0], signed)
        self.assertEqual([row.signature for row in rows[1:]], [""] * 7)
        self.assertEqual(app.approval_rows(rows, "remove", 0), [ApprovalSlot() for _ in range(8)])
        self.assertEqual(app.approval_rows(rows * 2, "reset"), [ApprovalSlot() for _ in range(8)])

    def test_release_fields_are_typed_and_separate_from_engine_identity(self):
        project, _, _ = _fixture()
        before = CranePlanApp._project_snapshot(project)
        edited = app.edit_release_fields(project.pprk_release, {
            "title": "Корпус 3", "issue_year": "2027", "max_wind_speed_m_s": "8,5",
            "receiving_platform_ids": "П1, П2", "bucket_volume_m3": "",
        })
        project.pprk_release = edited
        self.assertEqual((edited.title, edited.issue_year, edited.max_wind_speed_m_s,
                          edited.receiving_platform_ids, edited.bucket_volume_m3),
                         ("Корпус 3", 2027, 8.5, ["П1", "П2"], None))
        self.assertEqual(before, CranePlanApp._project_snapshot(project))
        with self.assertRaisesRegex(ValueError, "Год"):
            app.edit_release_fields(edited, {"issue_year": "текст"})

    def test_section_reasons_status_and_missing_documents_reach_editor(self):
        project, scenario, verification = _fixture()
        config = project.pprk_release
        config.excluded_section_ids = ["orphan", "general"]
        config.status = ReleaseStatus.PRODUCTION
        config.external_documents = [ExternalDocument("passport", "Паспорт", required=True)]
        release = app.prepare_release(project, scenario, verification)
        self.assertNotEqual(release.bundle.effective_status, ReleaseStatus.PRODUCTION)
        self.assertTrue(any(i.field_id == "sections/orphan" for i in release.issues))
        self.assertTrue(any("passport" in i.field_id for i in release.issues))
        self.assertTrue(any(not included for _, _, included, _ in release.sections))
        self.assertTrue(all(any("а" <= c.lower() <= "я" for c in reason)
                            for _, _, _, reason in release.sections))
        self.assertTrue(release.bundle.preliminary_available)
        with self.assertRaises(ValueError):
            release.require_requested_status()

    def test_unverified_or_corrupt_source_is_pending_in_preliminary_copy(self):
        project, scenario, verification = _fixture()
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "passport.pdf"
            source.write_bytes(b"corrupt")
            for state, code in [("UNVERIFIED", "PPRK_EXTERNAL_UNVERIFIED"),
                                ("VERIFIED", "PPRK_EXTERNAL_NOT_PDF")]:
                doc = ExternalDocument("pass", "Паспорт", True, True, verification_status=state,
                                       attachment_path=str(source))
                project.pprk_release.external_documents = [doc]
                release = app.prepare_release(project, scenario, verification)
                self.assertIn(code, [i.code for i in release.issues])
                release.require_requested_status()
                self.assertFalse(release.project.pprk_release.external_documents[0].present)
                self.assertTrue(doc.present)
                self.assertEqual(doc.verification_status, state)

    def test_fingerprint_covers_every_input_family_and_bytes_at_same_path(self):
        project, scenario, verification = _fixture()
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            source.write_bytes(b"A")
            project.pprk_release.external_documents = [ExternalDocument("x", "PDF", attachment_path=str(source))]
            def fingerprint(index=1):
                return app.release_fingerprint(project, scenario, verification, index)
            original = fingerprint()
            self.assertEqual(original, fingerprint())
            self.assertNotEqual(original, fingerprint(0))
            changes = [
                (project, "city", "Омск"), (scenario, "warnings", ["Новое"]),
                (verification.protocol, "run_id", "RUN-2"),
                (project.pprk_release, "title", "Корпус"),
                (project.pprk_release, "approvals", [ApprovalSlot(signature="Подпись")]),
                (project.pprk_release, "included_section_ids", ["other"]),
                (project.pprk_release, "overrides", [TemplateOverride("p", "1", "Замена")]),
                (project.pprk_release, "status", ReleaseStatus.REVIEW),
                (project.pprk_release.external_documents[0], "number", "35"),
            ]
            for target, name, value in changes:
                with self.subTest(name=name), patch.object(target, name, value):
                    self.assertNotEqual(original, fingerprint())
            source.write_bytes(b"B")
            self.assertNotEqual(original, fingerprint())
            with patch.object(app, "release_resource_paths", return_value=[source]):
                before = fingerprint()
                source.write_bytes(b"C")
                self.assertNotEqual(before, fingerprint())

    def test_legacy_engineering_gates_block_advanced_status_in_completeness(self):
        project, scenario, verification = _fixture()
        project.pprk_release.status = ReleaseStatus.COORDINATION
        project.city = ""
        project.site.storage_zones = []
        project.site.unloading_zone = []
        project.site.restricted_zones = []
        project.restricted_zones_confirmed = False
        scenario.accounted_lifts = 0
        fields = {i.field_id for i in app.prepare_release(project, scenario, verification).issues if i.blocking}
        self.assertTrue({"city", "site.storage_zones", "site.unloading_zone",
                         "site.restricted_zones", "scenario.accounted_lifts"} <= fields)

    def test_replaced_plan_bytes_make_engine_result_stale(self):
        project, _, _ = _fixture()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.pdf"
            path.write_bytes(b"original")
            project.source_plan_pdf = str(path)
            snapshot = CranePlanApp._project_snapshot(project)
            path.write_bytes(b"revised")
            self.assertNotEqual(snapshot, CranePlanApp._project_snapshot(project))

    def test_sheet_too_large_for_a1_is_visible_before_render(self):
        from dataclasses import replace
        project, scenario, verification = _fixture()
        report = verification.protocol.verification
        check = replace(report.checks[0], code="DANGER_ZONE_INSIDE_SITE", measured_value=9.)
        verification.engine_result.verification = replace(report, checks=(*report.checks, check))
        project.site.boundary = [(-1000, -1000), (1000, -1000), (1000, 1000), (-1000, 1000)]
        release = app.prepare_release(project, scenario, verification)
        sheet = release.bundle.sheet("drawing.SITE_PLAN")
        self.assertIn("A1", dict(sheet.fields).get("pending_reason", ""))
        self.assertTrue(any(i.field_id == sheet.sheet_id for i in release.issues))
        release.require_requested_status()

    def test_preliminary_renders_physical_pending_sheets_for_missing_engine_evidence(self):
        from pypdf import PdfReader
        project, scenario, verification = _fixture()
        scenario.placements[0].sozr_plan = None
        # This legacy result has no nearest-floor row for its claimed tie level.
        view = app.prepare_release(project, scenario, verification)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.pdf"
            app.publish_release(path, view, "same", lambda: "same")
            pages = [p.extract_text() or "" for p in PdfReader(path).pages]
        self.assertIn("предварительная автоматизированная редакция", pages[0].lower())
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "опасной зоны" in text for text in pages))
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "СОЗР" in text for text in pages))
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "пристежек" in text for text in pages))
        project.pprk_release.status = ReleaseStatus.PRODUCTION
        final = app.prepare_release(project, scenario, verification)
        self.assertTrue(any(i.blocking and i.field_id == "drawing.SITE_PLAN" for i in final.issues))
        with self.assertRaises(ValueError):
            final.require_requested_status()

    def test_staged_publish_preserves_previous_pdf_on_mid_render_edit(self):
        project, scenario, verification = _fixture()
        release = app.prepare_release(project, scenario, verification)
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.pdf"
            output.write_bytes(b"previous")
            def fingerprint():
                return app.release_fingerprint(project, scenario, verification, 0)
            def edit_during_render(path, *_args, **_kwargs):
                path.write_bytes(b"staged")
                project.pprk_release.title = "Новое"
            with patch.object(app, "generate_report", side_effect=edit_during_render):
                with self.assertRaisesRegex(ValueError, "измен"):
                    app.publish_release(output, release, fingerprint(), fingerprint)
            self.assertEqual(output.read_bytes(), b"previous")
            self.assertEqual(list(Path(tmp).iterdir()), [output])
