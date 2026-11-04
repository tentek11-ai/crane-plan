import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
import re
import sys


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from pypdf import PdfReader  # noqa: E402

from crane_plan.models import ProjectInput, SiteInput  # noqa: E402
from crane_plan.pprk_composer import (  # noqa: E402
    PPRKBundle,
    PPRKContentsEntry,
    PPRKDocumentPart,
    PPRKSheet,
)
from crane_plan.pprk_models import CompletenessIssue, ReleaseStatus  # noqa: E402
from crane_plan.pprk_text_report import (  # noqa: E402
    build_explanatory_note_story,
    render_pprk_text_report,
)
from crane_plan.report import generate_report  # noqa: E402


def _sheet(part_id, title, kind, page, **changes):
    values = dict(
        sheet_id=part_id,
        title=title,
        kind=kind,
        page_number=page,
    )
    values.update(changes)
    return PPRKSheet(**values)


def sample_bundle(*, long_text=False):
    title_fields = (
        ("title", "ППРк на возведение монолитного здания"),
        ("lifting_equipment_type", "Башенный кран"),
        ("crane_model", "Liebherr 130 EC-B 6"),
        ("crane_configurations", "60 м; 6 т"),
        ("approval_marks", "УТВЕРЖДАЮ / СОГЛАСОВАНО"),
        ("object_name", "Жилой дом"),
        ("object_address", "г. Москва, ул. Проектная, д. 1"),
        ("organization", "ООО Проект"),
        ("project_code", "ППРК-01"),
        ("developer_position", "Главный инженер проекта"),
        ("developer_name", "⟦НЕ ЗАПОЛНЕНО: developer_name⟧"),
        ("developer_date", "04.11.2026"),
        ("manager_position", "Технический директор"),
        ("manager_name", "Петров П.П."),
        ("manager_date", "04.11.2026"),
        ("issue_city", "Москва"),
        ("issue_year", "2026"),
    )
    approvals = tuple(
        ("Организация", "Должность", f"Фамилия {index}", "Подпись", "04.11.2026")
        for index in range(1, 9)
    )
    general_text = (
        "Проект определяет безопасную организацию работ башенным краном. "
        "Все численные параметры принимаются из проверенного расчётного протокола."
    )
    if long_text:
        general_text = "\n\n".join(
            f"Пункт {index}. {general_text} Контрольная метка LONG-{index:02d}."
            for index in range(1, 46)
        )
    safety_text = (
        "Перемещение груза над людьми запрещается. "
        "Работы выполняются по утвержденным схемам строповки."
    )
    parts = (
        PPRKDocumentPart(
            "service.title",
            "Титульный лист",
            "service",
            (_sheet("service.title", "Титульный лист", "service", 1, fields=title_fields),),
        ),
        PPRKDocumentPart(
            "service.approvals",
            "Лист согласований",
            "service",
            (_sheet("service.approvals", "Лист согласований", "service", 2, approval_slots=approvals),),
        ),
        PPRKDocumentPart(
            "service.familiarization",
            "Лист регистрации ознакомления",
            "service",
            (_sheet("service.familiarization", "Лист регистрации ознакомления", "service", 3),),
        ),
        PPRKDocumentPart(
            "service.contents",
            "Состав проекта",
            "service",
            (_sheet("service.contents", "Состав проекта", "service", 4),),
        ),
        PPRKDocumentPart(
            "section.general",
            "Общие данные и назначение ППРк",
            "note",
            (_sheet("section.general", "Общие данные и назначение ППРк", "note", 5, section_id="general"),),
            rendered_text=general_text,
        ),
        PPRKDocumentPart(
            "section.safe_operations",
            "Безопасное производство работ с применением ПС",
            "note",
            (_sheet("section.safe_operations", "Безопасное производство работ с применением ПС", "note", 6, section_id="safe_operations"),),
            rendered_text=safety_text,
        ),
    )
    contents = tuple(
        PPRKContentsEntry(
            sheet.sheet_id,
            part.part_id,
            sheet.title,
            str(sheet.page_number),
            part.kind,
        )
        for part in parts
        for sheet in part.sheets
    )
    return PPRKBundle(
        parts=parts,
        contents=contents,
        included_section_ids=("general", "safe_operations"),
        inclusion_reasons=(("general", "required:always"), ("safe_operations", "required:always")),
        exclusion_reasons=(),
        completeness_issues=(
            CompletenessIssue(
                "PPRK_TITLE_FIELD_REQUIRED",
                "Не заполнено имя разработчика.",
                True,
                "title/developer_name",
            ),
        ),
        requested_status=ReleaseStatus.PRELIMINARY,
        effective_status=ReleaseStatus.PRELIMINARY,
        production_allowed=False,
    )


def sample_project():
    return ProjectInput(
        "Жилой дом",
        "Москва",
        2026,
        "",
        "",
        -3,
        45,
        SiteInput(
            [(-50, -50), (50, -50), (50, 50), (-50, 50)],
            [(-10, -10), (10, -10), (10, 10), (-10, 10)],
        ),
        [],
        [],
    )


class PPRKTextReportTests(unittest.TestCase):
    def test_bundle_pdf_renders_exact_front_matter_order_and_eight_approvals(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = render_pprk_text_report(Path(temporary) / "bundle.pdf", sample_bundle())
            reader = PdfReader(str(path))
            texts = [page.extract_text() or "" for page in reader.pages]

        self.assertIn("ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ", texts[0])
        self.assertIn("ЛИСТ СОГЛАСОВАНИЙ", texts[1])
        self.assertIn("ЛИСТ РЕГИСТРАЦИИ ОЗНАКОМЛЕНИЯ", texts[2])
        self.assertIn("СОСТАВ ПРОЕКТА", texts[3])
        self.assertEqual(texts[1].count("СОГЛАСОВАНО"), 8)
        self.assertIn("Общие данные и назначение ППРк", texts[3])
        self.assertIn("Безопасное производство работ с применением ПС", texts[3])

    def test_contents_page_does_not_silently_drop_bundle_entries(self):
        bundle = sample_bundle()
        extra_parts = tuple(
            PPRKDocumentPart(
                f"appendix.extra-{index}",
                f"Приложение контрольное {index:02d}",
                "appendix",
                (
                    _sheet(
                        f"appendix.extra-{index}",
                        f"Приложение контрольное {index:02d}",
                        "appendix",
                        6 + index,
                    ),
                ),
            )
            for index in range(1, 35)
        )
        extra_contents = tuple(
            PPRKContentsEntry(
                part.sheets[0].sheet_id,
                part.part_id,
                part.title,
                str(part.sheets[0].page_number),
                part.kind,
            )
            for part in extra_parts
        )
        bundle = replace(
            bundle,
            parts=(*bundle.parts, *extra_parts),
            contents=(*bundle.contents, *extra_contents),
        )

        with tempfile.TemporaryDirectory() as temporary:
            path = render_pprk_text_report(Path(temporary) / "contents.pdf", bundle)
            contents_text = PdfReader(str(path)).pages[3].extract_text() or ""

        self.assertIn("Приложение контрольное 34", contents_text)

    def test_bundle_pdf_contains_all_note_text_visible_placeholder_and_no_master_tokens(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = render_pprk_text_report(
                Path(temporary) / "long.pdf", sample_bundle(long_text=True), author=""
            )
            reader = PdfReader(str(path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)

        self.assertGreater(len(reader.pages), 6)
        self.assertIn("ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", text)
        self.assertIn("LONG-01", text)
        self.assertIn("LONG-45", text)
        self.assertIn("НЕ ЗАПОЛНЕНО: developer_name", text)
        self.assertIn("Перемещение груза над людьми запрещается", text)
        for forbidden in ("Тружеников", "Хамовник", "АрхиКом", "AC-TRZ"):
            self.assertNotIn(forbidden, text)

    def test_contents_uses_actual_start_page_when_a_section_wraps(self):
        safety_title = "Безопасное производство работ с применением ПС"
        with tempfile.TemporaryDirectory() as temporary:
            path = render_pprk_text_report(
                Path(temporary) / "wrapped.pdf", sample_bundle(long_text=True)
            )
            reader = PdfReader(str(path))
            pages = [page.extract_text() or "" for page in reader.pages]

        actual_page = next(
            index for index, text in enumerate(pages[4:], start=5) if safety_title in text
        )
        self.assertGreater(actual_page, 6)
        self.assertRegex(
            pages[3],
            re.compile(re.escape(safety_title) + r"\s+" + str(actual_page)),
        )

    def test_story_is_bundle_driven_and_keeps_each_included_section(self):
        story = build_explanatory_note_story(sample_bundle())
        rendered = " ".join(
            getattr(item, "text", "")
            for item in story
            if getattr(item, "text", "")
        )

        self.assertIn("Общие данные и назначение ППРк", rendered)
        self.assertIn("Безопасное производство работ с применением ПС", rendered)
        self.assertIn("Все численные параметры", rendered)

    def test_generate_report_accepts_bundle_without_breaking_blank_author(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = generate_report(
                Path(temporary) / "report.pdf",
                sample_project(),
                [],
                bundle=sample_bundle(),
            )
            text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)

        self.assertIn("ПРОЕКТ ПРОИЗВОДСТВА РАБОТ КРАНАМИ", text)
        self.assertIn("ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", text)
        self.assertNotIn("None", text)


if __name__ == "__main__":
    unittest.main()
