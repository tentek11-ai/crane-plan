import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import APP_TITLE, APP_VERSION  # noqa: E402
from crane_plan import __version__  # noqa: E402
from crane_plan.engine.service import ENGINE_VERSION  # noqa: E402


class VersionConsistencyTests(unittest.TestCase):
    def test_release_and_engine_versions_match_the_calculation_change(self):
        release_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()

        self.assertEqual(release_version, "3.4.2")
        self.assertEqual(APP_VERSION, release_version)
        self.assertEqual(__version__, release_version)
        self.assertEqual(ENGINE_VERSION, "3.2.7")
        self.assertIn(release_version, APP_TITLE)


if __name__ == "__main__":
    unittest.main()
