from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import queue
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from crane_plan.app import CranePlanApp, _stage1_acknowledgement_input_error
from crane_plan.calculation_models import SearchProgress
from crane_plan.models import LogisticsZone, LogisticsZoneKind, Load, ProjectInput, SiteInput, WorkPoint
from crane_plan.pprk_models import PPRKReleaseConfig, ReleaseStatus
from crane_plan.recalculation import CalculationState
from crane_plan.stage1_workflow import Stage2Gate


def accepted_package_stub(variant_id, engineering_sha256="e" * 64, canonical="c" * 64):
    return SimpleNamespace(
        selected_id=variant_id,
        envelope={"engineering_input_sha256": engineering_sha256},
        canonical_sha256=canonical,
        sheet_manifest_sha256="s" * 64,
    )


class Var:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Widget:
    def __init__(self):
        self.options = {}

    def configure(self, **options):
        self.options.update(options)


class Text:
    def __init__(self):
        self.value = ""

    def delete(self, *_args):
        self.value = ""

    def insert(self, _where, value):
        self.value += str(value)


class InlineExecutor:
    def submit(self, function):
        future = Future()
        try:
            future.set_result(function())
        except Exception as exc:  # pragma: no cover - asserted through UI callback
            future.set_exception(exc)
        return future


class Coordinator:
    def __init__(self):
        self.invalidated = 0
        self.shutdown_calls = 0

    def invalidate(self):
        self.invalidated += 1

    def shutdown(self):
        self.shutdown_calls += 1


class BuildWidget:
    instances = []

    def __init__(self, master=None, *args, **options):
        self.master = master
        self.options = dict(options)
        self.children = []
        if isinstance(master, BuildWidget):
            master.children.append(self)
        type(self).instances.append(self)

    def pack(self, **_options):
        return None

    def grid(self, **_options):
        return None

    def bind(self, *_args, **_options):
        return None

    def configure(self, **options):
        self.options.update(options)

    def columnconfigure(self, *_args, **_options):
        return None

    def pack_propagate(self, *_args):
        return None

    def add_command(self, **_options):
        return None

    def winfo_children(self):
        return list(self.children)

    def destroy(self):
        return None


class BuildButton(BuildWidget):
    instances = []


def test_calculation_tab_builds_every_result_inside_scrollable_body():
    app = object.__new__(CranePlanApp)
    tab = object()
    body = BuildWidget()
    app.tabs = {"5. Расчёт": tab}
    app.standard_case_summary = "1800 кг"
    app.release_variant_var = Var("")
    requested = []
    app._scrollable_tab_body = lambda parent: requested.append(parent) or body

    widget_names = (
        "LabelFrame", "Label", "Button", "Radiobutton", "Entry", "Checkbutton",
        "Frame", "Progressbar", "Combobox",
    )
    patches = [patch(f"crane_plan.app.ttk.{name}", BuildWidget) for name in widget_names]
    patches.extend((
        patch("crane_plan.app.tk.StringVar", Var),
        patch("crane_plan.app.tk.BooleanVar", Var),
        patch("crane_plan.app.tk.Text", BuildWidget),
    ))
    for active_patch in patches:
        active_patch.start()
    try:
        app._build_calculation_tab()
    finally:
        for active_patch in reversed(patches):
            active_patch.stop()

    assert requested == [tab]
    assert app.stage1_cards_frame.master is body
    assert app.results.master is body


def test_ribbon_uses_half_height_without_losing_commands():
    app = object.__new__(CranePlanApp)
    BuildWidget.instances = []
    BuildButton.instances = []
    with (
        patch("crane_plan.app.tk.Frame", BuildWidget),
        patch("crane_plan.app.tk.Label", BuildWidget),
        patch("crane_plan.app.tk.Menubutton", BuildWidget),
        patch("crane_plan.app.tk.Menu", BuildWidget),
        patch("crane_plan.app.ttk.Button", BuildButton),
    ):
        app._build_title_and_ribbon()

    ribbons = [widget for widget in BuildWidget.instances if widget.options.get("height") == 46]
    assert len(ribbons) == 1
    button_labels = {str(widget.options.get("text")) for widget in BuildButton.instances}
    assert {
        "Открыть", "Загрузить план", "Загрузить разрез", "Стройгенплан", "Разрез", "Грузы",
        "Граница", "Здание", "Запретная зона", "Рассчитать", "Результаты",
        "Каталог кранов", "Нормативы", "Предпросмотр", "Сформировать ППРк",
    } <= button_labels


def project() -> ProjectInput:
    return ProjectInput(
        "", "", 2026, "", "", -3.0, 30.0,
        SiteInput(
            boundary=[(-20, -20), (40, -20), (40, 40), (-20, 40)],
            building=[(0, 0), (20, 0), (20, 15), (0, 15)],
            unloading_zone=[(-15, -5), (-10, -5), (-10, 0), (-15, 0)],
        ),
        [
            Load("A", 1000, 100, 1, 1, 1, active=True),
            Load("B", 2000, 100, 1, 1, 1, active=True),
        ],
        [WorkPoint(10, 7, 25, 0, "WP", critical_load_indices=[0, 1])],
    )


def app_shell() -> CranePlanApp:
    app = object.__new__(CranePlanApp)
    app._stage1_revision = 0
    app._stage1_cancel_event = None
    app._stage1_progress_checked = 0
    app._calculation_executor = InlineExecutor()
    app.after = lambda _delay, callback, *args: callback(*args)
    app.stage1_progress_var = Var("")
    app.stage1_progress_bar = Widget()
    app.stage1_cancel_button = Widget()
    app.stage1_calculate_button = Widget()
    app.calculation_state_var = Var("")
    app.status = Var("")
    app.results = Text()
    app._stage1_run = None
    app._stage1_project_dir = None
    app._stage1_poll_job = None
    app._stage1_results_owned = False
    app._stage1_restored_settings = None
    app.recalculation = Coordinator()
    return app


def test_stage1_status_variables_do_not_trigger_recalculation_traces():
    app = object.__new__(CranePlanApp)
    app.status = Var()
    app.release_variant_var = Var()
    app.report_selection_var = Var()
    app.report_path_var = Var()
    app.calculation_state_var = Var()
    app.release_status_var = Var()
    app.stage1_progress_var = Var()
    app.stage2_gate_var = Var()

    excluded = app._recalculation_excluded_variables()
    assert app.stage1_progress_var in excluded
    assert app.stage2_gate_var in excluded


def run_result(*, variants=(), summary=(), diagnostics=(), reason="", status="COMPLETE"):
    return SimpleNamespace(
        variants=tuple(variants), issue_summary=tuple(summary), diagnostics=tuple(diagnostics),
        issues=(), no_result_reason=reason, warning_codes={}, search=SimpleNamespace(status=SimpleNamespace(value=status)),
    )


def variant(identity="v1", cranes=1, score=0.25):
    placements = [SimpleNamespace(crane_id=f"CFG-{n+1}", model=f"Crane {n+1}") for n in range(cranes)]
    metrics = SimpleNamespace(
        total_score=score,
        weighted={"duration": 0.1, "cost_or_complexity": 0.08, "technical_route": 0.07},
        raw={"duration_days": 12.0},
        cost_note="Стоимость не рассчитана",
    )
    return SimpleNamespace(candidate_id=identity, candidate=SimpleNamespace(placements=placements), metrics=metrics, rank=1,
                           selection_explanation="Отличающийся вариант")


def test_explicit_calculate_uses_stage1_service_without_pprk_completeness_and_preserves_multiloads():
    app = app_shell()
    source = project()
    app._project = lambda **_kwargs: source
    app._stage1_catalog = lambda: "catalog"
    app._stage1_settings = lambda: "settings"
    rendered = []
    app._render_stage1_results = rendered.append
    seen = []

    def calculate(frozen, catalog, settings, **callbacks):
        seen.append((frozen, catalog, settings, callbacks))
        frozen.loads[0].name = "worker mutation"
        return run_result()

    with patch("crane_plan.app.run_stage1", side_effect=calculate):
        app._run_stage1_calculation()

    assert app.recalculation.invalidated == 1
    assert source.loads[0].name == "A"
    assert seen[0][0].work_points[0].assigned_load_indices() == (0, 1)
    assert rendered and app._stage1_run is rendered[0]


def test_worker_progress_is_marshaled_monotonically_and_cancel_sets_token():
    app = app_shell()
    app._stage1_revision = 3
    app._on_stage1_progress(3, SearchProgress("global", 10, 2, 1.0))
    app._on_stage1_progress(3, SearchProgress("global", 4, 1, 2.0))
    assert "10" in app.stage1_progress_var.get()
    assert app.stage1_progress_bar.options["value"] == 10

    app._stage1_cancel_event = threading.Event()
    app._cancel_stage1_calculation()
    assert app._stage1_cancel_event.is_set()
    assert "отмен" in app.stage1_progress_var.get().lower()


def test_worker_never_updates_tk_state_before_main_thread_poll():
    app = app_shell()
    app._calculation_executor = ThreadPoolExecutor(max_workers=1)
    app._project = lambda **_kwargs: project()
    app._stage1_catalog = lambda: "catalog"
    app._stage1_settings = lambda: "settings"
    callbacks = []
    app.after = lambda delay, callback, *args: callbacks.append((delay, callback, args))
    app._finish_stage1_calculation = lambda *_args: None
    worker_threads = []

    def calculate(_project, _catalog, _settings, **options):
        worker_threads.append(threading.get_ident())
        options["progress"](SearchProgress("worker-phase", 7, 1, 0.2))
        return run_result()

    try:
        with patch("crane_plan.app.run_stage1", side_effect=calculate):
            app._run_stage1_calculation()
            app._stage1_future.result(timeout=5)
        assert worker_threads == [worker_threads[0]]
        assert worker_threads[0] != threading.get_ident()
        assert "worker-phase" not in app.stage1_progress_var.get()
        _delay, callback, args = callbacks[0]
        callback(*args)
        assert "worker-phase" in app.stage1_progress_var.get()
    finally:
        app._calculation_executor.shutdown(wait=True, cancel_futures=True)


def test_late_result_from_previous_revision_is_ignored():
    app = app_shell()
    app._stage1_revision = 8
    old = run_result(variants=(variant(),))
    future = Future()
    future.set_result(old)
    rendered = []
    app._render_stage1_results = rendered.append
    app._finish_stage1_calculation(7, future)
    assert not rendered
    assert app._stage1_run is None


def test_stale_poll_does_not_consume_current_revision_events():
    app = app_shell()
    app._stage1_revision = 8
    current_events = queue.SimpleQueue()
    current_events.put(("progress", SearchProgress("current", 5, 1, 0.1)))
    app._stage1_event_queue = current_events
    app._poll_stage1_worker(7)
    kind, progress = current_events.get_nowait()
    assert kind == "progress"
    assert progress.phase == "current"


def test_result_cards_are_bounded_and_show_score_components_and_page_count():
    rows = CranePlanApp._stage1_result_cards(run_result(variants=tuple(variant(f"v{n}", 2 if n == 2 else 1, n / 10) for n in range(1, 6))))
    assert len(rows) == 3
    assert rows[1]["page_count"] == 3
    assert rows[0]["page_count"] == 2
    assert "duration" in rows[0]["score_components"]
    assert rows[0]["variant_id"] == "v1"


def test_variant_card_uses_explicit_select_and_build_pprk_label():
    app = app_shell()
    app.stage1_cards_frame = BuildWidget()
    app._refresh_stability_availability = lambda: None
    selected = []
    app._accept_stage1_variant = selected.append
    BuildButton.instances = []

    with (
        patch("crane_plan.app.ttk.LabelFrame", BuildWidget),
        patch("crane_plan.app.ttk.Label", BuildWidget),
        patch("crane_plan.app.ttk.Button", BuildButton),
    ):
        app._render_stage1_results(
            run_result(variants=(variant("first"), variant("second", cranes=2))),
        )

    choose_buttons = [
        widget for widget in BuildButton.instances
        if widget.options.get("text") == "Выбрать вариант и сформировать ППРк"
    ]
    assert len(choose_buttons) == 2
    choose_buttons[1].options["command"]()
    assert selected == ["second"]


def test_concise_dialog_is_at_most_five_lines_while_full_diagnostics_remain_in_panel():
    diagnostics = tuple(SimpleNamespace(code=f"E{n}", message=f"full reason {n}") for n in range(8))
    run = run_result(summary=tuple(f"summary {n}" for n in range(8)), diagnostics=diagnostics, reason="none")
    app = app_shell()
    app._render_stage1_results(run)
    title, message = CranePlanApp._stage1_problem_dialog(run)
    assert title
    assert len([line for line in message.splitlines() if line.strip().startswith("•")]) <= 5
    assert "full reason 7" not in app.results.value
    assert "full reason 7" in app._last_stage1_technical_details


def test_concise_dialog_translates_internal_diagnostics_and_completed_search_wording():
    diagnostics = (
        SimpleNamespace(
            code="SEARCH_REJECTED",
            message="Однокрановый технический поиск не дал допустимого варианта; выполняется поиск двух кранов.",
        ),
        SimpleNamespace(code="SEARCH_GEOMETRY", message="candidate[12] boundary mismatch"),
    )
    run = run_result(
        summary=tuple(f"{item.code} (1): {item.message}" for item in diagnostics),
        diagnostics=diagnostics,
        reason="Допустимые варианты не найдены после завершённой проверки.",
        status="NO_FEASIBLE",
    )

    _title, message = CranePlanApp._stage1_problem_dialog(run)

    assert "SEARCH_" not in message
    assert "candidate[" not in message
    assert "выполняется поиск двух кранов" not in message
    assert "проверк" in message.casefold() and "завершен" in message.casefold()


def test_stage2_gate_widget_is_visible_locked_then_unlocks_with_exact_reason():
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.PPRK
    app.stage2_gate_var = Var()
    app.stage2_preview_button = Widget()
    app.stage2_save_button = Widget()
    app._set_stage2_gate(Stage2Gate(False, "STALE", "Повторите расчёт"))
    assert "Устарело" in app.stage2_gate_var.get()
    assert app.stage2_preview_button.options["state"] == "disabled"
    assert app.workflow_stage is WorkflowStage.ARRANGEMENT
    app._set_stage2_gate(Stage2Gate(True, "CURRENT", "Доступен"))
    assert app.stage2_preview_button.options["state"] == "normal"
    assert app.stage2_save_button.options["state"] == "normal"
    assert app.workflow_stage is WorkflowStage.PPRK


def test_refresh_gate_passes_current_ui_project_so_engineering_edits_relock_but_author_edit_does_not():
    app = app_shell()
    app._stage1_run = SimpleNamespace(settings="settings", catalog_digest="digest", algorithm_version="algo")
    app._stage1_project_dir = Path("project")
    current = project()
    app._project = lambda **_kwargs: current
    app.stage2_gate_var = Var()
    app.stage2_preview_button = Widget()
    app.stage2_save_button = Widget()
    seen = []

    with patch("crane_plan.app.stage2_gate", side_effect=lambda *args: seen.append(args) or Stage2Gate(False, "STALE", "changed")):
        app._refresh_stage2_gate()
    assert seen[0][1] is current
    assert app.stage2_preview_button.options["state"] == "disabled"


def test_accept_uses_public_service_and_refreshes_gate(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = ""
    item = variant("selected")
    app._stage1_run = run_result(variants=(item,))
    app._stage1_run.warning_codes = {"selected": ()}
    app._stage1_run.catalog = SimpleNamespace()
    app._stage1_accept_paths = lambda _variant_id: (tmp_path / "report.pdf", tmp_path / "project")
    current = project()
    app._project = lambda **_kwargs: current
    app._stage1_settings = lambda: "current-settings"
    app._refresh_stage2_gate = lambda: setattr(app, "refreshed", True)
    app._render_stage1_results = lambda _run: None
    app._open_stage1_report = lambda _path: None
    app._show_tab = lambda _index: None
    app.save_and_report = lambda: None
    package = SimpleNamespace(
        canonical_sha256="a" * 64,
        envelope={"engineering_input_sha256": "e" * 64},
    )
    release_scenario = SimpleNamespace(
        name="accepted-scenario",
        to_dict=lambda: {"status": "FEASIBLE"},
    )
    release_verification = SimpleNamespace(
        status=SimpleNamespace(value="VERIFIED"),
        to_dict=lambda: {"status": "VERIFIED"},
    )
    accepted_zone = LogisticsZone(
        "ZONE-UNLOADING-1",
        LogisticsZoneKind.UNLOADING,
        [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)],
    )
    storage_zone = LogisticsZone(
        "ZONE-STORAGE-1",
        LogisticsZoneKind.STORAGE,
        [(3.0, 3.0), (4.0, 3.0), (4.0, 4.0)],
    )

    def accept_and_promote(*_args, **kwargs):
        accepted_project = kwargs["current_project"]
        accepted_project.site.logistics_zones = [accepted_zone, storage_zone]
        accepted_project.site.unloading_zone = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]
        accepted_project.site.storage_zones = [[(3.0, 3.0), (4.0, 3.0), (4.0, 4.0)]]
        return package

    with (
        patch("crane_plan.app.accept_stage1_variant", side_effect=accept_and_promote) as accept,
        patch(
            "crane_plan.app.accepted_stage1_release_inputs",
            return_value=(release_scenario, release_verification),
        ),
    ):
        app._accept_stage1_variant("selected")
    assert accept.call_args.args[:2] == (app._stage1_run, "selected")
    assert accept.call_args.kwargs["current_project"] is current
    assert accept.call_args.kwargs["current_settings"] == "current-settings"
    assert app.refreshed
    assert app.workflow_stage is WorkflowStage.PPRK
    assert app.accepted_stage1_sha256 == "e" * 64
    assert app.scenarios == [release_scenario]
    assert app.scenario_verifications == [release_verification]
    assert app.selected_release_index == 0
    assert app._current_project_folder == tmp_path / "project"
    assert app.logistics_zones == [accepted_zone, storage_zone]
    assert app.unloading_points == current.site.unloading_zone
    assert app.storage_zones == current.site.storage_zones


def test_stage1_accept_paths_use_opened_project_folder(tmp_path):
    app = app_shell()
    opened = tmp_path / "opened-project"
    app._current_project_folder = opened
    app.project_root = tmp_path / "default-project-root"
    app._stage1_run = SimpleNamespace(current_project=project())

    report, folder = app._stage1_accept_paths("selected-variant-123456")

    assert folder == opened
    assert report == opened / "reports" / "Расчётные_листы_selected-var.pdf"


def test_accepted_variant_is_persisted_with_selected_scenario(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    project_dir = tmp_path / "opened-project"
    app._current_project_folder = project_dir
    app.project_root = tmp_path / "default-project-root"
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = ""
    item = variant("selected")
    app._stage1_run = run_result(variants=(item,))
    app._stage1_run.current_project = project()
    app._stage1_run.warning_codes = {"selected": ()}
    app._stage1_run.catalog = SimpleNamespace()
    app._stage1_settings = lambda: "current-settings"
    app._refresh_stage2_gate = lambda: None
    app._show_tab = lambda _index: None
    app.save_and_report = lambda: None
    source = project()

    def current_project(**_kwargs):
        restored = deepcopy(source)
        restored.workflow_stage = app.workflow_stage
        restored.accepted_stage1_sha256 = app.accepted_stage1_sha256
        return restored

    app._project = current_project
    package = SimpleNamespace(envelope={"engineering_input_sha256": "e" * 64})
    release_scenario = SimpleNamespace(to_dict=lambda: {"status": "FEASIBLE"})
    release_verification = SimpleNamespace(to_dict=lambda: {"status": "VERIFIED"})

    def accept_with_staging(*_args, **kwargs):
        kwargs["stage_project"](project_dir, package)
        return package

    with (
        patch("crane_plan.app.accept_stage1_variant", side_effect=accept_with_staging),
        patch(
            "crane_plan.app.accepted_stage1_release_inputs",
            return_value=(release_scenario, release_verification),
        ),
    ):
        app._accept_stage1_variant("selected")

    payload = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))
    assert payload["workflow_stage"] == WorkflowStage.PPRK.value
    assert payload["accepted_stage1_sha256"] == "e" * 64
    assert payload["scenarios"] == [{"status": "FEASIBLE"}]
    assert payload["scenario_verifications"] == [{"status": "VERIFIED"}]
    assert payload["selected_scenario_index"] == 0


def test_selecting_second_card_accepts_only_second_variant_and_builds_release(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = ""
    source = project()
    source.name = "Объект из карточки"
    source.author = "Автор из карточки"
    source.organization = "Организация из карточки"
    source.project_code = "ШИФР-1"
    source.city = "Москва"
    source.year = 2026
    source.pprk_release = PPRKReleaseConfig(status=ReleaseStatus.REVIEW)
    first, second = variant("first"), variant("second", cranes=2)
    app._stage1_run = run_result(variants=(first, second))
    app._stage1_run.current_project = source
    app._stage1_run.warning_codes = {"first": (), "second": ()}
    app._stage1_run.catalog = SimpleNamespace()
    app._current_project_folder = tmp_path
    app._project = lambda **_kwargs: source
    app._stage1_settings = lambda: "settings"
    app.release_vars = {}
    app._editor_config = lambda: source.pprk_release
    order = []
    app._load_release_config = lambda config: (
        order.append("prefill"), setattr(app, "loaded_release", config)
    )[-1]
    app._persist_accepted_stage1_project = lambda _folder, **_kwargs: order.append("persist")
    app._refresh_stage2_gate = lambda: order.append("gate")
    app._show_tab = lambda index: order.append(f"tab:{index}")
    app.save_and_report = lambda: order.append("publish")
    package = SimpleNamespace(envelope={"engineering_input_sha256": "2" * 64})
    scenario = SimpleNamespace(to_dict=lambda: {"variant": "second"})
    verification = SimpleNamespace(to_dict=lambda: {"variant": "second"})

    def accept(*args, **kwargs):
        order.append(f"accept:{args[1]}")
        kwargs["stage_project"](tmp_path, package)
        return package

    with (
        patch("crane_plan.app.accept_stage1_variant", side_effect=accept),
        patch(
            "crane_plan.app.accepted_stage1_release_inputs",
            return_value=(scenario, verification),
        ),
    ):
        app._accept_stage1_variant("second")

    assert order == ["accept:second", "persist", "prefill", "gate", "tab:5", "publish"]
    assert app.scenarios == [scenario]
    assert app.accepted_stage1_sha256 == "2" * 64
    assert app.loaded_release.title == "Объект из карточки"
    assert app.loaded_release.lifting_equipment_type == "Crane 1, Crane 2"
    assert app.loaded_release.status is ReleaseStatus.PRELIMINARY


def test_cancelled_warning_acknowledgement_does_not_persist_or_publish(tmp_path):
    app = app_shell()
    selected = variant("selected")
    app._stage1_run = run_result(variants=(selected,))
    app._stage1_run.current_project = project()
    app._stage1_run.warning_codes = {"selected": ("WARN",)}
    app._current_project_folder = tmp_path
    events = []
    app._request_stage1_warning_acknowledgement = lambda *_args: None
    app._persist_accepted_stage1_project = lambda _folder: events.append("persist")
    app.save_and_report = lambda: events.append("publish")

    with patch("crane_plan.app.accept_stage1_variant") as accept:
        app._accept_stage1_variant("selected")

    accept.assert_not_called()
    assert events == []
    assert not (tmp_path / "project.json").exists()


def test_publish_failure_keeps_accepted_project_recoverable(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = ""
    selected = variant("selected")
    app._stage1_run = run_result(variants=(selected,))
    app._stage1_run.current_project = project()
    app._stage1_run.warning_codes = {"selected": ()}
    app._current_project_folder = tmp_path
    app._stage1_settings = lambda: "settings"
    source = project()

    def current_project(**_kwargs):
        restored = deepcopy(source)
        restored.workflow_stage = app.workflow_stage
        restored.accepted_stage1_sha256 = app.accepted_stage1_sha256
        return restored

    app._project = current_project
    app._refresh_stage2_gate = lambda: None
    app._show_tab = lambda _index: None
    app.save_and_report = lambda: (_ for _ in ()).throw(OSError("PDF failed"))
    scenario = SimpleNamespace(to_dict=lambda: {"variant": "selected"})
    verification = SimpleNamespace(to_dict=lambda: {"variant": "selected"})

    try:
        package = SimpleNamespace(envelope={"engineering_input_sha256": "e" * 64})

        def accept_with_staging(*_args, **kwargs):
            kwargs["stage_project"](tmp_path, package)
            return package

        with (
            patch(
                "crane_plan.app.accept_stage1_variant",
                side_effect=accept_with_staging,
            ),
            patch(
                "crane_plan.app.accepted_stage1_release_inputs",
                return_value=(scenario, verification),
            ),
        ):
            app._accept_stage1_variant("selected")
    except OSError as exc:
        assert str(exc) == "PDF failed"
    else:  # pragma: no cover - the test deliberately injects the failure
        raise AssertionError("Ошибка формирования PDF не была воспроизведена")

    payload = json.loads((tmp_path / "project.json").read_text(encoding="utf-8"))
    assert payload["workflow_stage"] == WorkflowStage.PPRK.value
    assert payload["accepted_stage1_sha256"] == "e" * 64
    assert payload["selected_scenario_index"] == 0


def test_project_persistence_failure_does_not_update_gui_or_publish(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.tk = object()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = "old-hash"
    app._accepted_stage1_variant_id = "old-variant"
    old_scenario = object()
    app.scenarios = [old_scenario]
    selected = variant("selected")
    app._stage1_run = run_result(variants=(selected,))
    app._stage1_run.current_project = project()
    app._stage1_run.warning_codes = {"selected": ()}
    app._current_project_folder = tmp_path
    app._stage1_settings = lambda: "settings"
    app._project = lambda **_kwargs: project()
    published = []
    app.save_and_report = lambda: published.append(True)
    app._persist_accepted_stage1_project = (
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("project locked"))
    )
    package = SimpleNamespace(envelope={"engineering_input_sha256": "n" * 64})
    scenario = SimpleNamespace(to_dict=lambda: {"variant": "selected"})
    verification = SimpleNamespace(to_dict=lambda: {"variant": "selected"})

    def accept_with_staging(*_args, **kwargs):
        kwargs["stage_project"](tmp_path, package)
        return package

    with (
        patch("crane_plan.app.accept_stage1_variant", side_effect=accept_with_staging),
        patch(
            "crane_plan.app.accepted_stage1_release_inputs",
            return_value=(scenario, verification),
        ),
        patch("crane_plan.app.messagebox.showerror") as error,
    ):
        app._accept_stage1_variant("selected")

    error.assert_called_once()
    assert app.workflow_stage is WorkflowStage.ARRANGEMENT
    assert app.accepted_stage1_sha256 == "old-hash"
    assert app._accepted_stage1_variant_id == "old-variant"
    assert app.scenarios == [old_scenario]
    assert published == []


def test_reaccepting_another_card_replaces_only_explicit_selection(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.accepted_stage1_sha256 = ""
    first, second = variant("first"), variant("second")
    app._stage1_run = run_result(variants=(first, second))
    app._stage1_run.current_project = project()
    app._stage1_run.warning_codes = {"first": (), "second": ()}
    app._current_project_folder = tmp_path
    app._stage1_settings = lambda: "settings"
    base = project()

    def current_project(**_kwargs):
        restored = deepcopy(base)
        restored.workflow_stage = app.workflow_stage
        restored.accepted_stage1_sha256 = app.accepted_stage1_sha256
        return restored

    app._project = current_project
    app._refresh_stage2_gate = lambda: None
    app._show_tab = lambda _index: None
    app.save_and_report = lambda: None

    def package(_run, variant_id, *_args, **kwargs):
        result = SimpleNamespace(
            envelope={"engineering_input_sha256": variant_id[0] * 64},
        )
        kwargs["stage_project"](tmp_path, result)
        return result

    def release_inputs(_run, variant_id):
        return (
            SimpleNamespace(to_dict=lambda: {"variant": variant_id}),
            SimpleNamespace(to_dict=lambda: {"variant": variant_id}),
        )

    with (
        patch("crane_plan.app.accept_stage1_variant", side_effect=package),
        patch("crane_plan.app.accepted_stage1_release_inputs", side_effect=release_inputs),
    ):
        app._accept_stage1_variant("first")
        app._accept_stage1_variant("second")

    payload = json.loads((tmp_path / "project.json").read_text(encoding="utf-8"))
    assert payload["scenarios"] == [{"variant": "second"}]
    assert payload["scenario_verifications"] == [{"variant": "second"}]
    assert payload["accepted_stage1_sha256"] == "s" * 64
    assert app._accepted_stage1_variant_id == "second"


def test_accept_without_explicit_variant_does_not_start_or_queue_acceptance():
    app = app_shell()
    app._stage1_run = None
    app._stage1_future = None
    app._pending_stage1_accept = False
    started = []
    app._run_stage1_calculation = lambda: started.append(True) or True

    with patch("crane_plan.app.messagebox.showwarning") as warning:
        app._accept_selected_stage1_variant()

    assert started == []
    assert not app._pending_stage1_accept
    warning.assert_called_once()


def test_legacy_current_state_is_not_presented_as_completed_stage1_calculation():
    app = app_shell()
    app._stage1_run = None

    app._show_calculation_state(CalculationState.CURRENT)

    assert "предварительная" in app.calculation_state_var.get().lower()
    assert "этапа 1 не выполнен" in app.calculation_state_var.get().lower()


def test_finished_stage1_run_never_resumes_pending_acceptance_on_idle():
    app = app_shell()
    calculated = run_result(variants=(variant("selected"),))
    app._pending_stage1_accept = True
    app._render_stage1_results = lambda _run: None
    app._refresh_stage1_variant_choices = lambda _run: None
    app._refresh_stage2_gate = lambda: None
    app.stage1_calculate_button = Widget()
    app.stage1_cancel_button = Widget()
    app.stage1_progress_var = Var()
    app.calculation_state_var = Var()
    app.after_idle = lambda callback: setattr(app, "idle_callback", callback)
    app._accept_selected_stage1_variant = lambda: setattr(app, "accept_resumed", True)
    future = SimpleNamespace(result=lambda: calculated)

    app._finish_stage1_calculation(app._stage1_revision, future)

    assert not app._pending_stage1_accept
    assert "accept_resumed" not in app.__dict__
    assert "idle_callback" not in app.__dict__


def test_variant_selector_has_no_implicit_first_choice():
    app = app_shell()
    app.release_variant_var = Var("old")
    app.release_variant_combo = Widget()
    calculated = run_result(variants=(variant("first"), variant("second")))
    app._stage1_run = calculated

    app._refresh_stage1_variant_choices(calculated)

    assert app.release_variant_var.get() == ""
    assert app._selected_stage1_variant_id() is None


def test_finished_stage1_status_never_exposes_internal_search_codes():
    expected = {
        "COMPLETE": "Расчёт выполнен",
        "NO_FEASIBLE": "Допустимые варианты не найдены",
        "TIME_LIMITED": "Достигнут лимит времени",
        "CANCELLED": "Расчёт отменён",
    }
    for internal, russian in expected.items():
        app = app_shell()
        app._render_stage1_results = lambda _run: None
        app._refresh_stage1_variant_choices = lambda _run: None
        app._refresh_stage2_gate = lambda: None
        app._refresh_stability_availability = lambda: None
        future = SimpleNamespace(result=lambda value=internal: run_result(status=value))

        app._finish_stage1_calculation(app._stage1_revision, future)

        assert russian in app.stage1_progress_var.get()
        assert internal not in app.stage1_progress_var.get()


def test_warning_acceptance_records_user_comment_and_exact_codes(tmp_path):
    from crane_plan.stage1_workflow import WarningAcknowledgement

    app = app_shell()
    item = variant("selected")
    app._stage1_run = run_result(variants=(item,))
    app._stage1_run.warning_codes = {"selected": ("WARN-A", "WARN-B")}
    app._stage1_run.catalog = SimpleNamespace()
    app._stage1_accept_paths = lambda _variant_id: (tmp_path / "report.pdf", tmp_path / "project")
    app._project = lambda **_kwargs: project()
    app._stage1_settings = lambda: "current-settings"
    app._refresh_stage2_gate = lambda: None
    app._show_tab = lambda _index: None
    app.save_and_report = lambda: None
    with (
        patch.object(
            app,
            "_request_stage1_warning_acknowledgement",
            return_value=WarningAcknowledgement(
                "Инженер", "Проверено", ("WARN-A", "WARN-B"),
            ),
        ),
        patch(
            "crane_plan.app.accept_stage1_variant",
            return_value=SimpleNamespace(envelope={"engineering_input_sha256": "e" * 64}),
        ) as accept,
        patch(
            "crane_plan.app.accepted_stage1_release_inputs",
            return_value=(
                SimpleNamespace(to_dict=lambda: {"status": "FEASIBLE"}),
                SimpleNamespace(to_dict=lambda: {"status": "VERIFIED"}),
            ),
        ),
    ):
        app._accept_stage1_variant("selected")
    acknowledgement = accept.call_args.kwargs["warning_ack"]
    assert acknowledgement.user_name == "Инженер"
    assert acknowledgement.comment == "Проверено"
    assert acknowledgement.warning_codes == ("WARN-A", "WARN-B")


def test_stage1_warning_descriptions_replace_hashes_and_validation_codes_with_engineering_text():
    candidate_warning = (
        "Стрела 55 м проверена по консервативной грузовой характеристике "
        "паспортной стрелы 60 м."
    )
    item = variant("selected")
    item.candidate.warnings = [candidate_warning]
    run = run_result(variants=(item,))
    run.issues = (
        SimpleNamespace(
            code="SECTION_REFERENCE_CONTOUR_MISMATCH",
            message="Высота контура 30,57 м отличается от опорной высоты 30,00 м.",
        ),
    )
    run.warning_codes = {
        "selected": (
            "CANDIDATE_WARNING_8F79B0FC44888A14",
            "SECTION_REFERENCE_CONTOUR_MISMATCH",
            "UNKNOWN_REVIEW_CONDITION",
        ),
    }

    assert CranePlanApp._stage1_warning_descriptions(run, "selected") == (
        candidate_warning,
        "Высота контура 30,57 м отличается от опорной высоты 30,00 м.",
        "Дополнительное условие требует экспертной проверки.",
    )


def test_warning_acknowledgement_request_uses_readable_conditions_and_project_author():
    from crane_plan.stage1_workflow import WarningAcknowledgement

    app = app_shell()
    app.author = Var("Мигин В. И.")
    app.checked_by = Var("")
    app._stage1_run = run_result()
    app._stage1_run.warning_codes = {"selected": ("WARN-A",)}
    app._stage1_warning_descriptions = lambda _run, _variant_id: ("Понятное условие",)
    result = SimpleNamespace(result=("Мигин В. И.", "Условие проверено"))

    with patch("crane_plan.app._Stage1WarningDialog", return_value=result) as dialog:
        acknowledgement = app._request_stage1_warning_acknowledgement("selected", ("WARN-A",))

    assert isinstance(acknowledgement, WarningAcknowledgement)
    assert acknowledgement.user_name == "Мигин В. И."
    assert acknowledgement.comment == "Условие проверено"
    assert acknowledgement.warning_codes == ("WARN-A",)
    assert dialog.call_args.args[1:] == (("Понятное условие",), "Мигин В. И.")


def test_warning_acknowledgement_fields_require_responsible_person_and_comment():
    assert _stage1_acknowledgement_input_error("", "Проверено") == (
        "Укажите ФИО или должность ответственного специалиста."
    )
    assert _stage1_acknowledgement_input_error("Инженер", "  ") == (
        "Добавьте комментарий к принятому инженерному решению."
    )
    assert _stage1_acknowledgement_input_error("Инженер", "Проверено") == ""


def test_warning_acknowledgement_dialog_cancellation_does_not_accept_conditions():
    app = app_shell()
    app.author = Var("")
    app.checked_by = Var("")
    app._stage1_run = run_result()
    app._stage1_warning_descriptions = lambda _run, _variant_id: ("Понятное условие",)

    with patch(
        "crane_plan.app._Stage1WarningDialog",
        return_value=SimpleNamespace(result=None),
    ):
        assert app._request_stage1_warning_acknowledgement("selected", ("WARN-A",)) is None


def test_preview_uses_public_service_without_accepting_or_unlocking(tmp_path):
    app = app_shell()
    app._stage1_run = run_result(variants=(variant("selected"),))
    current = project()
    app._project = lambda **_kwargs: current
    app._stage1_settings = lambda: "current-settings"
    app._stage1_preview_path = lambda _variant_id: tmp_path / "reports" / "preview.pdf"
    app._open_stage1_report = lambda path: setattr(app, "opened", path)

    with patch("crane_plan.app.preview_stage1_variant", return_value=tmp_path / "reports" / "preview.pdf") as preview:
        app._preview_stage1_variant("selected")

    assert preview.call_args.kwargs["current_project"] is current
    assert preview.call_args.kwargs["current_settings"] == "current-settings"
    assert preview.call_args.kwargs["project_dir"] == tmp_path
    assert app._stage1_project_dir is None
    assert app.opened == tmp_path / "reports" / "preview.pdf"


def test_finished_stage1_run_replaces_stale_legacy_release_choices():
    app = app_shell()
    app.release_variant_var = Var("Вариант 3 — REJECTED")
    app.release_variant_combo = Widget()
    calculated = run_result(variants=(variant("best"), variant("alternative", cranes=2)))
    app._stage1_run = calculated

    app._refresh_stage1_variant_choices(calculated)

    assert app.release_variant_combo.options["values"] == (
        "Вариант 1 — рассчитан (1 кран)",
        "Вариант 2 — рассчитан (2 крана)",
    )
    assert app.release_variant_var.get() == ""
    assert app._selected_stage1_variant_id() is None


def test_global_preview_dispatches_to_selected_stage1_variant_before_acceptance():
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.workflow_stage = WorkflowStage.ARRANGEMENT
    app.release_variant_var = Var("Вариант 2 — рассчитан (2 крана)")
    app._stage1_choice_variant_ids = {
        "Вариант 1 — рассчитан (1 кран)": "best",
        "Вариант 2 — рассчитан (2 крана)": "two-crane",
    }
    app._stage1_run = run_result(variants=(variant("best"), variant("two-crane", cranes=2)))
    selected = []
    app._preview_stage1_variant = selected.append
    app._current_release_inputs = lambda: (_ for _ in ()).throw(AssertionError("full PPRk path used"))

    app.preview_report_pages()

    assert selected == ["two-crane"]


def test_visible_accept_selected_handler_uses_stage1_selector():
    app = app_shell()
    app.release_variant_var = Var("Вариант 2 — рассчитан (2 крана)")
    app._stage1_choice_variant_ids = {
        "Вариант 1 — рассчитан (1 кран)": "best",
        "Вариант 2 — рассчитан (2 крана)": "two-crane",
    }
    app._stage1_run = run_result(variants=(variant("best"), variant("two-crane", cranes=2)))
    accepted = []
    app._accept_stage1_variant = accepted.append

    app._accept_selected_stage1_variant()

    assert accepted == ["two-crane"]


def test_top_menu_sections_are_real_commands_not_decorative_labels():
    app = app_shell()

    sections = app._top_menu_spec()

    assert tuple(label for label, _items in sections) == (
        "Файл", "Проект", "Разметка", "Краны",
        "Расчёт", "Документация", "Вид", "Управление",
    )
    assert all(items for _label, items in sections)
    assert all(callable(command) for _label, items in sections for _text, command in items)
    file_commands = {text for text, _command in sections[0][1]}
    assert {"Открыть проект", "Сохранить черновик проекта"} <= file_commands


def test_draft_project_can_be_saved_before_calculation_or_pprk_identity(tmp_path):
    app = app_shell()
    app.project_root = tmp_path
    app._current_project_folder = None
    app.scenarios = []
    app.scenario_verifications = []
    app.selected_release_index = None
    app._project = lambda **_kwargs: project()

    with patch("crane_plan.app.messagebox.showinfo"):
        target = app.save_project_draft()

    assert target.name == "project.json"
    assert target.is_file()
    assert target.parent.name.startswith("Черновик 2026-")
    assert "сохранён" in app.status.get().lower()


def test_accepted_package_is_recovered_from_sibling_project_folder(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.project_root = tmp_path
    accepted_folder = tmp_path / "accepted"
    package_path = accepted_folder / "calculation" / "accepted-package.json"
    package_path.parent.mkdir(parents=True)
    package_path.write_text("{}", encoding="utf-8")
    source = project()
    source.workflow_stage = WorkflowStage.PPRK
    source.accepted_stage1_sha256 = "e" * 64
    package = SimpleNamespace(envelope={"engineering_input_sha256": "e" * 64})

    with patch("crane_plan.app.load_project_calculation_package", return_value=package):
        resolved = app._resolve_stage1_project_dir(tmp_path / "draft", source)

    assert resolved == accepted_folder


def test_saving_accepted_draft_copies_protected_calculation_package(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.project_root = tmp_path
    app._current_project_folder = tmp_path / "draft"
    app._stage1_project_dir = tmp_path / "accepted"
    package = app._stage1_project_dir / "calculation" / "accepted-package.json"
    package.parent.mkdir(parents=True)
    package.write_text("protected package", encoding="utf-8")
    app.scenarios = []
    app.scenario_verifications = []
    app.selected_release_index = None
    source = project()
    source.workflow_stage = WorkflowStage.PPRK
    source.accepted_stage1_sha256 = "e" * 64
    app._project = lambda **_kwargs: source

    with (
        patch("crane_plan.app.messagebox.showinfo"),
        patch(
            "crane_plan.app.load_project_calculation_package",
            return_value=accepted_package_stub(
                app.__dict__.get("_accepted_stage1_variant_id", ""),
            ),
        ),
    ):
        app.save_project_draft()

    copied = app._current_project_folder / "calculation" / "accepted-package.json"
    assert copied.read_text(encoding="utf-8") == "protected package"


def test_saving_draft_updates_release_provenance_baseline(tmp_path):
    from crane_plan.pprk_models import PPRKReleaseConfig

    app = app_shell()
    app.project_root = tmp_path
    app._current_project_folder = tmp_path / "draft"
    app.release_config = PPRKReleaseConfig(
        lifting_equipment_type="Generated A",
        auto_lifting_equipment_type="Generated A",
    )
    app.release_vars = {}
    edited = PPRKReleaseConfig(
        lifting_equipment_type="Manual B",
        auto_lifting_equipment_type="",
    )
    app._editor_config = lambda: edited
    app._project = lambda **_kwargs: project()

    with patch("crane_plan.app.messagebox.showinfo"):
        app.save_project_draft()

    assert app.release_config == edited


def test_stale_window_cannot_save_draft_over_other_variant(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.project_root = tmp_path
    app._current_project_folder = tmp_path / "project"
    app._stage1_project_dir = app._current_project_folder
    app._accepted_stage1_variant_id = "variant-a"
    package_path = app._stage1_project_dir / "calculation" / "accepted-package.json"
    package_path.parent.mkdir(parents=True)
    package_path.write_text("protected", encoding="utf-8")
    source = project()
    source.workflow_stage = WorkflowStage.PPRK
    source.accepted_stage1_sha256 = "e" * 64
    app._project = lambda **_kwargs: source
    package = accepted_package_stub("variant-b")

    with patch("crane_plan.app.load_project_calculation_package", return_value=package):
        with pytest.raises(ValueError, match="другом окне"):
            app.save_project_draft()


def test_legacy_split_draft_rejects_same_variant_id_with_newer_engineering_hash(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    app.project_root = tmp_path
    app._current_project_folder = tmp_path / "opened"
    app._stage1_project_dir = tmp_path / "legacy-accepted"
    app._accepted_stage1_variant_id = "variant-a"
    for folder, content in (
        (app._stage1_project_dir, "legacy-a"),
        (app._current_project_folder, "newer-b"),
    ):
        package_path = folder / "calculation" / "accepted-package.json"
        package_path.parent.mkdir(parents=True)
        package_path.write_text(content, encoding="utf-8")
    source = project()
    source.workflow_stage = WorkflowStage.PPRK
    source.accepted_stage1_sha256 = "e" * 64
    app._project = lambda **_kwargs: source

    def package_for(folder):
        engineering = "e" * 64 if Path(folder) == app._stage1_project_dir else "f" * 64
        return accepted_package_stub("variant-a", engineering_sha256=engineering)

    with patch("crane_plan.app.load_project_calculation_package", side_effect=package_for):
        with pytest.raises(ValueError, match="другой вариант"):
            app.save_project_draft()

    assert (
        app._current_project_folder / "calculation" / "accepted-package.json"
    ).read_text(encoding="utf-8") == "newer-b"


def test_release_rejects_variant_replaced_by_another_window(tmp_path):
    from crane_plan.models import WorkflowStage

    app = app_shell()
    current = project()
    app.workflow_stage = WorkflowStage.PPRK
    app.accepted_stage1_sha256 = "e" * 64
    app._stage1_project_dir = tmp_path
    app._accepted_stage1_variant_id = "variant-a"
    app._project = lambda **_kwargs: current
    app._stage1_catalog = lambda: SimpleNamespace()
    resolved = SimpleNamespace(variant_id="variant-b")

    with patch("crane_plan.app.resolve_accepted_release_inputs", return_value=resolved):
        with pytest.raises(ValueError, match="другом окне"):
            app._current_release_inputs()


def test_restore_populates_visible_and_hidden_nondefault_settings(tmp_path):
    from crane_plan.calculation_models import CalculationSettings

    app = app_shell()
    app.priority = Var("balanced")
    app.stage1_time_limit = Var("120")
    restored = CalculationSettings(
        grid_step_m=0.75,
        local_step_m=0.1,
        jib_step_m=2.5,
        time_limit_s=60.0,
        seed=42,
        priority="speed",
        fixed_assignments=((0, 0, 1),),
    )

    with patch("crane_plan.app.load_accepted_stage1_settings", return_value=restored):
        app._restore_stage1_settings(tmp_path)

    assert app.priority.get() == "speed"
    assert app.stage1_time_limit.get() == "60"
    assert app._stage1_settings() == restored
    app._stage1_project_dir = tmp_path
    app._project = lambda **_kwargs: project()
    app._stage1_catalog = lambda: SimpleNamespace(digest="catalog-digest")
    app.stage2_gate_var = Var()
    app.stage2_preview_button = Widget()
    app.stage2_save_button = Widget()

    def gate_for_settings(_directory, _project, settings, *_args):
        status = "CURRENT" if settings == restored else "STALE"
        return Stage2Gate(status == "CURRENT", status, status.lower())

    with patch("crane_plan.app.stage2_gate", side_effect=gate_for_settings):
        app._refresh_stage2_gate()
        assert app.stage2_preview_button.options["state"] == "normal"
        app.stage1_time_limit.set("120")
        app._refresh_stage2_gate()
        assert app.stage2_preview_button.options["state"] == "disabled"

    app.stage1_time_limit.set("120")
    assert app._stage1_settings() == replace(restored, time_limit_s=120.0)


def test_refresh_gate_can_restore_saved_package_without_live_run(tmp_path):
    app = app_shell()
    app._stage1_run = None
    app._stage1_project_dir = tmp_path
    current = project()
    app._project = lambda **_kwargs: current
    app._stage1_settings = lambda: "current-settings"
    app._stage1_catalog = lambda: SimpleNamespace(digest="catalog-digest")
    app.stage2_gate_var = Var()
    app.stage2_preview_button = Widget()
    app.stage2_save_button = Widget()

    with patch("crane_plan.app.stage2_gate", return_value=Stage2Gate(True, "CURRENT", "restored")) as gate:
        app._refresh_stage2_gate()

    assert gate.call_args.args[0] == tmp_path
    assert gate.call_args.args[1] is current
    assert app.stage2_preview_button.options["state"] == "normal"


def test_late_legacy_result_does_not_replace_stage1_cards():
    app = app_shell()
    app._stage1_results_owned = True
    app.results.value = "STAGE1-CARDS"
    app._apply_automatic_calculation(SimpleNamespace(project=project()))
    assert app.results.value == "STAGE1-CARDS"


def test_destroy_cancels_active_stage1_and_invalidates_late_callbacks():
    app = app_shell()
    app._stage1_revision = 4
    app._stage1_cancel_event = threading.Event()
    app._stage1_event_queue = queue.SimpleQueue()
    app._stage1_poll_job = "poll-token"
    cancelled = []
    app.after_cancel = cancelled.append
    app._calculation_executor = SimpleNamespace(
        shutdown=lambda **kwargs: setattr(app, "executor_shutdown", kwargs),
    )

    with patch("tkinter.Tk.destroy") as tk_destroy:
        app.destroy()

    assert app._stage1_cancel_event.is_set()
    assert app._stage1_revision == 5
    assert app._stage1_event_queue is None
    assert cancelled == ["poll-token"]
    assert app.executor_shutdown == {"wait": False, "cancel_futures": True}
    tk_destroy.assert_called_once_with()


def test_stage1_public_handlers_exist():
    for name in (
        "_run_stage1_calculation", "_cancel_stage1_calculation", "_render_stage1_results",
        "_accept_stage1_variant", "_preview_stage1_variant", "_refresh_stage2_gate",
    ):
        assert callable(getattr(CranePlanApp, name))


def test_new_project_opens_minimal_arrangement_stage():
    from crane_plan.models import CalculationInputMode, WorkflowStage

    app = object.__new__(CranePlanApp)
    app._initialize_workflow_state()

    assert app.workflow_stage is WorkflowStage.ARRANGEMENT
    assert app.pprk_stage_locked
    assert not app.project_identity_required_for_calculation
    assert app.standard_case_summary == "1600 + 200 = 1800 кг; высота +6,8 м"
    assert app.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    assert app.standard_area_case.total_kg == 1800.0


def test_loaded_project_restores_engineering_mode_and_standard_case():
    from crane_plan.models import CalculationInputMode, StandardAreaLoadCase

    app = object.__new__(CranePlanApp)
    app._initialize_workflow_state()
    source = project()
    source.calculation_input_mode = CalculationInputMode.EXPLICIT_OPERATIONS
    source.standard_area_case = StandardAreaLoadCase(
        enabled=False, load_kg=1700, rigging_kg=250,
        clearance_m=1.5, element_height_m=4.0, rigging_height_m=2.0,
        version="CUSTOM",
    )

    app._restore_workflow_project_state(source)

    assert app.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
    assert app.standard_area_case == source.standard_area_case


def test_stage2_release_uses_engineering_hash_so_documentary_edit_stays_current():
    from crane_plan.models import WorkflowStage
    from crane_plan.recalculation import engineering_input_sha256

    app = app_shell()
    current = project()
    current.author = "Другой автор"
    app.workflow_stage = WorkflowStage.PPRK
    app.accepted_stage1_sha256 = engineering_input_sha256(current)
    app.scenarios = [SimpleNamespace(name="accepted")]
    app.scenario_verifications = [SimpleNamespace(name="protocol")]
    app.selected_release_index = 0
    app.release_variant_var = Var("")
    app._project = lambda **_kwargs: current
    app._calculation_is_current = lambda _project: False

    with patch("crane_plan.app.require_selected_protocol"):
        released = app._current_release_inputs()

    assert released[:3] == (current, app.scenarios[0], app.scenario_verifications[0])


def test_reopen_restores_accepted_scenario_for_stage2(tmp_path):
    app = app_shell()
    app._stage1_project_dir = tmp_path
    app._stage1_catalog = lambda: SimpleNamespace()
    accepted = SimpleNamespace(name="accepted")
    protocol = SimpleNamespace(name="protocol")

    with patch(
        "crane_plan.app.resolve_accepted_release_inputs",
        return_value=SimpleNamespace(
            scenario=accepted,
            verification=protocol,
            variant_id="accepted-variant",
        ),
    ):
        app._restore_accepted_release_inputs(project())

    assert app.scenarios == [accepted]
    assert app.scenario_verifications == [protocol]
    assert app.selected_release_index == 0


def test_special_load_editor_is_opt_in():
    app = object.__new__(CranePlanApp)
    app._initialize_workflow_state()
    app._show_tab = lambda index: setattr(app, "shown_tab", index)

    app._enable_special_loads()

    assert app.special_loads_enabled
    assert app.shown_tab == 3
