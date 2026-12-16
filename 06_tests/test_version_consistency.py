import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import APP_TITLE, APP_VERSION  # noqa: E402
from crane_plan import __version__  # noqa: E402
from crane_plan.engine.service import ENGINE_VERSION  # noqa: E402
from crane_plan.release_identity import RELEASE_ID  # noqa: E402


class VersionConsistencyTests(unittest.TestCase):
    def test_release_and_engine_versions_match_the_calculation_change(self):
        release_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()

        self.assertEqual(release_version, "3.4.7-research")
        self.assertEqual(APP_VERSION, release_version)
        self.assertEqual(__version__, release_version)
        self.assertEqual(ENGINE_VERSION, "3.2.7")
        self.assertEqual(RELEASE_ID, "CRANEPLAN-3.4.7-RESEARCH")
        self.assertIn(release_version, APP_TITLE)

    def test_user_facing_release_documents_name_research_release(self):
        for path in (ROOT / "README.md", ROOT / "07_docs" / "USER_GUIDE.md"):
            with self.subTest(path=path):
                self.assertIn("3.4.7-research", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
