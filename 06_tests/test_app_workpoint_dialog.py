import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import CranePlanApp  # noqa: E402


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class WorkPointDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The bundled Windows Tcl runtime cannot reliably create a second Tk
        # interpreter in the same process after the first one is destroyed.
        cls.app = CranePlanApp(resource_root=ROOT)
        cls.app.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def setUp(self):
        for child in self.app.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        self.app.work_points.clear()
        self.app.parapet.set("30")
        for row in self.app.load_tree.get_children():
            values = list(self.app.load_tree.item(row, "values"))
            values[7] = "нет"
            self.app.load_tree.item(row, values=values)

    def test_height_entry_is_shown_when_project_elevation_is_temporarily_empty(self):
        app = self.app
        first = app.load_tree.get_children()[0]
        values = list(app.load_tree.item(first, "values"))
        values[7] = "да"
        app.load_tree.item(first, values=values)
        app.parapet.set("")
        app._add_work_point_dialog((10.0, 15.0), (100.0, 150.0))
        app.update_idletasks()

        dialog = next(
            child
            for child in app.winfo_children()
            if isinstance(child, tk.Toplevel) and child.title() == "Точка подачи груза"
        )
        height_entries = [
            child
            for child in descendants(dialog)
            if child.winfo_class() in {"TEntry", "Entry"}
            and int(child.grid_info().get("row", -1)) == 1
        ]

        self.assertEqual(len(height_entries), 1)
        self.assertEqual(height_entries[0].get(), "")
        height_entries[0].insert(0, "37,5")
        add_button = next(
            child
            for child in descendants(dialog)
            if child.winfo_class() == "TButton" and child.cget("text") == "Добавить"
        )
        with patch("crane_plan.app.messagebox.showerror", side_effect=AssertionError("unexpected dialog error")):
            add_button.invoke()

        self.assertEqual(len(app.work_points), 1)
        self.assertEqual(app.work_points[0].level_m, 37.5)
        self.assertIn(values[0], app.status.get())

    def test_delivery_point_dialog_lists_only_active_loads_and_preserves_catalogue_index(self):
        """Catches inactive rows being selectable and saved as a delivery-point load."""
        app = self.app
        rows = app.load_tree.get_children()
        active_row = rows[1]
        active_values = list(app.load_tree.item(active_row, "values"))
        active_values[7] = "да"
        app.load_tree.item(active_row, values=active_values)

        app._add_work_point_dialog((10.0, 15.0), (100.0, 150.0))
        app.update_idletasks()
        dialog = next(
            child
            for child in app.winfo_children()
            if isinstance(child, tk.Toplevel) and child.title() == "Точка подачи груза"
        )
        combo = next(
            child for child in descendants(dialog)
            if child.winfo_class() == "TCombobox"
        )
        self.assertEqual(tuple(combo.cget("values")), (active_values[0],))

        add_button = next(
            child for child in descendants(dialog)
            if child.winfo_class() == "TButton" and child.cget("text") == "Добавить"
        )
        with patch("crane_plan.app.messagebox.showerror", side_effect=AssertionError("unexpected dialog error")):
            add_button.invoke()

        self.assertEqual(len(app.work_points), 1)
        self.assertEqual(app.work_points[0].load_index, 1)

    def test_load_tab_exposes_direct_include_and_exclude_buttons(self):
        buttons = {
            child.cget("text"): child
            for child in descendants(self.app.tabs["4. Грузы"])
            if child.winfo_class() == "TButton"
        }
        self.assertIn("Включить выбранные в проект", buttons)
        self.assertIn("Исключить выбранные из проекта", buttons)
        self.assertIs(
            buttons["Включить выбранные в проект"].master,
            buttons["Исключить выбранные из проекта"].master,
        )
        self.assertIsNot(
            buttons["Включить выбранные в проект"].master,
            buttons["Удалить выбранный груз"].master,
        )

    def test_selected_loads_can_be_included_without_changing_other_columns(self):
        app = self.app
        rows = app.load_tree.get_children()[:2]
        first = list(app.load_tree.item(rows[0], "values"))
        first[7] = "да"
        app.load_tree.item(rows[0], values=first)
        before = {row: tuple(app.load_tree.item(row, "values")) for row in rows}
        app.load_tree.selection_set(*rows)

        with patch.object(app, "_invalidate_load_confirmation") as invalidate:
            app.set_selected_loads_active(True)

        invalidate.assert_called_once_with()
        for row in rows:
            after = tuple(app.load_tree.item(row, "values"))
            self.assertEqual(after[7], "да")
            self.assertEqual(after[:7], before[row][:7])
            self.assertEqual(after[8:], before[row][8:])
        self.assertIn("1", app.status.get())

    def test_selected_loads_can_be_excluded_as_a_group(self):
        app = self.app
        rows = app.load_tree.get_children()[:2]
        for row in rows:
            values = list(app.load_tree.item(row, "values"))
            values[7] = "да"
            app.load_tree.item(row, values=values)
        app.load_tree.selection_set(*rows)

        with patch.object(app, "_invalidate_load_confirmation") as invalidate:
            app.set_selected_loads_active(False)

        invalidate.assert_called_once_with()
        self.assertEqual(
            [app.load_tree.item(row, "values")[7] for row in rows],
            ["нет", "нет"],
        )

    def test_repeated_activation_is_a_noop_with_truthful_status(self):
        app = self.app
        row = app.load_tree.get_children()[0]
        values = list(app.load_tree.item(row, "values"))
        values[7] = "да"
        app.load_tree.item(row, values=values)
        before = tuple(app.load_tree.item(row, "values"))
        app.load_tree.selection_set(row)

        with patch.object(app, "_invalidate_load_confirmation") as invalidate:
            app.set_selected_loads_active(True)

        invalidate.assert_not_called()
        self.assertEqual(tuple(app.load_tree.item(row, "values")), before)
        self.assertIn("уже соответствует", app.status.get())

    def test_load_activation_without_selection_warns_and_changes_nothing(self):
        app = self.app
        app.load_tree.selection_remove(*app.load_tree.selection())
        before = {
            row: tuple(app.load_tree.item(row, "values"))
            for row in app.load_tree.get_children()
        }

        with (
            patch("crane_plan.app.messagebox.showwarning") as warning,
            patch.object(app, "_invalidate_load_confirmation") as invalidate,
        ):
            app.set_selected_loads_active(True)

        warning.assert_called_once()
        invalidate.assert_not_called()
        self.assertEqual(
            {
                row: tuple(app.load_tree.item(row, "values"))
                for row in app.load_tree.get_children()
            },
            before,
        )


if __name__ == "__main__":
    unittest.main()
