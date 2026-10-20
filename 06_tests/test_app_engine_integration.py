import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import CranePlanApp  # noqa: E402
import crane_plan.app as app_module  # noqa: E402


class FakeBooleanVar:
    def __init__(self, value=True, **_kwargs):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class AppEngineIntegrationTests(unittest.TestCase):
    def test_invalidate_load_confirmation_clears_stale_results(self):
        app = object.__new__(CranePlanApp)
        app.loads_verified = FakeBooleanVar(True)
        app.scenarios = [object()]
        app.scenario_verifications = [object()]
        app.selected_release_index = 0

        app._invalidate_load_confirmation()

        self.assertFalse(app.loads_verified.get())
        self.assertEqual(app.scenarios, [])
        self.assertEqual(app.scenario_verifications, [])
        self.assertIsNone(app.selected_release_index)

    def test_delete_load_invalidates_confirmation_after_actual_delete(self):
        class Tree:
            def selection(self):
                return ("row",)

            def index(self, _item):
                return 0

            def delete(self, _item):
                return None

        app = object.__new__(CranePlanApp)
        app.load_tree = Tree()
        app.work_points = [SimpleNamespace(load_index=0)]
        app.status = SimpleNamespace(set=lambda _value: None)
        calls = []
        app._invalidate_load_confirmation = lambda: calls.append("invalidated")

        app.delete_load()

        self.assertEqual(calls, ["invalidated"])

    def test_edit_load_invalidates_confirmation_after_save(self):
        saved_commands = []

        class Widget:
            def __init__(self, *_args, **kwargs):
                if kwargs.get("text") == "Сохранить":
                    saved_commands.append(kwargs["command"])

            def grid(self, *_args, **_kwargs):
                return self

        class Dialog(Widget):
            def title(self, *_args):
                pass

            def configure(self, **_kwargs):
                pass

            def transient(self, *_args):
                pass

            def grab_set(self):
                pass

            def destroy(self):
                pass

        class Tree:
            def selection(self):
                return ("row",)

            def item(self, _item, option=None, **kwargs):
                if option == "values":
                    return ("Бадья", 2600, 100, 1.8, 1.8, 2.4, 10, "да")
                self.saved = kwargs["values"]

        app = object.__new__(CranePlanApp)
        app.load_tree = Tree()
        calls = []
        app._invalidate_load_confirmation = lambda: calls.append("invalidated")
        with (
            patch.object(app_module.tk, "Toplevel", Dialog),
            patch.object(app_module.tk, "StringVar", FakeBooleanVar),
            patch.object(app_module.tk, "BooleanVar", FakeBooleanVar),
            patch.object(app_module.ttk, "Label", Widget),
            patch.object(app_module.ttk, "Entry", Widget),
            patch.object(app_module.ttk, "Checkbutton", Widget),
            patch.object(app_module.ttk, "Button", Widget),
        ):
            app.edit_load()
            saved_commands[0]()

        self.assertEqual(calls, ["invalidated"])


if __name__ == "__main__":
    unittest.main()
