import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from pypdf import PdfReader  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen.canvas import Canvas  # noqa: E402
from crane_plan.models import JointCranePlan, Load, LogisticsZone, LogisticsZoneKind, LogisticsZoneState, Placement, ProjectInput, ScenarioResult, SiteInput, SOZRPlan, WarningAcceptance, WorkPoint  # noqa: E402
from crane_plan.pdf_workspace import PdfViewportTransform, calibration_m_per_pixel, display_size, inspect_pdf, pixel_to_world, render_page, suggest_vector_bounds  # noqa: E402
from crane_plan.project_io import create_project_folder, load_project, save_project  # noqa: E402
from crane_plan.pprk_models import ApprovalSlot, ExternalDocument, ReleaseStatus, TemplateOverride  # noqa: E402
from crane_plan import report as report_module  # noqa: E402
from crane_plan.report import generate_report  # noqa: E402


def sample_project():
    project = ProjectInput(
        "Жилой дом", "Москва", 2026, "", "", -3, 45,
        SiteInput([(-50,-50),(50,-50),(50,50),(-50,50)], [(-10,-10),(10,-10),(10,10),(-10,10)]),
        [Load("Бадья",2600,100,1.8,1.8,2.4,100)], [WorkPoint(0,0,48,0)], protective_screen_possible=True,
    )
    project.organization="Тестовая организация"; project.project_code="TEST-PPRK-01"
    project.checked_by="Проверяющий"; project.approved_by="Утверждающий"
    return project


class ProjectIOTests(unittest.TestCase):
    def test_project_json_persists_release_provenance_without_schema_change(self):
        project = sample_project()
        project.catalog_version = "3.0.0-2026-10-20"
        project.calculated_at = "2026-11-30T12:00:00+03:00"
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(folder, project)
            payload = json.loads(path.read_text(encoding="utf-8"))
            restored = load_project(path)

        self.assertEqual(payload["schema_version"], 6)
        self.assertEqual(payload["app_version"], "3.4.7-research")
        self.assertEqual(payload["engine_version"], "3.2.7")
        self.assertEqual(payload["catalog_version"], "3.0.0-2026-10-20")
        self.assertEqual(payload["calculated_at"], "2026-11-30T12:00:00+03:00")
        self.assertEqual(payload["release_id"], "CRANEPLAN-3.4.7-RESEARCH")
        self.assertEqual(restored.release_id, "CRANEPLAN-3.4.7-RESEARCH")

    def test_legacy_project_loads_with_empty_calculation_provenance(self):
        project = sample_project()
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(folder, project)
            payload = json.loads(path.read_text(encoding="utf-8"))
            for key in ("app_version", "engine_version", "catalog_version", "calculated_at", "release_id"):
                payload.pop(key, None)
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            restored = load_project(path)

        self.assertEqual(restored.app_version, "")
        self.assertEqual(restored.calculated_at, "")

    def test_preliminary_plan_includes_valid_and_warning_committed_logistics(self):
        project = sample_project()
        valid = LogisticsZone(
            "STORE-VALID", LogisticsZoneKind.STORAGE,
            [(-40, -40), (-30, -40), (-30, -30), (-40, -30)],
            state=LogisticsZoneState.VALID,
        )
        warning = LogisticsZone(
            "STORE-WARNING", LogisticsZoneKind.STORAGE,
            [(30, -40), (40, -40), (40, -30), (30, -30)],
            state=LogisticsZoneState.WARNING,
        )
        project.site.logistics_zones = [valid, warning]

        _unloading, storage, unconfirmed = report_module._committed_logistics_polygons(project)

        self.assertEqual(storage, [valid.polygon, warning.polygon])
        self.assertEqual(unconfirmed, [warning])

    def test_status_overlay_can_keep_replacement_pages_free_of_red_title_watermark(self):
        status = "ПРЕДВАРИТЕЛЬНО — НЕ ДЛЯ ПРОИЗВОДСТВА РАБОТ"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replacement-pages.pdf"
            canvas = Canvas(str(path), pagesize=A4)
            for label in ("Состав проекта", "Продолжение"):
                canvas.drawString(30, 700, label)
                canvas.showPage()
            canvas.save()

            report_module._apply_document_status(
                path, status, title_page_number=None,
            )
            texts = [page.extract_text() or "" for page in PdfReader(path).pages]

        self.assertTrue(all(status not in text for text in texts))
        self.assertTrue(all("Статус: Предварительный" in text for text in texts))

    def test_graphical_stamp_uses_gray_visible_placeholders_for_empty_fields(self):
        class RecordingCanvas:
            _pagesize = A4

            def __init__(self):
                self.fill = colors.black
                self.text = []

            def setStrokeColor(self, *_args): pass
            def setLineWidth(self, *_args): pass
            def line(self, *_args): pass
            def setFont(self, *_args): pass
            def setFillColor(self, value): self.fill = value
            def drawString(self, _x, _y, value): self.text.append((value, self.fill))
            def drawCentredString(self, _x, _y, value): self.text.append((value, self.fill))

        project = sample_project()
        project.organization = ""
        project.name = ""
        project.project_code = ""
        project.author = ""
        project.checked_by = ""
        project.approved_by = ""
        canvas = RecordingCanvas()

        report_module._project_stamp(canvas, project, "Стройгенплан")

        placeholders = [(text, color) for text, color in canvas.text if "Не заполнено" in text]
        self.assertGreaterEqual(len(placeholders), 6)
        self.assertTrue(all(color == colors.HexColor("#808080") for _text, color in placeholders))
        self.assertFalse(any("___" in text for text, _color in canvas.text))

    def test_schema_v3_loads_with_safe_default_release_configuration(self):
        project = sample_project()
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(folder, project)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["schema_version"] = 3
            payload.pop("pprk_release", None)
            payload["future_project_field"] = "ignored"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            restored = load_project(path)

        self.assertEqual(restored.schema_version, 6)
        self.assertEqual(restored.pprk_release.status, ReleaseStatus.PRELIMINARY)
        self.assertEqual(len(restored.pprk_release.approvals), 8)

    def test_schema_v4_persists_full_release_configuration(self):
        project = sample_project()
        project.pprk_release.title = "Полный комплект ППРк"
        project.pprk_release.object_address = "Испытательный адрес"
        project.pprk_release.approvals = [ApprovalSlot(organization="Заказчик", full_name="Иванов И.И.")]
        project.pprk_release.external_documents = [
            ExternalDocument("foundation", "Проект фундамента", required=True, present=False)
        ]
        project.pprk_release.overrides = [TemplateOverride("general.p1", "1.0", "Текст пользователя")]
        project.pprk_release.status = ReleaseStatus.REVIEW
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(folder, project)
            payload = json.loads(path.read_text(encoding="utf-8"))
            restored = load_project(path)

        self.assertEqual(payload["schema_version"], 6)
        self.assertEqual(payload["pprk_release"]["status"], "REVIEW")
        self.assertEqual(restored.pprk_release, project.pprk_release)

    def test_project_json_persists_selected_scenario_and_verification_summaries(self):
        project = sample_project()
        scenarios = [{"status": "PASS"}, {"status": "BLOCKED"}]
        verifications = [
            {"scenario_index": 0, "status": "VERIFIED", "input_sha256": "a" * 64},
            {"scenario_index": 1, "status": "REJECTED", "input_sha256": "b" * 64},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(
                folder,
                project,
                scenarios,
                selected_scenario_index=0,
                scenario_verifications=verifications,
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["scenarios"], scenarios)
            self.assertEqual(payload["selected_scenario_index"], 0)
            self.assertEqual(payload["scenario_verifications"], verifications)
            self.assertEqual(load_project(path).name, project.name)

    def test_load_confirmation_defaults_false_and_round_trips(self):
        project = sample_project()
        self.assertFalse(project.loads_verified)
        project.loads_verified = True
        self.assertTrue(project.to_dict()["loads_verified"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            save_project(folder, project)
            self.assertTrue(load_project(folder).loads_verified)

    def test_legacy_project_without_load_confirmation_defaults_false(self):
        project = sample_project()
        with tempfile.TemporaryDirectory() as tmp:
            folder = create_project_folder(tmp, project)
            path = save_project(folder, project)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("loads_verified", None)
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(load_project(path).loads_verified)

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = sample_project()
            project.plan_crop_box=(.1,.2,.9,.8); project.plan_background_intensity=.42
            project.floors=24; project.tie_length_m=12; project.tie_angle_deg=60; project.section_building_contour=[(0,0),(20,0),(20,60),(0,60)]
            folder = create_project_folder(tmp, project)
            save_project(folder, project)
            loaded = load_project(folder)
            self.assertEqual(loaded.name, project.name)
            self.assertEqual(loaded.site.building, project.site.building)
            self.assertEqual(loaded.project_code, "TEST-PPRK-01")
            self.assertEqual(loaded.plan_crop_box, (.1,.2,.9,.8))
            self.assertEqual(loaded.plan_background_intensity, .42)
            self.assertEqual(loaded.floors,24)
            self.assertEqual(loaded.section_building_contour,[(0,0),(20,0),(20,60),(0,60)])

    def test_two_immediate_saves_create_two_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=sample_project(); folder=create_project_folder(tmp,project)
            save_project(folder,project); save_project(folder,project)
            self.assertEqual(len(list((folder/"revisions").glob("*.json"))),2)


class PdfWorkspaceTests(unittest.TestCase):
    def test_display_size_enlarges_source_above_one_hundred_percent(self):
        self.assertEqual(display_size((800, 600), 1.5), (1200, 900))
        self.assertEqual(display_size((801, 601), 0.5), (400, 300))

    def test_display_size_rejects_non_positive_scale(self):
        with self.assertRaisesRegex(ValueError, "положительным"):
            display_size((800, 600), 0)

    def test_scrolled_canvas_point_round_trips_through_document_coordinates(self):
        viewport = PdfViewportTransform(scale=2.5)
        canvas_point = (760.0, 540.0)
        document_point = viewport.view_to_document(canvas_point)
        self.assertEqual(document_point, (304.0, 216.0))
        self.assertEqual(viewport.document_to_view(document_point), canvas_point)

    def test_viewport_zoom_keeps_document_point_under_cursor(self):
        viewport=PdfViewportTransform(scale=1.0,offset_x=15,offset_y=-8)
        cursor=(320,240); before=viewport.view_to_document(cursor)
        viewport.zoom_at(cursor,2.0)
        self.assertAlmostEqual(viewport.view_to_document(cursor)[0],before[0])
        self.assertAlmostEqual(viewport.view_to_document(cursor)[1],before[1])
        viewport.pan_by(30,-12)
        self.assertEqual(viewport.document_to_view(before),(350,228))

    def test_calibration(self):
        scale = calibration_m_per_pixel((10,10),(110,10),20)
        self.assertEqual(scale,0.2)
        self.assertEqual(pixel_to_world((20,0),(10,10),scale),(2,2))

    def test_vector_pdf_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"vector.pdf"; c=Canvas(str(path))
            for i in range(12): c.line(10,i*10+10,200,i*10+10)
            c.drawString(20,200,"Vector plan"); c.save()
            result=inspect_pdf(path)
            self.assertTrue(result.likely_vector)
            self.assertEqual(result.pages,1)
            bounds=suggest_vector_bounds(path)
            self.assertLess(bounds[0],bounds[2])

    def test_render_page_crops_and_fades_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"crop.pdf"; c=Canvas(str(path),pagesize=(400,200))
            c.setFillColorRGB(0,0,0); c.rect(0,0,200,200,stroke=0,fill=1); c.save()
            cropped=render_page(path,0,1.0,(0,0,.5,1),.35)
            self.assertEqual(cropped.size,(200,200))
            self.assertGreater(sum(cropped.getpixel((100,100)))/3,150)
            right=render_page(path,0,1.0,(.5,0,1,1),.35)
            self.assertGreater(sum(right.getpixel((100,100)))/3,245)


class ReportTests(unittest.TestCase):
    def test_preliminary_red_status_text_is_only_on_title_page(self):
        project = sample_project()
        scenario = ScenarioResult(
            "PASS", [Placement("c", "130 EC-B 6", -20, 0, [0], 25, 55)],
            [], [], 3.5, 1,
        )
        full_status = "ПРЕДВАРИТЕЛЬНО — НЕ ДЛЯ ПРОИЗВОДСТВА РАБОТ"
        with tempfile.TemporaryDirectory() as tmp:
            path = generate_report(
                Path(tmp) / "preliminary.pdf",
                project,
                [scenario],
                document_status=full_status,
            )
            texts = [page.extract_text() or "" for page in PdfReader(path).pages]

        self.assertIn(full_status, texts[0])
        self.assertTrue(all(full_status not in text for text in texts[1:]))
        self.assertTrue(all("Статус: Предварительный" in text for text in texts[1:]))

    def test_generated_pprk_contains_separate_sozr_sheet_and_warning_comment(self):
        project=sample_project()
        project.warning_acceptances=[WarningAcceptance("WARN-1","a"*64,"согласовано с ответственным специалистом")]
        sozr=SOZRPlan("K1",30,(),(),(),(),"SOZR-1.0",0,0)
        placement=Placement("c1","130 EC-B 6",0,0,[0],30,50,30,sozr_plan=sozr)
        scenario=ScenarioResult("PASS",[placement],[],[],routes=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(Path(tmp)/"sozr-report.pdf",project,[scenario])
            text="\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
        self.assertIn("СОЗР",text)
        self.assertIn("согласовано с ответственным специалистом",text)

    def test_unverified_preview_has_not_for_release_watermark(self):
        project=sample_project()
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",-20,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(
                Path(tmp)/"expert.pdf",
                project,
                [scenario],
                document_status="НЕ ДЛЯ ВЫПУСКА — ТРЕБУЕТСЯ ЭКСПЕРТНАЯ ПРОВЕРКА",
            )
            texts=[page.extract_text() or "" for page in PdfReader(path).pages]
            self.assertIn("НЕ ДЛЯ ВЫПУСКА", texts[0])
            self.assertIn("ТРЕБУЕТСЯ ЭКСПЕРТНАЯ ПРОВЕРКА", texts[0])
            self.assertTrue(all("НЕ ДЛЯ ВЫПУСКА" not in text for text in texts[1:]))

    def test_rejected_preview_has_rejection_watermark(self):
        project=sample_project()
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",-20,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(
                Path(tmp)/"rejected.pdf",
                project,
                [scenario],
                document_status="НЕ ДЛЯ ВЫПУСКА — ВАРИАНТ ОТКЛОНЁН",
            )
            text="\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
            self.assertIn("НЕ ДЛЯ ВЫПУСКА",text)
            self.assertIn("ВАРИАНТ ОТКЛОНЁН",text)

    def test_verified_report_has_no_watermark(self):
        project=sample_project()
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",-20,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(Path(tmp)/"verified.pdf",project,[scenario])
            text="\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
            self.assertNotIn("НЕ ДЛЯ ВЫПУСКА",text)

    def test_report_is_readable_and_multipage(self):
        project=sample_project()
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",-20,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(Path(tmp)/"report.pdf",project,[scenario])
            reader=PdfReader(path)
            self.assertGreaterEqual(len(reader.pages),4)
            text="\n".join(page.extract_text() or "" for page in reader.pages)
            self.assertIn("130 EC-B 6",text)
            self.assertIn("Жилой дом",text)
            self.assertIn("ТИПОВЫЕ СХЕМЫ СТРОПОВКИ",text)
            self.assertIn("ТЕХНОЛОГИЧЕСКАЯ СХЕМА ПОДЪЁМА",text)
            self.assertIn("TEST-PPRK-01",text)

    def test_report_can_select_and_reorder_pages(self):
        project=sample_project()
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",-20,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            full=generate_report(Path(tmp)/"full.pdf",project,[scenario])
            full_reader=PdfReader(full); last=len(full_reader.pages)-1
            selected=generate_report(Path(tmp)/"selected.pdf",project,[scenario],selected_pages=[last,0])
            reader=PdfReader(selected)
            self.assertEqual(len(reader.pages),2)
            self.assertIn("СХЕМА СОВМЕСТНОЙ РАБОТЫ",reader.pages[0].extract_text())
            self.assertIn("ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ",reader.pages[1].extract_text())

    def test_report_projects_markup_onto_source_plan_and_allows_blank_author(self):
        project=sample_project(); project.author=""; project.email=""
        scenario=ScenarioResult("PASS",[Placement("c","130 EC-B 6",0,0,[0],25,55)],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"plan.pdf"; c=Canvas(str(source),pagesize=A4)
            c.setFont("Helvetica",12); c.drawString(50,780,"SOURCE PLAN"); c.rect(80,120,430,550); c.save()
            section=Path(tmp)/"section.pdf"; c=Canvas(str(section),pagesize=A4)
            c.drawString(50,780,"SOURCE SECTION"); c.rect(220,120,170,520); c.save()
            project.source_plan_pdf=str(source); project.plan_m_per_pixel=.2
            project.plan_origin_x_px=300; project.plan_origin_y_px=400
            project.source_section_pdf=str(section); project.section_m_per_pixel=.1
            project.section_origin_x_px=300; project.section_origin_y_px=900
            project.section_axis_dx=0; project.section_axis_dy=-1
            project.plan_background_intensity=1.0; project.section_background_intensity=1.0
            path=generate_report(Path(tmp)/"report.pdf",project,[scenario])
            reader=PdfReader(path); text="\n".join(page.extract_text() or "" for page in reader.pages)
            self.assertIn("Эскиз спроецирован",text)
            self.assertIn("Привязка выполнена",text)
            self.assertIn("Не заполнено",text)
            self.assertNotIn("____________________________",text)
            self.assertIn("SOURCE PLAN",text)
            self.assertIn("SOURCE SECTION",text)

    def test_joint_crane_sheet_contains_calculated_sectors(self):
        project=sample_project()
        p1=Placement("c1","130 EC-B 6",-25,0,[0],25,55,60,[0,1],58,320,410,345,375)
        p2=Placement("c2","130 EC-B 6",25,0,[],25,55,60,[2,3],61,130,220,165,195)
        joint=JointCranePlan(50,5,2,3,2,2,True,2200,[(-10,-20),(10,-20),(10,20),(-10,20)],[],2,2,4,["Этап 1","Этап 2","Этап 3","Этап 4"])
        scenario=ScenarioResult("PASS_WITH_CONDITIONS",[p1,p2],[],[],3.5,1,joint)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(Path(tmp)/"joint.pdf",project,[scenario])
            reader=PdfReader(path); coordination=reader.pages[-2]; schedule=reader.pages[-1]
            text=(coordination.extract_text() or "")+(schedule.extract_text() or "")
            self.assertGreater(float(coordination.mediabox.width),1100)
            self.assertGreater(float(schedule.mediabox.width),1100)
            self.assertIn("130 EC-B 6",text)
            self.assertIn("5.0",text)
            self.assertIn("320.0",text)
            self.assertIn("3.0",text)
            self.assertIn("4.0",text)

    def test_report_contains_tie_in_schedule(self):
        project=sample_project(); project.parapet_m=90; project.floors=30; project.tie_length_m=12; project.tie_angle_deg=60
        project.section_building_contour=[(0,0),(22,0),(22,90),(0,90)]
        placement=Placement(
            "c","130 EC-B 6",-10,0,[0],25,87.8,25,
            max_free_standing_height_m=44.4,accepted_crane_height_m=89.4,
            tie_in_levels_m=[38.4,63.4],tie_in_stage_sections=[5,4],total_additional_sections=9,
            required_tie_length_m=5.8,tie_geometry_ok=True,tie_nearest_floors=[13,21],
        )
        scenario=ScenarioResult("PASS_WITH_CONDITIONS",[placement],[],[],3.5,1)
        with tempfile.TemporaryDirectory() as tmp:
            path=generate_report(Path(tmp)/"ties.pdf",project,[scenario])
            text="\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
            self.assertIn("К1/П1",text)
            self.assertIn("38.4",text)
            self.assertIn("проектом пристёжек",text)


if __name__ == "__main__":
    unittest.main()
