from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ARTICLE_ROOT = ROOT / "08_dissertation" / "04_article_1_crane_placement"
PRIVATE_EVIDENCE = ROOT / "11_backups" / "article_1_evidence_private"

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\d)(?:\+7|8)[\s()\-]*\d{3}[\s()\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)")


def public_article_files(root: Path) -> list[Path]:
    suffixes = {".md", ".csv", ".json", ".txt"}
    return sorted(path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in suffixes)


class ArticleEvidenceHygieneTests(unittest.TestCase):
    def test_private_evidence_directory_is_git_ignored(self):
        result = subprocess.run(
            ["git", "check-ignore", "-q", str(PRIVATE_EVIDENCE)],
            cwd=ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 0)

    def test_public_article_tree_contains_no_email_or_phone(self):
        violations: list[str] = []
        for path in public_article_files(ARTICLE_ROOT):
            text = path.read_text(encoding="utf-8")
            if EMAIL_RE.search(text) or PHONE_RE.search(text):
                violations.append(str(path.relative_to(ROOT)))
        self.assertEqual(violations, [])

    def test_editorial_matrix_covers_all_rejection_reasons(self):
        matrix = ARTICLE_ROOT / "EDITORIAL_RESPONSE_MATRIX.md"
        terminology = ARTICLE_ROOT / "TERMINOLOGY.md"
        self.assertTrue(matrix.is_file(), "editorial response matrix is missing")
        self.assertTrue(terminology.is_file(), "terminology rules are missing")

        matrix_text = matrix.read_text(encoding="utf-8")
        required_codes = {
            "LITERATURE_REVIEW",
            "ABBREVIATION",
            "OBJECT_DESCRIPTION",
            "UNSUPPORTED_CLAIMS",
        }
        present_codes = set(re.findall(r"`([A-Z_]+)`", matrix_text))
        self.assertTrue(required_codes.issubset(present_codes))

        terminology_text = terminology.read_text(encoding="utf-8")
        self.assertIn("аннотации", terminology_text.lower())
        self.assertIn("основном тексте", terminology_text.lower())
        self.assertIn("проект производства работ кранами (ППРк)", terminology_text)


if __name__ == "__main__":
    unittest.main()
