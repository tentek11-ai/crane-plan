from __future__ import annotations

from unittest.mock import patch

import pytest

from crane_plan.app import (
    CranePlanApp,
    _StabilitySettingsDialog,
    _stability_settings_from_rows,
)
from crane_plan.stability.domain import StabilityParameter, StabilitySourceKind
from crane_plan.stability.presentation import (
    stability_source_from_label,
    stability_source_label,
)


SOURCE_LABELS = {
    StabilitySourceKind.PROJECT_DOCUMENT: "Проектная документация",
    StabilitySourceKind.MEASUREMENT: "Измерение",
    StabilitySourceKind.CALIBRATION: "Калибровка",
    StabilitySourceKind.EXPERT_JUDGMENT: "Экспертная оценка",
    StabilitySourceKind.OTHER: "Другой источник",
}


@pytest.mark.parametrize(("kind", "label"), tuple(SOURCE_LABELS.items()))
def test_russian_stability_source_labels_round_trip_without_changing_saved_enum(
    kind, label,
):
    assert stability_source_label(kind) == label
    assert stability_source_from_label(label) is kind

    settings = _stability_settings_from_rows([{
        "parameter": StabilityParameter.AXIS_POSITION,
        "enabled": True,
        "value": "0,25",
        "unit": "м",
        "source_kind": label,
        "source_note": "Источник проверен",
    }])

    assert settings.to_dict()["tolerances"][0]["source_kind"] == kind.value


class FakeVar:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeWidget:
    instances = []

    def __init__(self, master=None, *args, **options):
        self.master = master
        self.options = dict(options)
        self.pages = []
        self.visible = False
        type(self).instances.append(self)

    def pack(self, **_options):
        self.visible = True

    def pack_forget(self):
        self.visible = False

    def grid(self, **_options):
        self.visible = True

    def columnconfigure(self, *_args, **_options):
        return None

    def add(self, child, **options):
        self.pages.append((child, options))

    def configure(self, **options):
        self.options.update(options)


class FakeLabel(FakeWidget):
    instances = []


class FakeEntry(FakeWidget):
    instances = []


class FakeButton(FakeWidget):
    instances = []


class FakeNotebook(FakeWidget):
    instances = []


def test_stability_dialog_is_task_oriented_and_keeps_units_read_only():
    for widget_type in (FakeWidget, FakeLabel, FakeEntry, FakeButton, FakeNotebook):
        widget_type.instances = []
    dialog = object.__new__(_StabilitySettingsDialog)
    dialog.rows = []
    dialog.result = None
    dialog._window_title = ""
    dialog.title = lambda value: setattr(dialog, "_window_title", value)
    dialog.bound_keys = []
    dialog.bind = lambda key, command: dialog.bound_keys.append((key, command))

    with (
        patch("crane_plan.app.ttk.Label", FakeLabel),
        patch("crane_plan.app.ttk.Frame", FakeWidget),
        patch("crane_plan.app.ttk.LabelFrame", FakeWidget),
        patch("crane_plan.app.ttk.Notebook", FakeNotebook),
        patch("crane_plan.app.ttk.Checkbutton", FakeWidget),
        patch("crane_plan.app.ttk.Entry", FakeEntry),
        patch("crane_plan.app.ttk.Combobox", FakeWidget),
        patch("crane_plan.app.ttk.Button", FakeButton),
        patch("crane_plan.app.tk.BooleanVar", FakeVar),
        patch("crane_plan.app.tk.StringVar", FakeVar),
    ):
        dialog.body(FakeWidget())
        dialog.buttonbox()

    assert dialog._window_title == "Параметры оценки запаса устойчивости"
    assert {key for key, _command in dialog.bound_keys} == {"<Return>", "<Escape>"}
    assert [page[1]["text"] for page in FakeNotebook.instances[0].pages] == [
        "Исходные данные",
        "Геометрия и ограничения",
    ]
    assert {item.options.get("text") for item in FakeButton.instances} >= {
        "Запустить оценку",
        "Отмена",
        "Дополнительные настройки",
    }
    assert dialog.advanced_frame.visible is False
    unit_variables = {row[3] for row in dialog.rows}
    assert not any(item.options.get("textvariable") in unit_variables for item in FakeEntry.instances)
    assert {
        item.options.get("text") for item in FakeLabel.instances
    } >= {"м", "кг", "%"}


def test_cancelled_stability_dialog_keeps_accepted_stage1_and_release_state():
    app = object.__new__(CranePlanApp)
    stage1_run = object()
    app._stage1_run = stage1_run
    app._accepted_stage1_variant_id = "VAR-1"
    app._stage2_access_granted = True
    app._stability_available = lambda: True

    def unexpected_start(_settings):
        app._stage1_run = None
        app._accepted_stage1_variant_id = ""
        app._stage2_access_granted = False

    app._run_stability_analysis = unexpected_start

    class CancelledDialog:
        def __init__(self, _parent):
            self.result = None

    with patch("crane_plan.app._StabilitySettingsDialog", CancelledDialog):
        app._configure_stability_analysis()

    assert app._stage1_run is stage1_run
    assert app._accepted_stage1_variant_id == "VAR-1"
    assert app._stage2_access_granted is True
