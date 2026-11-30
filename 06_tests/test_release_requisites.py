import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.models import ProjectInput, SiteInput  # noqa: E402
from crane_plan.release_requisites import (  # noqa: E402
    find_incomplete_release_requisites,
    format_preliminary_release_prompt,
)


def project():
    return ProjectInput(
        "Объект", "Москва", 2026, "Автор", "", 0, 15,
        SiteInput([(-10, -10), (10, -10), (10, 10), (-10, 10)], [(-2, -2), (2, -2), (2, 2), (-2, 2)]),
        [], [], organization="Организация", project_code="CODE",
    )


class ReleaseRequisiteTests(unittest.TestCase):
    def test_blank_and_confirmation_marker_are_reported_in_russian(self):
        item = project()
        item.pprk_release.title = "ППРк"
        item.pprk_release.object_address = "Москва (требует подтверждения)"

        issues = find_incomplete_release_requisites(item)
        by_id = {issue.field_id: issue for issue in issues}

        self.assertIn("object_address", by_id)
        self.assertEqual(by_id["object_address"].reason, "требует подтверждения")
        self.assertIn("developer_position", by_id)
        self.assertEqual(by_id["developer_position"].reason, "не заполнено")
        self.assertNotIn("organization", by_id)
        self.assertNotIn("project_code", by_id)
        text = format_preliminary_release_prompt(issues)
        self.assertIn("Адрес объекта — требует подтверждения", text)
        self.assertIn("Сформировать предварительный комплект", text)

    def test_complete_administrative_data_returns_no_issues(self):
        item = project()
        config = item.pprk_release
        values = {
            "title": "ППРк", "object_address": "Адрес",
            "developer_position": "Инженер", "developer_name": "Иванов И.И.",
            "developer_date": "2026-11-30", "manager_position": "ГИП",
            "manager_name": "Петров П.П.", "manager_date": "2026-11-30",
            "issue_city": "Москва", "issue_year": 2026, "issue_date": "2026-11-30",
        }
        for name, value in values.items():
            setattr(config, name, value)

        self.assertEqual(find_incomplete_release_requisites(item), ())


if __name__ == "__main__":
    unittest.main()
