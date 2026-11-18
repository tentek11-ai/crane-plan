import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import APP_TITLE  # noqa: E402
from crane_plan.engine.service import ENGINE_VERSION  # noqa: E402


class VersionConsistencyTests(unittest.TestCase):
    def test_ui_release_can_advance_without_invalidating_unchanged_engine(self):
        release_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()

        self.assertEqual(release_version, "3.2.10")
        self.assertEqual(ENGINE_VERSION, "3.2.6")
        self.assertIn(release_version, APP_TITLE)


if __name__ == "__main__":
    unittest.main()
