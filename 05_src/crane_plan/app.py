"""Русский настольный интерфейс первой версии Crane Plan."""

from __future__ import annotations

import json
import hashlib
import math
import queue
import shutil
import threading
import tkinter as tk
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import filedialog, messagebox, simpledialog, ttk
from uuid import uuid4

from PIL import ImageTk

from .catalog import load_catalog
from .accepted_release import AcceptedReleaseInputs, resolve_accepted_release_inputs
from .geometry import (
    distance,
    distance_point_to_segment,
    point_in_polygon,
    polygon_inside_polygon,
    section_contour_height,
    segments_intersect,
    validate_polygon,
)
from .engine import (
    IntegrationStatus,
    ScenarioVerificationV21,
    default_release_index,
    load_catalog_v3,
    save_protocol_atomic,
    verify_scenarios_v21,
)
from .engine.domain import SourceKind, SourceLocator
from .library import load_library, open_local_path, resolve_local_file
from .models import (
    CalculationInputMode,
    CraneConfiguration,
    Load,
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    ScenarioResult,
    SiteInput,
    StandardAreaLoadCase,
    UnloadingMode,
    UnloadingZoneSelection,
    WorkflowStage,
    WorkPoint,
)
from .optimizer import optimize
from .pdf_workspace import calibration_m_per_pixel, crop_pixel_box, display_size, inspect_pdf, normalize_crop_box, pixel_to_world, render_page, suggest_vector_bounds
from .project_io import (
    copy_source_pdf,
    create_project_folder,
    load_project,
    load_project_calculation_package,
    load_project_stability_protocol,
    save_project,
)
from .logistics_zones import canonicalize_legacy_logistics
from .recalculation import (
    CalculationState,
    RecalculationCoordinator,
    accept_warning,
    current_warning_acceptances,
    engineering_input_sha256,
)
from .pprk_models import ApprovalSlot, ExternalDocument, PPRKReleaseConfig, ReleaseStatus, TemplateOverride
from .pprk_merge import verify_external_revision
from .pprk_templates import load_template_catalog
from .pprk_release_workflow import (
    RELEASE_FIELDS, approval_rows, bind_approved_revision, edit_release_fields, issue_action,
    prefill_preliminary_release,
    prepare_accepted_release, prepare_publishable_release, prepare_release, publish_release,
    release_fingerprint, release_revision_fingerprint, require_selected_protocol, source_digest,
)
from .release_identity import APP_VERSION, RELEASE_ID
from .release_requisites import (
    find_incomplete_release_requisites,
    format_preliminary_release_prompt,
)
from .report import generate_report
from .release_presentation import (
    external_status_from_label,
    external_status_label,
    gate_status_label,
    issue_presentation,
    release_status_from_label,
    release_status_label,
    search_status_label,
    verification_status_label,
)
from .diagnostic_presentation import (
    mode_label,
    public_diagnostic,
    public_exception_message,
    technical_exception_details,
)
from .restricted_zones import validate_zone
from .runtime_paths import writable_temp_root
from .sozr_canvas import (
    build_logistics_zone_canvas_primitives,
    build_sozr_canvas_primitives,
    draw_logistics_zone_canvas,
    draw_sozr_canvas,
)
from .user_cranes import add_user_crane, build_user_crane_payload, delete_user_crane, load_user_cranes
from .zone_editor import ZONE_KIND_LABELS, edit_restricted_zone
from .calculation_models import CatalogBundle, CalculationSettings, SearchProgress
from .calculation_package import ranked_variant_fingerprint, stage1_engineering_sha256
from .stage1_workflow import (
    ALGORITHM_VERSION as STAGE1_ALGORITHM_VERSION,
    WarningAcknowledgement,
    accepted_stage1_release_inputs,
    load_accepted_stage1_release_inputs,
    accept_stage1_variant,
    load_accepted_stage1_settings,
    preview_stage1_variant,
    run_stage1,
    stage1_project_guard,
    stage1_project_guards,
    stage2_gate,
)
from .stage2_logistics import build_stage2_logistics_confirmation, stage2_routes_required
from .unloading_zones import adjust_proposal, generate_unloading_proposals, snap_entrance_to_boundary
from .unloading_zone_presentation import (
    UnloadingZoneChoice,
    build_unloading_zone_choices,
)
from .zone_editing import editing_frame, resize_zone_from_corner, translate_polygon, validate_zone_edit
from .stability.domain import (
    AnalysisStatus,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
)
from .stability.presentation import (
    stability_guarantee_label,
    stability_source_from_label,
    stability_source_label,
)
from .stability.serialization import (
    StabilityProtocolMetadata,
    read_stability_protocol,
    write_stability_protocol,
)
from .stability.service import analyse_variants_stability


APP_TITLE = f"КранПлан {APP_VERSION} — BIM-среда предварительной расстановки башенных кранов"


def _load_editor_values(load):
    return (load.name, load.load_kg, load.rigging_kg, load.length_m, load.width_m,
            load.height_m, load.lifts, "да" if load.active else "нет", load.rigging_type,
            "" if load.rigging_branch_count is None else load.rigging_branch_count,
            load.sling_identification, "" if load.rigging_capacity_kg is None else load.rigging_capacity_kg,
            load.rigging_evidence, "да" if load.rigging_verified else "нет")


@dataclass
class _CalculationBundle:
    project: ProjectInput
    reminders: list[str]
    scenarios: list
    verifications: list

    @property
    def status(self) -> str:
        if not self.scenarios or self.scenarios[0].status == "BLOCKED":
            return "NO_SOLUTION"
        if any(item.status is IntegrationStatus.EXPERT_REVIEW_REQUIRED for item in self.verifications):
            return "EXPERT_REVIEW"
        return "CURRENT"


def _sector_text(start, end):
    if start is None or end is None:
        return ""
    if end-start >= 359.999:
        return "0°…360°"
    raw_end=end; start=start%360; finish=end%360
    if start<=finish and raw_end<=360:
        return f"{start:.1f}°…{finish:.1f}°"
    return f"{start:.1f}°…360°; 0°…{finish:.1f}°"


def _accepted_package_identity(package):
    return (
        package.selected_id,
        package.envelope.get("engineering_input_sha256", ""),
        package.canonical_sha256,
        package.sheet_manifest_sha256,
    )


def _stage1_acknowledgement_input_error(user: str, comment: str) -> str:
    if not user.strip():
        return "Укажите ФИО или должность ответственного специалиста."
    if not comment.strip():
        return "Добавьте комментарий к принятому инженерному решению."
    return ""


class _Stage1WarningDialog(simpledialog.Dialog):
    """Collect an auditable acknowledgement without exposing internal codes."""

    def __init__(self, parent, conditions: tuple[str, ...], default_user: str):
        self.conditions = conditions
        self.default_user = default_user
        self.result: tuple[str, str] | None = None
        super().__init__(parent, title="Принятие варианта с условиями")

    def body(self, master):
        ttk.Label(
            master,
            text=("Расчётный вариант допустим, но требует подтверждения специалиста. "
                  "Проверьте принятые условия:"),
            wraplength=650,
            justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 5))

        conditions = tk.Text(master, width=88, height=min(9, max(4, len(self.conditions) * 2)), wrap="word")
        conditions.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=8, pady=4)
        for number, condition in enumerate(self.conditions, 1):
            conditions.insert("end", f"{number}. {condition}\n")
        conditions.configure(state="disabled")

        ttk.Label(master, text="Ответственный специалист:").grid(
            row=2, column=0, sticky="w", padx=8, pady=(8, 3),
        )
        self.user_entry = ttk.Entry(master, width=66)
        self.user_entry.grid(row=2, column=1, sticky="ew", padx=8, pady=(8, 3))
        self.user_entry.insert(0, self.default_user)

        ttk.Label(master, text="Комментарий к принятому решению:").grid(
            row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 3),
        )
        self.comment_text = tk.Text(master, width=88, height=5, wrap="word")
        self.comment_text.grid(row=4, column=0, columnspan=2, sticky="nsew", padx=8, pady=(0, 8))
        self.comment_text.insert(
            "1.0",
            "Проверено и принято для предварительной расстановки: "
            + "; ".join(self.conditions),
        )
        master.columnconfigure(1, weight=1)
        master.rowconfigure(1, weight=1)
        return self.user_entry

    def buttonbox(self):
        box = ttk.Frame(self)
        ttk.Button(box, text="Принять условия", width=22, command=self.ok).pack(side="left", padx=5, pady=8)
        ttk.Button(box, text="Отмена", width=14, command=self.cancel).pack(side="left", padx=5, pady=8)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()

    def validate(self):
        user = self.user_entry.get().strip()
        comment = self.comment_text.get("1.0", "end").strip()
        error = _stage1_acknowledgement_input_error(user, comment)
        if error:
            messagebox.showwarning(
                "Нужно подтверждение",
                error,
                parent=self,
            )
            return False
        return True

    def apply(self):
        self.result = (
            self.user_entry.get().strip(),
            self.comment_text.get("1.0", "end").strip(),
        )


_STABILITY_PARAMETER_LABELS = {
    StabilityParameter.AXIS_POSITION: "Смещение оси крана",
    StabilityParameter.LOAD_MASS: "Увеличение массы груза",
    StabilityParameter.RIGGING_MASS: "Увеличение массы оснастки",
    StabilityParameter.PLAN_SCALE: "Погрешность масштаба плана",
    StabilityParameter.VERTICAL_INPUTS: "Изменение высотных данных",
    StabilityParameter.SITE_BOUNDARY: "Уточнение границы площадки",
    StabilityParameter.BUILDING_CONTOUR: "Уточнение контура здания",
    StabilityParameter.RESTRICTED_ZONES: "Расширение запретных зон",
    StabilityParameter.PAIR_RELATIVE_POSITION: "Взаимное положение двух кранов",
    StabilityParameter.PAIR_VERTICAL_SEPARATION: "Высотное разделение двух кранов",
}


def _stability_settings_from_rows(rows, *, alpha_max=2.0, alpha_tolerance=0.01, max_iterations=24):
    tolerances = []
    for row in rows:
        if not row.get("enabled", False):
            continue
        try:
            value = float(str(row.get("value", "")).replace(",", "."))
        except ValueError as exc:
            raise ValueError(f"{_STABILITY_PARAMETER_LABELS[StabilityParameter(row['parameter'])]}: укажите величину") from exc
        tolerances.append(StabilityTolerance(
            StabilityParameter(row["parameter"]), value, str(row.get("unit", "")),
            stability_source_from_label(row.get("source_kind", "")),
            str(row.get("source_note", "")),
        ))
    if not tolerances:
        raise ValueError("Включите хотя бы один параметр оценки устойчивости")
    return StabilitySettings(
        tuple(tolerances), alpha_max=float(alpha_max),
        alpha_tolerance=float(alpha_tolerance), max_iterations=int(max_iterations),
    )


class _StabilitySettingsDialog(simpledialog.Dialog):
    def __init__(self, parent):
        self.rows = []
        self.result = None
        self._advanced_visible = False
        super().__init__(parent, "Параметры оценки запаса устойчивости")

    def body(self, master):
        self.title("Параметры оценки запаса устойчивости")
        ttk.Label(
            master,
            text=("Значения не являются нормативными. Для каждого включённого "
                  "параметра укажите величину, источник и пояснение."),
            wraplength=980,
        ).pack(anchor="w", padx=6, pady=6)
        notebook = ttk.Notebook(master)
        notebook.pack(fill="both", expand=True, padx=4)
        pages = (
            ("Исходные данные", (
                StabilityParameter.LOAD_MASS,
                StabilityParameter.RIGGING_MASS,
                StabilityParameter.PLAN_SCALE,
                StabilityParameter.VERTICAL_INPUTS,
            )),
            ("Геометрия и ограничения", (
                StabilityParameter.AXIS_POSITION,
                StabilityParameter.SITE_BOUNDARY,
                StabilityParameter.BUILDING_CONTOUR,
                StabilityParameter.RESTRICTED_ZONES,
                StabilityParameter.PAIR_RELATIVE_POSITION,
                StabilityParameter.PAIR_VERTICAL_SEPARATION,
            )),
        )
        for page_title, subset in pages:
            page = ttk.Frame(notebook)
            notebook.add(page, text=page_title)
            for column, label in enumerate(("Вкл.", "Параметр", "Величина", "Ед.", "Источник", "Пояснение / ссылка")):
                ttk.Label(page, text=label).grid(row=0, column=column, padx=3, pady=3, sticky="w")
            page.columnconfigure(5, weight=1)
            for row_number, parameter in enumerate(subset, 1):
                enabled = tk.BooleanVar(value=False)
                value = tk.StringVar()
                unit = tk.StringVar(value="%" if parameter is StabilityParameter.PLAN_SCALE else "м")
                if parameter in {StabilityParameter.LOAD_MASS, StabilityParameter.RIGGING_MASS}:
                    unit.set("кг")
                source = tk.StringVar()
                note = tk.StringVar()
                ttk.Checkbutton(page, variable=enabled).grid(row=row_number, column=0)
                ttk.Label(page, text=_STABILITY_PARAMETER_LABELS[parameter]).grid(row=row_number, column=1, sticky="w")
                ttk.Entry(page, textvariable=value, width=9).grid(row=row_number, column=2, padx=2)
                ttk.Label(page, text=unit.get(), width=7).grid(row=row_number, column=3, padx=2)
                ttk.Combobox(
                    page, textvariable=source, state="readonly", width=18,
                    values=tuple(stability_source_label(item) for item in StabilitySourceKind),
                ).grid(row=row_number, column=4, padx=2)
                ttk.Entry(page, textvariable=note, width=36).grid(row=row_number, column=5, padx=2, sticky="ew")
                self.rows.append((parameter, enabled, value, unit, source, note))
        self.advanced_toggle = ttk.Button(
            master,
            text="Дополнительные настройки",
            command=self._toggle_advanced,
        )
        self.advanced_toggle.pack(anchor="w", padx=6, pady=(6, 2))
        self.advanced_frame = ttk.LabelFrame(master, text="Дополнительные настройки")
        self.alpha_max = tk.StringVar(value="2.0")
        self.alpha_tolerance = tk.StringVar(value="0.01")
        self.max_iterations = tk.StringVar(value="24")
        for label, variable in (
            ("Максимум α", self.alpha_max),
            ("Точность α", self.alpha_tolerance),
            ("Максимум итераций", self.max_iterations),
        ):
            ttk.Label(self.advanced_frame, text=label).pack(side="left", padx=(4, 2))
            ttk.Entry(self.advanced_frame, textvariable=variable, width=8).pack(side="left")
        return None

    def _toggle_advanced(self):
        self._advanced_visible = not self._advanced_visible
        if self._advanced_visible:
            self.advanced_frame.pack(fill="x", padx=6, pady=(0, 6))
            self.advanced_toggle.configure(text="Скрыть дополнительные настройки")
        else:
            self.advanced_frame.pack_forget()
            self.advanced_toggle.configure(text="Дополнительные настройки")

    def buttonbox(self):
        box = ttk.Frame(self)
        ttk.Button(box, text="Запустить оценку", command=self.ok).pack(
            side="left", padx=5, pady=5,
        )
        ttk.Button(box, text="Отмена", command=self.cancel).pack(
            side="left", padx=5, pady=5,
        )
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()

    def validate(self):
        rows = [dict(
            parameter=parameter, enabled=enabled.get(), value=value.get(),
            unit=unit.get(), source_kind=source.get(), source_note=note.get(),
        ) for parameter, enabled, value, unit, source, note in self.rows]
        try:
            self.result = _stability_settings_from_rows(
                rows, alpha_max=self.alpha_max.get(),
                alpha_tolerance=self.alpha_tolerance.get(),
                max_iterations=self.max_iterations.get(),
            )
        except (ValueError, TypeError) as exc:
            messagebox.showwarning("Недостаточно данных", _public_error(self, exc, "принять параметры оценки"), parent=self)
            return False
        return True

UI = {
    "window": "#20252b",
    "chrome": "#252b31",
    "ribbon": "#3a4148",
    "panel": "#2d333a",
    "panel_alt": "#343b43",
    "workspace": "#1e242a",
    "field": "#242a30",
    "border": "#505861",
    "text": "#eef2f5",
    "muted": "#aeb7c0",
    "accent": "#2f80c9",
    "accent_hover": "#4595dc",
    "selection": "#28659a",
    "cyan": "#4fc3f7",
}


def _public_error(owner, exc: Exception, action: str) -> str:
    details = technical_exception_details(exc)
    try:
        owner._last_technical_exception_details = details
        master = owner.__dict__.get("master")
        if master is not None:
            master._last_technical_exception_details = details
    except (AttributeError, TypeError):
        pass
    return public_exception_message(exc, action)

DRAW_COLORS = {
    "site": "#263238",
    "building": "#008dd2",
    "restricted": "#e53945",
    "unloading": "#f59e0b",
    "storage": "#8b5cf6",
    "workpoint": "#00a878",
    "entrance": "#00d4ff",
    "unloading_proposal": "#ffb020",
    "section": "#8b5cf6",
}


APPROVAL_FIELDS = dict(zip(ApprovalSlot.__dataclass_fields__, ("Организация", "Должность", "ФИО", "Подпись", "Дата", "Роль (Проверил / Утвердил)")))
EXTERNAL_FIELDS = {"document_id": "ID", "title": "Название", "required": "Обязателен", "present": "В наличии",
                   "number": "Номер", "date": "Дата", "organization": "Организация", "verification_status": "Проверка",
                   "attachment_path": "Локальный PDF", "appendix_order": "Порядок"}
OVERRIDE_FIELDS = {"paragraph_id": "ID абзаца", "base_version": "Версия шаблона", "replacement_text": "Текст замены"}


class CranePlanApp(tk.Tk):
    def __init__(self, resource_root: Path | None = None):
        super().__init__()
        self.title(APP_TITLE)
        screen_w=max(960,self.winfo_screenwidth()-40); screen_h=max(600,self.winfo_screenheight()-90)
        self.geometry(f"{min(1480,screen_w)}x{min(900,screen_h)}")
        self.minsize(960, 600)
        self.configure(bg=UI["window"])
        self.resource_root = resource_root or Path(__file__).parents[2]
        self.catalog_path = self.resource_root / "02_processed_data/cranes/crane_configurations.json"
        self.catalog_v3_path = self.resource_root / "02_processed_data/cranes/crane_configurations_v3.json"
        self.catalog_research_v3_path = self.resource_root / "02_processed_data/cranes/crane_configurations_research_v3.json"
        self.loads_path = self.resource_root / "02_processed_data/loads/standard_monolithic_loads.json"
        self.project_root = Path.home() / "Documents" / "КранПлан проекты"
        self.user_crane_root = self.project_root / "Библиотека пользователя" / "краны"
        self.user_catalog_path = self.user_crane_root / "user_cranes.json"
        self.plan_pdf = ""
        self.section_pdf = ""
        self.plan_crop_box = (0.0, 0.0, 1.0, 1.0)
        self.section_crop_box = (0.0, 0.0, 1.0, 1.0)
        self.plan_background_intensity = tk.StringVar(value="35")
        self.section_background_intensity = tk.StringVar(value="35")
        self.plan_crop_active = False
        self.section_crop_active = False
        self.crop_drag_start = None
        self.crop_rect_id = None
        self.plan_image = None
        self.plan_photo = None
        self.section_image = None
        self.section_photo = None
        self.section_image_scale = 1.0
        self.section_calibration_points: list[tuple[float, float]] = []
        self.section_m_per_pixel: float | None = None
        self.section_origin_px: tuple[float, float] | None = None
        self.section_axis: tuple[float, float] = (0.0, -1.0)
        self.section_mode = "calibration"
        self.section_building_points: list[tuple[float,float]] = []
        self.section_contour_pixels: list[tuple[float,float]] = []
        self.section_contour_closed = False
        self.image_scale = 1.0
        self.plan_zoom = 1.0
        self.section_zoom = 1.0
        self.plan_fit_scale = 1.0
        self.section_fit_scale = 1.0
        self.calibration_points: list[tuple[float, float]] = []
        self.m_per_pixel: float | None = None
        self.origin_px: tuple[float, float] | None = None
        self.mode = "calibration"
        self.site_points: list[tuple[float, float]] = []
        self.building_points: list[tuple[float, float]] = []
        self.current_zone_points: list[tuple[float, float]] = []
        self.restricted_zones: list[RestrictedZone] = []
        self.selected_restricted_zone_id: str | None = None
        self.unloading_points: list[tuple[float, float]] = []
        self._manual_unloading_snapshot = None
        self._manual_unloading_draft_points: list[tuple[float, float]] = []
        self.current_storage_points: list[tuple[float, float]] = []
        self.storage_zones: list[list[tuple[float, float]]] = []
        self.logistics_zones = []
        self.selected_logistics_zone_id: str | None = None
        self._zone_drag_handle: str | int | None = None
        self._zone_drag_start_world = None
        self._zone_drag_original = None
        self._zone_drag_preview = None
        self._zone_drag_validation = None
        self.contour_pixels: dict[str, list[tuple[float, float]]] = {"site": [], "building": [], "restricted": [], "unloading": [], "storage": []}
        self.closed_contours: set[str] = set()
        self.work_points: list[WorkPoint] = []
        self._initialize_workflow_state()
        self.scenarios = []
        self.scenario_verifications = []
        self.selected_release_index: int | None = None
        self.calculation_input_snapshot: str | None = None
        self._stage1_run = None
        self._stage1_revision = 0
        self._stage1_cancel_event = None
        self._stage1_event_queue = None
        self._stage1_future = None
        self._pending_stage1_accept = False
        self._stage1_progress_checked = 0
        self._stage1_project_dir: Path | None = None
        self._current_project_folder: Path | None = None
        self._stage1_poll_job = None
        self._stage1_results_owned = False
        self._stage1_restored_settings: CalculationSettings | None = None
        self._stability_revision = 0
        self._stability_cancel_event = None
        self._stability_event_queue = None
        self._stability_future = None
        self._stability_poll_job = None
        self._stability_results = ()
        self._stability_protocol = None
        self._stability_input_stale = True
        self._accepted_stage1_variant_id = ""
        self.loads_verified = tk.BooleanVar(value=False)
        self.warning_acceptances = []
        self.release_variant_var = tk.StringVar(value="")
        self.report_page_order: list[int] | None = None
        self.report_excluded_pages: set[int] = set()
        self.loads = self._default_loads()
        self._configure_revit_theme()
        self._build_ui()
        self._configure_text_editing()
        self._configure_recalculation()
        self._refresh_stage2_gate()

    def _initialize_workflow_state(self) -> None:
        self.workflow_stage = WorkflowStage.ARRANGEMENT
        self.accepted_stage1_sha256 = ""
        self.pprk_stage_locked = True
        self.project_identity_required_for_calculation = False
        self.standard_case_summary = "1600 + 200 = 1800 кг; высота +6,8 м"
        self.special_loads_enabled = False
        self.calculation_input_mode = CalculationInputMode.STANDARD_AREA
        self.standard_area_case = StandardAreaLoadCase()
        self.site_entrances = []
        self.unloading_proposals = []
        self.selected_unloading_proposal_id = None
        self.unloading_selection_accepted = False
        self.unloading_mode = UnloadingMode.AUTOMATIC

    def _restore_workflow_project_state(self, project: ProjectInput) -> None:
        self.workflow_stage = project.workflow_stage
        self.accepted_stage1_sha256 = project.accepted_stage1_sha256
        self.calculation_input_mode = project.calculation_input_mode
        self.standard_area_case = deepcopy(project.standard_area_case)
        self.special_loads_enabled = (
            project.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS
            or bool(project.loads) or bool(project.work_points)
        )
        self.unloading_selection_accepted = project.site.unloading_selection.accepted

    def _restore_accepted_release_inputs(self, project: ProjectInput) -> None:
        if self._stage1_project_dir is None:
            raise ValueError("Папка принятого расчёта не задана")
        inputs = resolve_accepted_release_inputs(
            self._stage1_project_dir, project, self._stage1_catalog(),
        )
        self.scenarios = [inputs.scenario]
        self.scenario_verifications = [inputs.verification]
        self.selected_release_index = 0
        self._accepted_stage1_variant_id = inputs.variant_id
        try:
            self._stability_protocol = load_project_stability_protocol(self._stage1_project_dir)
        except (OSError, ValueError):
            self._stability_protocol = None
        if "release_variant_combo" in self.__dict__:
            self._refresh_release_variant_choices()

    def _enable_special_loads(self) -> None:
        self.special_loads_enabled = True
        self._show_tab(3)

    def _create_entrance_at(self, world: tuple[float, float]) -> None:
        if len(self.site_points) < 3:
            raise ValueError("Сначала замкните границу строительной площадки")
        entrance_id = f"ENT-{len(self.site_entrances) + 1}"
        entrance = snap_entrance_to_boundary(world, self.site_points, entrance_id)
        site = SiteInput(
            boundary=list(self.site_points),
            building=list(self.building_points),
            restricted_zones=list(self.restricted_zones),
            unloading_mode=UnloadingMode.AUTOMATIC,
        )
        generated = generate_unloading_proposals(site, entrance)
        if not generated.proposals:
            raise ValueError("У этого въезда не помещается стандартная зона разгрузки")
        snapshot = (
            list(self.site_entrances), list(self.unloading_proposals),
            self.selected_unloading_proposal_id,
            self.__dict__.get("unloading_selection_accepted", False),
            self.__dict__.get("unloading_mode", UnloadingMode.AUTOMATIC),
            list(self.unloading_points),
            deepcopy(self.__dict__.get("logistics_zones", ())),
        )
        try:
            self.site_entrances.append(entrance)
            self.unloading_proposals.extend(generated.proposals)
            first = generated.proposals[0]
            self._set_canonical_unloading_zone(
                first.working_polygon,
                origin=LogisticsZoneOrigin.GENERATED,
                proposal=first,
            )
            self.selected_unloading_proposal_id = first.id
            self.unloading_selection_accepted = False
            self.unloading_mode = UnloadingMode.AUTOMATIC
        except Exception:
            (
                self.site_entrances, self.unloading_proposals,
                self.selected_unloading_proposal_id,
                self.unloading_selection_accepted, self.unloading_mode,
                self.unloading_points, self.logistics_zones,
            ) = snapshot
            raise
        if "status" in self.__dict__:
            self.status.set(
                f"Въезд {len(self.site_entrances)} добавлен; предложено зон разгрузки: {len(generated.proposals)}."
            )

    def _adjust_selected_unloading(
        self,
        center: tuple[float, float],
        length_m: float,
        width_m: float,
        orientation_deg: float,
        proposal_id: str | None = None,
    ):
        proposal = next(
            (
                item for item in self.unloading_proposals
                if item.id == (proposal_id or self.selected_unloading_proposal_id)
            ),
            None,
        )
        if proposal is None:
            raise ValueError("Сначала выберите автоматически предложенную зону разгрузки")
        if length_m <= 0 or width_m <= 0:
            raise ValueError("Длина и ширина зоны должны быть положительными")
        angle = math.radians(orientation_deg)
        long_axis = (math.cos(angle), math.sin(angle))
        short_axis = (-math.sin(angle), math.cos(angle))
        working = [
            (
                center[0] + sx * long_axis[0] * length_m / 2 + sy * short_axis[0] * width_m / 2,
                center[1] + sx * long_axis[1] * length_m / 2 + sy * short_axis[1] * width_m / 2,
            )
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        site = SiteInput(
            boundary=list(self.site_points),
            building=list(self.building_points),
            restricted_zones=list(self.restricted_zones),
            unloading_mode=UnloadingMode.AUTOMATIC,
        )
        entrance = next(
            (item for item in self.site_entrances if item.id == proposal.entrance_id),
            None,
        )
        adjusted = adjust_proposal(
            proposal, working, orientation_deg, site=site, entrance=entrance,
        )
        self._set_canonical_unloading_zone(
            adjusted.working_polygon,
            origin=LogisticsZoneOrigin.USER_ADJUSTED,
            proposal=adjusted,
        )
        self.unloading_proposals = [
            adjusted if item.id == adjusted.id else item
            for item in self.unloading_proposals
        ]
        self.selected_unloading_proposal_id = adjusted.id
        self.unloading_selection_accepted = True
        self.unloading_mode = UnloadingMode.AUTOMATIC
        return adjusted

    @staticmethod
    def _polygons_overlap(first, second) -> bool:
        if len(first) < 3 or len(second) < 3:
            return False
        if any(
            segments_intersect(
                first[index], first[(index + 1) % len(first)],
                second[other], second[(other + 1) % len(second)],
            )
            for index in range(len(first))
            for other in range(len(second))
        ):
            return True
        return point_in_polygon(first[0], second) or point_in_polygon(second[0], first)

    def _set_canonical_unloading_zone(
        self,
        polygon,
        *,
        origin: LogisticsZoneOrigin,
        proposal=None,
    ) -> LogisticsZone:
        """Validate and atomically update canonical and legacy unloading geometry."""

        self._ensure_canonical_logistics_state()
        points = [tuple(point) for point in polygon]
        errors = validate_polygon(points, "Зона разгрузки")
        if errors:
            raise ValueError(errors[0])
        if self.site_points and not polygon_inside_polygon(points, self.site_points):
            raise ValueError("Зона разгрузки должна находиться внутри строительной площадки")
        if self.building_points and self._polygons_overlap(points, self.building_points):
            raise ValueError("Зона разгрузки не должна пересекать контур здания")
        if any(self._polygons_overlap(points, zone.polygon) for zone in self.restricted_zones):
            raise ValueError("Зона разгрузки не должна пересекать опасную зону")

        existing = next(
            (
                zone for zone in self.__dict__.get("logistics_zones", ())
                if zone.kind is LogisticsZoneKind.UNLOADING
            ),
            None,
        )
        if existing is None:
            existing = LogisticsZone(
                f"LOG-UNLOADING-{uuid4().hex[:16].upper()}",
                LogisticsZoneKind.UNLOADING,
                points,
            )
        proposal_origin = getattr(proposal, "origin", None)
        canonical_origin = origin
        if proposal_origin is not None:
            canonical_origin = (
                LogisticsZoneOrigin.USER_ADJUSTED
                if proposal_origin.value == "USER_ADJUSTED"
                else LogisticsZoneOrigin.GENERATED
            )
        candidate = replace(
            existing,
            polygon=points,
            origin=canonical_origin,
            profile_id=getattr(proposal, "profile_id", ""),
            vehicle_polygon=list(getattr(proposal, "vehicle_polygon", ())),
            orientation_deg=float(getattr(proposal, "orientation_deg", 0.0)),
            state=LogisticsZoneState.VALID,
            warnings=[],
        )

        scenario = self._zone_edit_scenario()
        if scenario is not None:
            project = self._project(require_geometry=False)
            project.site.logistics_zones = [
                candidate if zone.id == existing.id else zone
                for zone in project.site.logistics_zones
            ]
            if not any(zone.id == candidate.id for zone in project.site.logistics_zones):
                project.site.logistics_zones.append(candidate)
            validation = validate_zone_edit(project, candidate, points, scenario)
            if validation.hard_errors:
                raise ValueError("Зона разгрузки имеет недопустимое положение или размер")
            candidate = replace(
                candidate,
                state=(
                    LogisticsZoneState.WARNING
                    if validation.warnings else LogisticsZoneState.VALID
                ),
                warnings=list(validation.warnings),
            )

        self.logistics_zones = [
            candidate if zone.id == existing.id else zone
            for zone in self.__dict__.get("logistics_zones", ())
        ]
        if not any(zone.id == candidate.id for zone in self.logistics_zones):
            self.logistics_zones.append(candidate)
        self._sync_logistics_legacy_state()
        return candidate

    def _append_canonical_storage_zone(self, polygon) -> LogisticsZone:
        """Validate and append a manually drawn storage zone canonically."""

        self._ensure_canonical_logistics_state()
        points = [tuple(point) for point in polygon]
        errors = validate_polygon(points, "Зона складирования")
        if errors:
            raise ValueError(errors[0])
        if self.site_points and not polygon_inside_polygon(points, self.site_points):
            raise ValueError("Зона складирования должна находиться внутри строительной площадки")
        if self.building_points and self._polygons_overlap(points, self.building_points):
            raise ValueError("Зона складирования не должна пересекать контур здания")
        if any(self._polygons_overlap(points, zone.polygon) for zone in self.restricted_zones):
            raise ValueError("Зона складирования не должна пересекать опасную зону")
        candidate = LogisticsZone(
            f"LOG-STORAGE-{uuid4().hex[:16].upper()}",
            LogisticsZoneKind.STORAGE,
            points,
            origin=LogisticsZoneOrigin.MANUAL,
        )
        scenario = self._zone_edit_scenario()
        if scenario is not None:
            project = self._project(require_geometry=False)
            project.site.logistics_zones.append(candidate)
            validation = validate_zone_edit(project, candidate, points, scenario)
            if validation.hard_errors:
                raise ValueError("Зона складирования имеет недопустимое положение или размер")
            candidate = replace(
                candidate,
                state=(
                    LogisticsZoneState.WARNING
                    if validation.warnings else LogisticsZoneState.VALID
                ),
                warnings=list(validation.warnings),
            )
        self.logistics_zones = [
            *self.__dict__.get("logistics_zones", ()), candidate,
        ]
        self._sync_logistics_legacy_state()
        return candidate

    def _ensure_canonical_logistics_state(self) -> None:
        """Migrate missing legacy zone kinds before the first canonical edit."""
        current = list(self.__dict__.get("logistics_zones", ()))
        present = {zone.kind for zone in current}
        legacy_site = SiteInput(
            boundary=[], building=[],
            unloading_zone=list(self.__dict__.get("unloading_points", ())),
            storage_zones=[
                list(zone) for zone in self.__dict__.get("storage_zones", ())
            ],
            logistics_zones=[],
        )
        for zone in canonicalize_legacy_logistics(legacy_site):
            if zone.kind not in present:
                current.append(zone)
        self.logistics_zones = current

    def _apply_unloading_selection(
        self,
        proposal_id: str,
        center: tuple[float, float],
        length_m: float,
        width_m: float,
        orientation_deg: float,
    ):
        """Select an unchanged generated proposal without treating it as a manual edit."""
        proposal = next(
            (item for item in self.unloading_proposals if item.id == proposal_id),
            None,
        )
        if proposal is None:
            raise ValueError("Выбрана неизвестная зона разгрузки")
        current_center = (
            sum(x for x, _ in proposal.working_polygon) / len(proposal.working_polygon),
            sum(y for _, y in proposal.working_polygon) / len(proposal.working_polygon),
        )
        def unchanged_display_value(value: float, original: float) -> bool:
            # The dialog displays values with Python's default ``:g``
            # precision (six significant digits).  Accept its unavoidable
            # round-trip loss, while still treating a meaningful user edit
            # as a geometry change that requires validation.
            return math.isclose(value, original, rel_tol=5e-6, abs_tol=5e-6)

        unchanged = (
            unchanged_display_value(center[0], current_center[0])
            and unchanged_display_value(center[1], current_center[1])
            and unchanged_display_value(length_m, proposal.working_length_m)
            and unchanged_display_value(width_m, proposal.working_width_m)
            and unchanged_display_value(orientation_deg, proposal.orientation_deg)
        )
        if unchanged:
            self._set_canonical_unloading_zone(
                proposal.working_polygon,
                origin=LogisticsZoneOrigin.GENERATED,
                proposal=proposal,
            )
            self.selected_unloading_proposal_id = proposal.id
            self.unloading_selection_accepted = True
            self.unloading_mode = UnloadingMode.AUTOMATIC
            return proposal
        return self._adjust_selected_unloading(
            center, length_m, width_m, orientation_deg, proposal.id,
        )

    def _unloading_zone_choices(self) -> tuple[UnloadingZoneChoice, ...]:
        manual = (
            self.unloading_points
            if self.unloading_mode is UnloadingMode.MANUAL
            else ()
        )
        return build_unloading_zone_choices(
            self.unloading_proposals, manual, self.site_entrances,
        )

    def _apply_unloading_choice(
        self,
        choice: UnloadingZoneChoice,
        center: tuple[float, float],
        length_m: float,
        width_m: float,
        orientation_deg: float,
    ):
        if choice.proposal_id is not None:
            return self._apply_unloading_selection(
                choice.proposal_id, center, length_m, width_m, orientation_deg,
            )
        self._set_canonical_unloading_zone(
            choice.polygon,
            origin=LogisticsZoneOrigin.MANUAL,
        )
        self.selected_unloading_proposal_id = None
        self.unloading_selection_accepted = False
        self.unloading_mode = UnloadingMode.MANUAL
        self.closed_contours.add("unloading")
        return choice

    def _preview_unloading_choice(self, choice: UnloadingZoneChoice) -> None:
        self.canvas.delete("unloading_choice_preview")
        coordinates = [coordinate for point in choice.polygon for coordinate in self._world_to_canvas(point)]
        self.canvas.create_polygon(
            *coordinates,
            outline=DRAW_COLORS["unloading"],
            fill="",
            width=4,
            dash=(7, 3),
            tags="unloading_choice_preview",
        )

    def _edit_selected_unloading_dialog(self) -> None:
        if self.__dict__.get("_manual_unloading_snapshot") is not None:
            self._cancel_manual_unloading_zone()
        choices = self._unloading_zone_choices()
        if not choices:
            messagebox.showinfo("Зоны разгрузки", "Сначала укажите точку въезда.")
            return
        dialog = tk.Toplevel(self)
        dialog.title("Выбор зоны разгрузки")
        dialog.transient(self)
        dialog.grab_set()
        selected_choice = next(
            (
                choice for choice in choices
                if choice.proposal_id == self.selected_unloading_proposal_id
                or (choice.key == "manual" and self.unloading_mode is UnloadingMode.MANUAL)
            ),
            choices[0],
        )
        selected_var = tk.StringVar(value=selected_choice.label)
        ttk.Label(dialog, text="Доступные зоны").grid(row=0, column=0, padx=8, pady=5, sticky="w")
        combo = ttk.Combobox(
            dialog, textvariable=selected_var,
            values=[choice.label for choice in choices], state="readonly", width=82,
        )
        combo.grid(row=0, column=1, padx=8, pady=5)
        fields = {name: tk.StringVar() for name in ("x", "y", "length", "width", "angle")}
        field_entries = {}

        def load_values(*_args):
            choice = choices[max(0, combo.current())]
            item = next(
                (value for value in self.unloading_proposals if value.id == choice.proposal_id),
                None,
            )
            polygon = choice.polygon
            fields["x"].set(f"{sum(x for x, _ in polygon) / len(polygon):g}")
            fields["y"].set(f"{sum(y for _, y in polygon) / len(polygon):g}")
            fields["length"].set(f"{item.working_length_m if item else max(x for x, _ in polygon) - min(x for x, _ in polygon):g}")
            fields["width"].set(f"{item.working_width_m if item else max(y for _, y in polygon) - min(y for _, y in polygon):g}")
            fields["angle"].set(f"{item.orientation_deg if item else 0.0:g}")
            for entry in field_entries.values():
                entry.configure(state="normal" if item is not None else "disabled")
            self._preview_unloading_choice(choice)

        combo.bind("<<ComboboxSelected>>", load_values)
        for row, (key, label) in enumerate((
            ("x", "Центр X, м"), ("y", "Центр Y, м"),
            ("length", "Длина, м"), ("width", "Ширина, м"), ("angle", "Угол, °"),
        ), start=1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, padx=8, pady=4, sticky="w")
            entry = ttk.Entry(dialog, textvariable=fields[key], width=18)
            entry.grid(row=row, column=1, padx=8, pady=4, sticky="ew")
            field_entries[key] = entry
        load_values()

        def apply():
            try:
                self._apply_unloading_choice(
                    choices[max(0, combo.current())],
                    (float(fields["x"].get().replace(",", ".")), float(fields["y"].get().replace(",", "."))),
                    float(fields["length"].get().replace(",", ".")),
                    float(fields["width"].get().replace(",", ".")),
                    float(fields["angle"].get().replace(",", ".")),
                )
                self._mark_logistics_changed()
                self.canvas.delete("unloading_choice_preview")
                self._redraw_loaded_markup()
                dialog.destroy()
            except ValueError as exc:
                messagebox.showerror("Зона не изменена", _public_error(self, exc, "изменить зону"), parent=dialog)

        def close():
            self.canvas.delete("unloading_choice_preview")
            self._redraw_loaded_markup()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", close)
        ttk.Button(dialog, text="Выбрать эту зону", command=apply, style="Accent.TButton").grid(
            row=6, column=0, columnspan=2, pady=8,
        )

    def _start_manual_unloading_zone(self) -> bool:
        """Open an empty draft without replacing the active unloading zone."""

        if self.m_per_pixel is None:
            messagebox.showwarning("Сначала масштаб", "Сначала выберите две точки масштаба.")
            return False
        if self.__dict__.get("_manual_unloading_snapshot") is not None:
            self._cancel_manual_unloading_zone()
        self._manual_unloading_snapshot = {
            "points": list(self.unloading_points),
            "pixels": list(self.contour_pixels["unloading"]),
            "closed": "unloading" in self.closed_contours,
            "proposal_id": self.selected_unloading_proposal_id,
            "accepted": self.unloading_selection_accepted,
            "unloading_mode": self.unloading_mode,
            "previous_mode": self.mode,
        }
        self._manual_unloading_draft_points = []
        self.contour_pixels["unloading"] = []
        self.closed_contours.discard("unloading")
        self.mode = "unloading"
        self.status.set(
            "Ручная зона разгрузки: укажите вершины нового контура. "
            "Сохранённая зона будет заменена только после замыкания."
        )
        self._update_properties()
        return True

    def _cancel_manual_unloading_zone(self, _event=None) -> bool:
        """Discard the draft and restore the exact previously active selection."""

        snapshot = self.__dict__.get("_manual_unloading_snapshot")
        if snapshot is None:
            return False
        self.unloading_points = list(snapshot["points"])
        self.contour_pixels["unloading"] = list(snapshot["pixels"])
        if snapshot["closed"]:
            self.closed_contours.add("unloading")
        else:
            self.closed_contours.discard("unloading")
        self.selected_unloading_proposal_id = snapshot["proposal_id"]
        self.unloading_selection_accepted = snapshot["accepted"]
        self.unloading_mode = snapshot["unloading_mode"]
        self.mode = snapshot["previous_mode"]
        self._manual_unloading_snapshot = None
        self._manual_unloading_draft_points = []
        self.canvas.delete("draw_unloading_draft")
        self._redraw_loaded_markup()
        self.status.set("Рисование ручной зоны отменено; прежняя зона восстановлена.")
        self._update_properties()
        return True

    def _commit_manual_unloading_zone(self) -> bool:
        """Publish a valid draft while retaining generated proposals for reuse."""

        if self.__dict__.get("_manual_unloading_snapshot") is None:
            return False
        points = list(self.__dict__.get("_manual_unloading_draft_points", ()))
        pixels = list(self.contour_pixels["unloading"])
        if len(points) < 3 or len(set(points)) < 3:
            return False
        try:
            self._set_canonical_unloading_zone(
                points,
                origin=LogisticsZoneOrigin.MANUAL,
            )
        except ValueError as exc:
            messagebox.showwarning(
                "Зона не сохранена",
                _public_error(self, exc, "сохранить зону разгрузки"),
            )
            return False
        self.contour_pixels["unloading"] = pixels
        self.closed_contours.add("unloading")
        self.unloading_mode = UnloadingMode.MANUAL
        self.selected_unloading_proposal_id = None
        self.unloading_selection_accepted = False
        self._manual_unloading_snapshot = None
        self._manual_unloading_draft_points = []
        self.canvas.delete("draw_unloading_draft")
        self._redraw_loaded_markup()
        self.status.set("Ручная зона разгрузки замкнута и выбрана.")
        self._mark_logistics_changed()
        self._update_properties()
        return True

    def _default_loads(self) -> list[Load]:
        data = json.loads(self.loads_path.read_text(encoding="utf-8"))
        return [Load(name=x["name"], load_kg=x["load_kg"], rigging_kg=x["rigging_kg"], length_m=x["length_m"], width_m=x["width_m"], height_m=x["height_m"], lifts=10, active=False) for x in data["loads"]]

    def _configure_revit_theme(self):
        """Единая тёмная тема в логике интерфейса Autodesk Revit 2025."""
        style = ttk.Style(self)
        style.theme_use("clam")
        self.option_add("*Font", "{Segoe UI} 9")
        self.option_add("*TCombobox*Listbox.font", "{Segoe UI} 9")
        self.option_add("*TCombobox*Listbox.background", UI["field"])
        self.option_add("*TCombobox*Listbox.foreground", UI["text"])
        style.configure(".", background=UI["panel"], foreground=UI["text"], font=("Segoe UI", 9))
        style.configure("TFrame", background=UI["panel"])
        style.configure("Workspace.TFrame", background=UI["workspace"])
        style.configure("TLabel", background=UI["panel"], foreground=UI["text"])
        style.configure("Muted.TLabel", foreground=UI["muted"])
        style.configure("TLabelFrame", background=UI["panel"], bordercolor=UI["border"], relief="solid")
        style.configure("TLabelFrame.Label", background=UI["panel"], foreground=UI["text"], font=("Segoe UI Semibold", 9))
        style.configure("TEntry", fieldbackground=UI["field"], foreground=UI["text"], bordercolor=UI["border"], insertcolor=UI["text"], padding=5)
        style.map("TEntry", bordercolor=[("focus", UI["accent"])], fieldbackground=[("disabled", UI["chrome"])])
        style.configure("TCombobox", fieldbackground=UI["field"], foreground=UI["text"], arrowcolor=UI["text"], bordercolor=UI["border"], padding=4)
        style.configure("TCheckbutton", background=UI["panel"], foreground=UI["text"])
        style.configure("TRadiobutton", background=UI["panel"], foreground=UI["text"])
        style.map("TCheckbutton", background=[("active", UI["panel_alt"])], foreground=[("disabled", UI["muted"])])
        style.map("TRadiobutton", background=[("active", UI["panel_alt"])])
        style.configure("TButton", background=UI["panel_alt"], foreground=UI["text"], bordercolor=UI["border"], padding=(10, 6), relief="flat")
        style.map("TButton", background=[("active", "#46505a"), ("pressed", UI["selection"])], bordercolor=[("focus", UI["accent"])])
        style.configure("Accent.TButton", background=UI["accent"], foreground="#ffffff", font=("Segoe UI Semibold", 9), padding=(14, 8))
        style.map("Accent.TButton", background=[("active", UI["accent_hover"]), ("pressed", "#23679f")])
        style.configure("Ribbon.TButton", background=UI["ribbon"], foreground=UI["text"], bordercolor=UI["ribbon"], padding=(9, 5))
        style.map("Ribbon.TButton", background=[("active", "#505963"), ("pressed", UI["selection"])])
        style.configure("TNotebook", background=UI["workspace"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=UI["chrome"], foreground=UI["muted"], padding=(14, 7), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", UI["panel_alt"]), ("active", "#3d464f")], foreground=[("selected", "#ffffff"), ("active", "#ffffff")])
        style.configure("Treeview", background=UI["field"], fieldbackground=UI["field"], foreground=UI["text"], bordercolor=UI["border"], rowheight=24)
        style.map("Treeview", background=[("selected", UI["selection"])], foreground=[("selected", "#ffffff")])
        style.configure("Treeview.Heading", background=UI["panel_alt"], foreground=UI["text"], relief="flat", padding=(6, 6), font=("Segoe UI Semibold", 9))
        style.map("Treeview.Heading", background=[("active", "#46505a")])
        style.configure("TSeparator", background=UI["border"])

    def _configure_text_editing(self):
        """Надёжные команды редактирования, включая русскую раскладку Windows."""
        self._edit_context_widget = None
        self._edit_context_menu = tk.Menu(
            self,
            tearoff=False,
            bg=UI["panel_alt"],
            fg=UI["text"],
            activebackground=UI["selection"],
            activeforeground="#ffffff",
        )
        for label, action in (
            ("Вырезать", "cut"),
            ("Копировать", "copy"),
            ("Вставить", "paste"),
            ("Выделить всё", "select_all"),
        ):
            self._edit_context_menu.add_command(
                label=label,
                command=lambda selected_action=action: self._text_edit_action(
                    self._edit_context_widget, selected_action
                ),
            )
        self.bind_all("<Control-KeyPress>", self._handle_text_shortcut, add="+")
        self.bind_all("<Control-s>", self._save_project_shortcut, add="+")
        self.bind_all("<Control-S>", self._save_project_shortcut, add="+")
        for widget_class in ("Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"):
            self.bind_class(widget_class, "<Button-3>", self._show_text_context_menu, add="+")

    def _save_project_shortcut(self, _event=None):
        self.save_project_draft()
        return "break"

    @staticmethod
    def _is_text_widget(widget):
        return widget is not None and widget.winfo_class() in {
            "Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"
        }

    @staticmethod
    def _widget_is_writable(widget):
        try:
            return str(widget.cget("state")) not in {"disabled", "readonly"}
        except tk.TclError:
            return True

    @staticmethod
    def _selected_text(widget):
        try:
            if widget.winfo_class() == "Text":
                return widget.get("sel.first", "sel.last")
            return widget.get()[widget.index("sel.first"):widget.index("sel.last")]
        except (tk.TclError, ValueError):
            return ""

    @staticmethod
    def _delete_selection(widget):
        try:
            if widget.winfo_class() == "Text":
                widget.delete("sel.first", "sel.last")
            else:
                widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass

    def _text_edit_action(self, widget, action):
        if not self._is_text_widget(widget):
            return None
        if action in {"paste", "cut"} and not self._widget_is_writable(widget):
            return "break"
        if action == "select_all":
            if widget.winfo_class() == "Text":
                widget.tag_add("sel", "1.0", "end-1c")
                widget.mark_set("insert", "end-1c")
            else:
                widget.selection_range(0, "end")
                widget.icursor("end")
            return "break"
        if action in {"copy", "cut"}:
            selected = self._selected_text(widget)
            if selected:
                self.clipboard_clear()
                self.clipboard_append(selected)
                if action == "cut":
                    self._delete_selection(widget)
            return "break"
        if action == "paste":
            try:
                value = self.clipboard_get()
            except tk.TclError:
                return "break"
            if widget.winfo_class() != "Text":
                value = value.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
            self._delete_selection(widget)
            widget.insert("insert", value)
            return "break"
        return None

    def _handle_text_shortcut(self, event):
        if not event.state & 0x0004 or not self._is_text_widget(event.widget):
            return None
        by_keycode = {65: "select_all", 67: "copy", 86: "paste", 88: "cut"}
        by_keysym = {"a": "select_all", "c": "copy", "v": "paste", "x": "cut"}
        action = by_keycode.get(event.keycode) or by_keysym.get(str(event.keysym).lower())
        return self._text_edit_action(event.widget, action) if action else None

    def _show_text_context_menu(self, event):
        if not self._is_text_widget(event.widget):
            return None
        self._edit_context_widget = event.widget
        event.widget.focus_set()
        self._edit_context_menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def _build_ui(self):
        self._build_title_and_ribbon()
        work = tk.PanedWindow(self, orient="horizontal", bg=UI["border"], sashwidth=4, bd=0, relief="flat")
        work.pack(fill="both", expand=True)

        left = tk.Frame(work, bg=UI["panel"], width=235, bd=0)
        center = ttk.Frame(work, style="Workspace.TFrame")
        right = tk.Frame(work, bg=UI["panel"], width=265, bd=0)
        work.add(left, minsize=150, width=220)
        work.add(center, minsize=500, stretch="always")
        work.add(right, minsize=170, width=245)

        self._build_project_browser(left)
        self.notebook = ttk.Notebook(center)
        self.notebook.pack(fill="both", expand=True)
        self.tabs = {name: ttk.Frame(self.notebook) for name in ("1. Проект", "2. План", "3. Разрез", "4. Грузы", "5. Расчёт", "6. Отчёт")}
        for name, frame in self.tabs.items():
            self.notebook.add(frame, text=name)
        self._build_project_tab()
        self._build_plan_tab()
        self._build_section_tab()
        self._build_loads_tab()
        self._build_calculation_tab()
        self._build_report_tab()
        self._build_workflow_stage_strip(center)
        self._build_properties_panel(right)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.status = tk.StringVar(value="Создайте проект и загрузите векторный PDF-план.")
        status_bar = tk.Frame(self, bg="#181c20", height=25)
        status_bar.pack(fill="x", side="bottom")
        status_bar.pack_propagate(False)
        tk.Label(status_bar, text="КРАНПЛАН", bg=UI["accent"], fg="white", font=("Segoe UI Semibold", 8), padx=12).pack(side="left", fill="y")
        tk.Label(status_bar, textvariable=self.status, bg="#181c20", fg=UI["muted"], anchor="w", padx=10).pack(side="left", fill="both", expand=True)
        tk.Label(status_bar, text="Готов  |  локальный режим", bg="#181c20", fg=UI["muted"], padx=12).pack(side="right", fill="y")
        self.after_idle(self._update_properties)

    def _build_workflow_stage_strip(self, parent) -> None:
        strip = ttk.Frame(parent)
        strip.place(relx=1.0, x=-10, y=2, anchor="ne")
        ttk.Label(strip, text="Этап 1. Расстановка кранов").pack(side="left", padx=6)
        ttk.Label(strip, text="→").pack(side="left")
        self.stage2_navigation_button = ttk.Button(
            strip,
            text="Этап 2. Комплект ППРк",
            command=lambda: self._show_tab(5),
            state="disabled",
        )
        self.stage2_navigation_button.pack(side="left", padx=6)

    def _top_menu_spec(self):
        """Return the actionable commands displayed in the application menu bar."""
        return (
            ("Файл", (
                ("Открыть проект", self.open_project),
                ("Сохранить черновик проекта", self.save_project_draft),
                ("Выход", self.destroy),
            )),
            ("Проект", (
                ("Карточка объекта", lambda: self._show_tab(0)),
                ("Загрузить план PDF", self.choose_plan),
                ("Загрузить разрез PDF", self.choose_section),
            )),
            ("Разметка", (
                ("Граница площадки", lambda: self._activate_plan_mode("site")),
                ("Контур здания", lambda: self._activate_plan_mode("building")),
                ("Точка въезда", lambda: self._activate_plan_mode("entrance")),
                ("Запретная зона", lambda: self._activate_plan_mode("restricted")),
            )),
            ("Краны", (
                ("Ведомость грузов", lambda: self._show_tab(3)),
                ("Каталог кранов", lambda: self.show_library("cranes")),
                ("Добавить кран вручную", self.show_user_crane_editor),
            )),
            ("Расчёт", (
                ("Параметры расчёта", lambda: self._show_tab(4)),
                ("Рассчитать варианты", self._run_stage1_calculation),
                ("Результаты", lambda: self._show_tab(4)),
            )),
            ("Документация", (
                ("Комплект ППРк", lambda: self._show_tab(5)),
                ("Предпросмотр", self.preview_report_pages),
                ("Сформировать ППРк", self.save_and_report),
            )),
            ("Вид", (
                ("Карточка объекта", lambda: self._show_tab(0)),
                ("Стройгенплан", lambda: self._show_tab(1)),
                ("Высотная привязка", lambda: self._show_tab(2)),
                ("Ведомость грузов", lambda: self._show_tab(3)),
            )),
            ("Управление", (
                ("Сохранить черновик проекта", self.save_project_draft),
                ("Каталог кранов", lambda: self.show_library("cranes")),
                ("Нормативные документы", lambda: self.show_library("regulations")),
            )),
        )

    def _build_title_and_ribbon(self):
        title_bar = tk.Frame(self, bg="#171b1f", height=32)
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)
        tk.Label(title_bar, text="К", bg=UI["accent"], fg="white", width=3, font=("Segoe UI Semibold", 11)).pack(side="left", fill="y")
        tk.Label(title_bar, text=f"КранПлан {APP_VERSION}", bg="#171b1f", fg=UI["text"], font=("Segoe UI Semibold", 10), padx=10).pack(side="left")
        tk.Label(title_bar, text="Предварительная расстановка башенных кранов", bg="#171b1f", fg=UI["muted"], font=("Segoe UI", 9)).pack(side="left", padx=8)
        tk.Label(title_bar, text="BIM / ППРк", bg="#171b1f", fg=UI["muted"], font=("Segoe UI", 8), padx=12).pack(side="right")

        menu_bar = tk.Frame(self, bg=UI["chrome"], height=29)
        menu_bar.pack(fill="x")
        menu_bar.pack_propagate(False)
        self.top_menu_buttons = {}
        for label, items in self._top_menu_spec():
            button = tk.Menubutton(
                menu_bar,
                text=label,
                bg=UI["chrome"],
                fg=UI["text"],
                activebackground=UI["selection"],
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                padx=13,
                font=("Segoe UI", 9),
                cursor="hand2",
            )
            menu = tk.Menu(
                button,
                tearoff=False,
                bg=UI["panel_alt"],
                fg=UI["text"],
                activebackground=UI["selection"],
                activeforeground="#ffffff",
                relief="flat",
                bd=1,
            )
            for item_label, command in items:
                menu.add_command(label=item_label, command=command)
            button.configure(menu=menu)
            button.pack(side="left", fill="y")
            self.top_menu_buttons[label] = button

        ribbon = tk.Frame(self, bg=UI["ribbon"], height=46, highlightthickness=0)
        ribbon.pack(fill="x")
        ribbon.pack_propagate(False)

        def group(title, commands):
            box = tk.Frame(ribbon, bg=UI["ribbon"], padx=6, pady=2)
            box.pack(side="left", fill="y")
            body = tk.Frame(box, bg=UI["ribbon"])
            body.pack(fill="both", expand=True)
            for text, command in commands:
                ttk.Button(body, text=text, command=command, style="Ribbon.TButton").pack(side="left", padx=2, fill="y")
            tk.Label(box, text=title, bg=UI["ribbon"], fg=UI["muted"], font=("Segoe UI", 8)).pack(side="bottom")
            tk.Frame(ribbon, bg=UI["border"], width=1).pack(side="left", fill="y", pady=3)

        group("Проект", (("Открыть", self.open_project), ("Загрузить план", self.choose_plan), ("Загрузить разрез", self.choose_section)))
        group("Виды", (("Стройгенплан", lambda: self._show_tab(1)), ("Разрез", lambda: self._show_tab(2)), ("Грузы", lambda: self._show_tab(3))))
        group("Модель", (("Граница", lambda: self._activate_plan_mode("site")), ("Здание", lambda: self._activate_plan_mode("building")), ("Запретная зона", lambda: self._activate_plan_mode("restricted"))))
        group("Анализ", (("Рассчитать", self._run_stage1_calculation), ("Результаты", lambda: self._show_tab(4))))
        group("Справочники", (("Каталог кранов", lambda: self.show_library("cranes")), ("Нормативы", lambda: self.show_library("regulations"))))
        group("Выпуск", (("Предпросмотр", self.preview_report_pages), ("Сформировать ППРк", self.save_and_report)))

    def _build_project_browser(self, parent):
        tk.Label(parent, text="ДИСПЕТЧЕР ПРОЕКТА", bg=UI["chrome"], fg=UI["text"], anchor="w", padx=10, pady=7, font=("Segoe UI Semibold", 9)).pack(fill="x")
        search = tk.Entry(parent, bg=UI["field"], fg=UI["muted"], insertbackground=UI["text"], relief="flat", bd=0, font=("Segoe UI", 9))
        search.insert(0, "  Поиск")
        search.pack(fill="x", padx=7, pady=7, ipady=5)
        self.nav_tree = ttk.Treeview(parent, show="tree", selectmode="browse")
        self.nav_tree.pack(fill="both", expand=True, padx=5, pady=(0, 5))
        root = self.nav_tree.insert("", "end", iid="project_root", text="▾ КранПлан — проект", open=True)
        views = self.nav_tree.insert(root, "end", iid="views_root", text="▾ Рабочие виды", open=True)
        for index, text in enumerate(("Карточка объекта", "Стройгенплан", "Высотная привязка", "Ведомость грузов", "Варианты кранов", "Комплект ППРк")):
            self.nav_tree.insert(views, "end", iid=f"tab_{index}", text=f"   {text}")
        data = self.nav_tree.insert(root, "end", text="▾ Данные проекта", open=True)
        self.nav_tree.insert(data, "end", iid="library_cranes", text="   Каталог кранов")
        self.nav_tree.insert(data, "end", iid="library_regulations", text="   Нормативные документы")
        self.nav_tree.insert(data, "end", text="   Сохранённые варианты")
        self.nav_tree.selection_set("tab_0")
        self.nav_tree.bind("<<TreeviewSelect>>", self._on_project_browser_select)

    def _build_properties_panel(self, parent):
        tk.Label(parent, text="СВОЙСТВА", bg=UI["chrome"], fg=UI["text"], anchor="w", padx=10, pady=7, font=("Segoe UI Semibold", 9)).pack(fill="x")
        self.property_values = {}
        sections = (
            ("Вид", (("Активный вид", "view"), ("Режим", "mode"), ("Масштаб плана", "scale"))),
            ("Объект", (("Название", "project"), ("Город", "city"), ("План", "plan"), ("Разрез", "section"))),
            ("Расчёт", (("Варианты", "scenarios"), ("Приоритет", "priority"), ("Рабочее время", "hours"))),
        )
        for section, rows in sections:
            tk.Label(parent, text=section, bg=UI["panel_alt"], fg=UI["text"], anchor="w", padx=9, pady=4, font=("Segoe UI Semibold", 8)).pack(fill="x", pady=(5, 0))
            for label, key in rows:
                row = tk.Frame(parent, bg=UI["panel"])
                row.pack(fill="x", padx=8, pady=3)
                tk.Label(row, text=label, bg=UI["panel"], fg=UI["muted"], anchor="w", width=14, font=("Segoe UI", 8)).pack(side="left")
                value = tk.Label(row, text="—", bg=UI["field"], fg=UI["text"], anchor="w", padx=6, pady=3, font=("Segoe UI", 8))
                value.pack(side="left", fill="x", expand=True)
                self.property_values[key] = value

    def _show_tab(self, index):
        self.notebook.select(index)

    def _activate_plan_mode(self, mode):
        self._show_tab(1)
        self.set_mode(mode)

    def _on_project_browser_select(self, _event=None):
        selected = self.nav_tree.selection()
        if selected and selected[0].startswith("tab_"):
            self._show_tab(int(selected[0].split("_", 1)[1]))
        elif selected and selected[0] == "library_cranes":
            self.show_library("cranes")
            self.after_idle(self._restore_current_tab_selection)
        elif selected and selected[0] == "library_regulations":
            self.show_library("regulations")
            self.after_idle(self._restore_current_tab_selection)

    def _restore_current_tab_selection(self):
        index = self.notebook.index(self.notebook.select())
        iid = f"tab_{index}"
        if self.nav_tree.exists(iid):
            self.nav_tree.selection_set(iid)

    def show_library(self, library_name: str):
        try:
            library_root, data = load_library(self.resource_root, library_name)
        except Exception as exc:
            messagebox.showerror("Локальная библиотека", _public_error(self, exc, "загрузить локальную библиотеку"))
            return

        dialog = tk.Toplevel(self)
        dialog.title(data.get("title", "Локальная библиотека"))
        dialog.geometry("1040x640")
        dialog.minsize(860, 520)
        dialog.configure(bg=UI["window"])
        dialog.transient(self)

        head = tk.Frame(dialog, bg=UI["chrome"], padx=18, pady=14)
        head.pack(fill="x")
        tk.Label(head, text=data.get("title", "Локальная библиотека"), bg=UI["chrome"], fg=UI["text"], font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(head, text=data.get("description", ""), bg=UI["chrome"], fg=UI["muted"], font=("Segoe UI", 9), wraplength=930, justify="left").pack(anchor="w", pady=(4, 0))

        body = tk.PanedWindow(dialog, orient="horizontal", bg=UI["border"], sashwidth=4, bd=0)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        left = tk.Frame(body, bg=UI["panel"])
        right = tk.Frame(body, bg=UI["panel"], padx=16, pady=14)
        body.add(left, minsize=520, stretch="always")
        body.add(right, minsize=300, width=360)

        tree = ttk.Treeview(left, columns=("category", "status"), show="tree headings", selectmode="browse")
        tree.heading("#0", text="Документ / модель")
        tree.heading("category", text="Раздел")
        tree.heading("status", text="Статус")
        tree.column("#0", width=330, minwidth=240)
        tree.column("category", width=150, minwidth=110)
        tree.column("status", width=210, minwidth=140)
        scroll = ttk.Scrollbar(left, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        entries = data["entries"]
        by_iid = {}
        for index, entry in enumerate(entries):
            iid = f"doc_{index}"
            by_iid[iid] = entry
            tree.insert("", "end", iid=iid, text=entry.get("title", "Без названия"), values=(entry.get("category", ""), entry.get("status", "")))

        title_var = tk.StringVar(value="Выберите документ")
        category_var = tk.StringVar(value="")
        path_var = tk.StringVar(value="")
        tk.Label(right, textvariable=title_var, bg=UI["panel"], fg=UI["text"], font=("Segoe UI Semibold", 13), wraplength=325, justify="left").pack(anchor="w")
        tk.Label(right, textvariable=category_var, bg=UI["panel"], fg=UI["cyan"], font=("Segoe UI Semibold", 9), wraplength=325, justify="left").pack(anchor="w", pady=(8, 12))
        notes = tk.Text(right, height=12, bg=UI["field"], fg=UI["text"], insertbackground=UI["text"], relief="flat", wrap="word", padx=10, pady=10, font=("Segoe UI", 9))
        notes.pack(fill="both", expand=True)
        notes.configure(state="disabled")
        tk.Label(right, textvariable=path_var, bg=UI["panel"], fg=UI["muted"], font=("Segoe UI", 8), wraplength=325, justify="left").pack(anchor="w", pady=(10, 8))

        selected_entry = {"value": None}

        def show_selected(_event=None):
            selection = tree.selection()
            if not selection:
                return
            entry = by_iid[selection[0]]
            selected_entry["value"] = entry
            title_var.set(entry.get("title", ""))
            category_var.set(f"{entry.get('category', '')}  •  {entry.get('status', '')}")
            local_path = resolve_local_file(library_root, entry.get("local_file", ""))
            path_var.set(f"Локальный файл: {local_path.name}" if local_path.exists() else f"Файл не найден: {local_path.name}")
            details = entry.get("notes", "")
            source = entry.get("source_url", "")
            if source:
                details += f"\n\nИсточник загрузки / официальная карточка:\n{source}"
            notes.configure(state="normal")
            notes.delete("1.0", "end")
            notes.insert("1.0", details)
            notes.configure(state="disabled")

        def open_selected():
            entry = selected_entry["value"]
            if not entry:
                messagebox.showinfo("Локальная библиотека", "Сначала выберите документ.", parent=dialog)
                return
            try:
                open_local_path(resolve_local_file(library_root, entry.get("local_file", "")))
            except Exception as exc:
                messagebox.showerror("Локальная библиотека", _public_error(self, exc, "открыть файл библиотеки"), parent=dialog)

        actions = tk.Frame(right, bg=UI["panel"])
        actions.pack(fill="x")
        ttk.Button(actions, text="Открыть документ", command=open_selected, style="Accent.TButton").pack(side="left", padx=(0, 7))
        if library_name == "cranes":
            ttk.Button(
                actions,
                text="Добавить кран вручную",
                command=lambda: self.show_user_crane_editor(dialog),
            ).pack(side="left", padx=(0, 7))
        ttk.Button(actions, text="Открыть весь список", command=lambda: open_local_path(resolve_local_file(library_root, data.get("index_file", "index.html")))).pack(side="left")
        ttk.Button(actions, text="Открыть папку", command=lambda: open_local_path(library_root)).pack(side="right")

        tree.bind("<<TreeviewSelect>>", show_selected)
        tree.bind("<Double-1>", lambda _event: open_selected())
        if entries:
            tree.selection_set("doc_0")
            show_selected()
        self.status.set(f"Открыта локальная библиотека: {data.get('title', '')}.")

    def show_user_crane_editor(self, parent=None):
        dialog = tk.Toplevel(self)
        dialog.title("Пользовательский каталог башенных кранов")
        dialog.geometry("1120x720")
        dialog.minsize(940, 620)
        dialog.configure(bg=UI["window"])
        dialog.transient(parent or self)

        head = tk.Frame(dialog, bg=UI["chrome"], padx=18, pady=12)
        head.pack(fill="x")
        tk.Label(
            head,
            text="Добавление башенного крана вручную",
            bg=UI["chrome"], fg=UI["text"], font=("Segoe UI Semibold", 15),
        ).pack(anchor="w")
        tk.Label(
            head,
            text=("Введённые характеристики сразу участвуют в предварительном подборе, "
                  "но результат всегда требует экспертной проверки по паспорту крана."),
            bg=UI["chrome"], fg="#ffd166", font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(4, 0))

        body = tk.PanedWindow(dialog, orient="horizontal", bg=UI["border"], sashwidth=4, bd=0)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        list_frame = tk.Frame(body, bg=UI["panel"])
        form = tk.Frame(body, bg=UI["panel"], padx=16, pady=12)
        body.add(list_frame, minsize=430, stretch="always")
        body.add(form, minsize=460, width=560)

        tree = ttk.Treeview(
            list_frame,
            columns=("jib", "capacity", "height"),
            show="tree headings",
            selectmode="browse",
        )
        tree.heading("#0", text="Изготовитель / модель")
        tree.heading("jib", text="Стрела, м")
        tree.heading("capacity", text="Макс., кг")
        tree.heading("height", text="Своб. высота, м")
        tree.column("#0", width=245, minwidth=180)
        tree.column("jib", width=75, anchor="center")
        tree.column("capacity", width=90, anchor="e")
        tree.column("height", width=100, anchor="center")
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        variables = {
            "manufacturer": tk.StringVar(),
            "model": tk.StringVar(),
            "jib_length_m": tk.StringVar(),
            "max_capacity_kg": tk.StringVar(),
            "max_free_standing_hook_height_m": tk.StringVar(),
        }
        labels = (
            ("Изготовитель", "manufacturer"),
            ("Модель", "model"),
            ("Длина стрелы, м", "jib_length_m"),
            ("Максимальная грузоподъёмность, кг", "max_capacity_kg"),
            ("Максимальная высота свободного стояния, м", "max_free_standing_hook_height_m"),
        )
        form.columnconfigure(1, weight=1)
        for row, (label, key) in enumerate(labels):
            tk.Label(form, text=label, bg=UI["panel"], fg=UI["text"], anchor="w").grid(
                row=row, column=0, sticky="w", padx=(0, 12), pady=4
            )
            ttk.Entry(form, textvariable=variables[key]).grid(row=row, column=1, sticky="ew", pady=4)

        curve_row = len(labels)
        tk.Label(
            form,
            text="Грузовая характеристика: одна строка «вылет, м; груз, кг»",
            bg=UI["panel"], fg=UI["text"], anchor="w",
        ).grid(row=curve_row, column=0, columnspan=2, sticky="w", pady=(10, 4))
        curve_text = tk.Text(
            form, height=10, bg=UI["field"], fg=UI["text"], insertbackground=UI["text"],
            relief="flat", font=("Consolas", 9), padx=8, pady=8,
        )
        curve_text.grid(row=curve_row + 1, column=0, columnspan=2, sticky="nsew")
        form.rowconfigure(curve_row + 1, weight=1)

        tk.Label(form, text="Примечание / источник", bg=UI["panel"], fg=UI["text"]).grid(
            row=curve_row + 2, column=0, columnspan=2, sticky="w", pady=(10, 4)
        )
        notes_text = tk.Text(
            form, height=4, bg=UI["field"], fg=UI["text"], insertbackground=UI["text"],
            relief="flat", wrap="word", padx=8, pady=8,
        )
        notes_text.grid(row=curve_row + 3, column=0, columnspan=2, sticky="ew")

        brochure_var = tk.StringVar()
        brochure_line = tk.Frame(form, bg=UI["panel"])
        brochure_line.grid(row=curve_row + 4, column=0, columnspan=2, sticky="ew", pady=(10, 4))
        brochure_line.columnconfigure(0, weight=1)
        ttk.Entry(brochure_line, textvariable=brochure_var, state="readonly").grid(row=0, column=0, sticky="ew")

        def choose_brochure():
            path = filedialog.askopenfilename(
                title="Выберите PDF-брошюру крана", filetypes=[("PDF", "*.pdf")], parent=dialog
            )
            if path:
                brochure_var.set(path)

        ttk.Button(brochure_line, text="Выбрать PDF-брошюру", command=choose_brochure).grid(
            row=0, column=1, padx=(8, 0)
        )

        entries_by_iid = {}

        def reload_entries(select_id=None):
            tree.delete(*tree.get_children())
            entries_by_iid.clear()
            try:
                entries = load_user_cranes(self.user_catalog_path)
            except Exception as exc:
                messagebox.showerror("Каталог не открыт", _public_error(self, exc, "открыть каталог"), parent=dialog)
                return
            for index, entry in enumerate(entries):
                iid = f"user_{index}"
                entries_by_iid[iid] = entry
                tree.insert(
                    "", "end", iid=iid,
                    text=f"{entry.get('manufacturer', '')} {entry.get('model', '')}".strip(),
                    values=(
                        f"{float(entry.get('jib_length_m', 0)):g}",
                        f"{float(entry.get('max_capacity_kg', 0)):g}",
                        f"{float(entry.get('max_free_standing_hook_height_m', 0)):g}",
                    ),
                )
                if entry.get("id") == select_id:
                    tree.selection_set(iid)
                    tree.see(iid)

        def save_entry():
            fields = {key: variable.get() for key, variable in variables.items()}
            fields["capacity_curve"] = curve_text.get("1.0", "end")
            fields["notes"] = notes_text.get("1.0", "end")
            try:
                payload = build_user_crane_payload(fields)
                entry = add_user_crane(
                    self.user_catalog_path,
                    payload,
                    brochure_var.get().strip() or None,
                )
            except Exception as exc:
                messagebox.showerror("Кран не добавлен", _public_error(self, exc, "добавить кран"), parent=dialog)
                return
            reload_entries(entry["id"])
            self._reset_calculation_results()
            self.status.set(f"Добавлен пользовательский кран: {entry['model']}.")
            messagebox.showinfo(
                "Кран добавлен",
                "Конфигурация включена в предварительный подбор. Перед выпуском ППРк "
                "обязательно проверьте грузовую характеристику по паспорту изготовителя.",
                parent=dialog,
            )

        def selected_entry():
            selection = tree.selection()
            return entries_by_iid.get(selection[0]) if selection else None

        def remove_selected():
            entry = selected_entry()
            if not entry:
                messagebox.showinfo("Удаление", "Выберите пользовательский кран.", parent=dialog)
                return
            if not messagebox.askyesno(
                "Удалить конфигурацию",
                f"Удалить {entry.get('manufacturer', '')} {entry.get('model', '')}?",
                parent=dialog,
            ):
                return
            try:
                delete_user_crane(self.user_catalog_path, entry["id"])
            except Exception as exc:
                messagebox.showerror("Кран не удалён", _public_error(self, exc, "удалить кран"), parent=dialog)
                return
            reload_entries()
            self._reset_calculation_results()
            self.status.set("Пользовательская конфигурация крана удалена.")

        def open_brochure():
            entry = selected_entry()
            if not entry or not entry.get("brochure_file"):
                messagebox.showinfo("Брошюра", "Для выбранного крана PDF-брошюра не приложена.", parent=dialog)
                return
            try:
                open_local_path(resolve_local_file(self.user_crane_root, entry["brochure_file"]))
            except Exception as exc:
                messagebox.showerror("Брошюра не открыта", _public_error(self, exc, "открыть брошюру"), parent=dialog)

        buttons = tk.Frame(form, bg=UI["panel"])
        buttons.grid(row=curve_row + 5, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text="Добавить в каталог", command=save_entry, style="Accent.TButton").pack(side="left")
        ttk.Button(buttons, text="Открыть брошюру", command=open_brochure).pack(side="left", padx=8)
        ttk.Button(buttons, text="Удалить выбранный", command=remove_selected).pack(side="right")
        reload_entries()

    def _on_tab_changed(self, _event=None):
        index = self.notebook.index(self.notebook.select())
        if index == 5 and "release_tabs" in self.__dict__:
            self._refresh_completeness()
        iid = f"tab_{index}"
        if self.nav_tree.exists(iid):
            self.nav_tree.selection_set(iid)
            self.nav_tree.see(iid)
        self._update_properties()

    def _update_properties(self):
        if not hasattr(self, "property_values"):
            return
        index = self.notebook.index(self.notebook.select()) if hasattr(self, "notebook") else 0
        names = ("Карточка объекта", "Стройгенплан", "Высотная привязка", "Ведомость грузов", "Варианты кранов", "Комплект ППРк")
        values = {
            "view": names[index],
            "mode": mode_label(getattr(self, "mode", "")),
            "scale": f"{self.m_per_pixel:.4f} м/пикс" if self.m_per_pixel else "не задан",
            "project": self.project_name.get() if hasattr(self, "project_name") and self.project_name.get() else "не задано",
            "city": self.city.get() if hasattr(self, "city") and self.city.get() else "не задан",
            "plan": Path(self.plan_pdf).name if self.plan_pdf else "не загружен",
            "section": Path(self.section_pdf).name if self.section_pdf else "не загружен",
            "scenarios": str(len(self.scenarios)),
            "priority": "стоимость" if hasattr(self, "priority") and self.priority.get() == "cost" else "скорость",
            "hours": f"{self.hours.get()} ч/сут" if hasattr(self, "hours") else "—",
        }
        for key, value in values.items():
            self.property_values[key].configure(text=value)

    def _field(self, parent, row, label, default="", width=45):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=4)
        var = tk.StringVar(value=str(default))
        ttk.Entry(parent, textvariable=var, width=width).grid(row=row, column=1, sticky="ew", padx=6, pady=4)
        return var

    def _scrollable_tab_body(self, frame):
        """Вертикально прокручиваемая область для экранов небольшой высоты."""
        host=ttk.Frame(frame); host.pack(fill="both",expand=True)
        canvas=tk.Canvas(host,bg=UI["panel"],highlightthickness=0)
        scroll=ttk.Scrollbar(host,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left",fill="both",expand=True); scroll.pack(side="right",fill="y")
        body=ttk.Frame(canvas); window=canvas.create_window((0,0),window=body,anchor="nw")
        body.bind("<Configure>",lambda _event:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda event:canvas.itemconfigure(window,width=event.width))
        def wheel(event): canvas.yview_scroll(int(-event.delta/120),"units"); return "break"
        body.bind("<Enter>",lambda _event:canvas.bind_all("<MouseWheel>",wheel))
        body.bind("<Leave>",lambda _event:canvas.unbind_all("<MouseWheel>"))
        return body

    def _build_project_tab(self):
        frame = self._scrollable_tab_body(self.tabs["1. Проект"])
        form = ttk.LabelFrame(frame, text="Карточка объекта")
        form.pack(fill="x", padx=12, pady=12)
        form.columnconfigure(1, weight=1)
        ttk.Button(form, text="Открыть сохранённый проект", command=self.open_project).grid(row=0,column=2,rowspan=2,padx=8,pady=4,sticky="n")
        self.project_name = self._field(form, 0, "Название объекта")
        self.city = self._field(form, 1, "Город")
        self.year = self._field(form, 2, "Год", "2026")
        self.author = self._field(form, 3, "Автор / разработчик ППРк")
        self.email = self._field(form, 4, "E-mail")
        self.pit_bottom = self._field(form, 5, "Отметка низа котлована, м", "0")
        self.parapet = self._field(form, 6, "Отметка верха парапета, м", "45")
        self.organization = self._field(form, 7, "Организация")
        self.project_code = self._field(form, 8, "Шифр проекта")
        self.project_stage = self._field(form, 9, "Стадия", "ППРк")
        self.checked_by = self._field(form, 10, "Проверил")
        self.approved_by = self._field(form, 11, "Утвердил")
        pdfs = ttk.LabelFrame(frame, text="Исходные PDF")
        pdfs.pack(fill="x", padx=12, pady=8)
        self.plan_label = ttk.Label(pdfs, text="План не выбран")
        self.plan_label.grid(row=0, column=1, sticky="w", padx=6, pady=5)
        ttk.Button(pdfs, text="Выбрать план PDF", command=self.choose_plan).grid(row=0, column=0, padx=6, pady=5)
        self.section_label = ttk.Label(pdfs, text="Разрез не выбран")
        self.section_label.grid(row=1, column=1, sticky="w", padx=6, pady=5)
        ttk.Button(pdfs, text="Выбрать разрез PDF", command=self.choose_section).grid(row=1, column=0, padx=6, pady=5)
        ttk.Label(frame, text="Разрез используется для высотной привязки. В первой версии отметки вводятся вручную и проверяются по выбранному PDF.", wraplength=900).pack(anchor="w", padx=18, pady=8)

    def _build_plan_tab(self):
        frame = self.tabs["2. План"]
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", padx=6, pady=5)
        self.distance_var = tk.StringVar(value="10")
        ttk.Label(toolbar, text="Известное расстояние, м:").pack(side="left")
        ttk.Entry(toolbar, textvariable=self.distance_var, width=8).pack(side="left", padx=4)
        ttk.Button(toolbar, text="1. Масштаб: выбрать 2 точки", command=lambda: self.set_mode("calibration")).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Авто: предложить границу", command=self.auto_suggest_boundary).pack(side="left", padx=3)
        viewbar=ttk.Frame(frame); viewbar.pack(fill="x",padx=6,pady=(0,5))
        ttk.Button(viewbar, text="Окно подложки", command=self.start_plan_crop).pack(side="left", padx=3)
        ttk.Button(viewbar, text="Вся страница", command=self.reset_plan_crop).pack(side="left", padx=3)
        ttk.Label(viewbar, text="Фон, %:").pack(side="left", padx=(12,2))
        ttk.Entry(viewbar, textvariable=self.plan_background_intensity, width=5).pack(side="left")
        ttk.Button(viewbar, text="Применить", command=self.apply_plan_background).pack(side="left", padx=3)
        ttk.Button(viewbar, text="−", width=3, command=lambda:self._zoom_plan(1/1.2)).pack(side="left", padx=(12,2))
        ttk.Button(viewbar, text="+", width=3, command=lambda:self._zoom_plan(1.2)).pack(side="left", padx=2)
        ttk.Button(viewbar, text="100%", command=lambda:self._set_plan_zoom(1.0)).pack(side="left", padx=2)
        ttk.Button(viewbar, text="Вписать", command=self._fit_plan).pack(side="left", padx=2)
        actions = ttk.Frame(frame)
        actions.pack(fill="x", padx=6, pady=(0, 5))
        ttk.Button(actions, text="2. Граница площадки", command=lambda: self.set_mode("site")).pack(side="left", padx=3)
        ttk.Button(actions, text="3. Контур здания", command=lambda: self.set_mode("building")).pack(side="left", padx=3)
        ttk.Button(actions, text="4. Точка въезда", command=lambda: self.set_mode("entrance")).pack(side="left", padx=3)
        ttk.Button(actions, text="5. Запретная зона", command=lambda: self.set_mode("restricted")).pack(side="left", padx=3)
        ttk.Button(actions, text="Замкнуть контур", command=self.finish_contour).pack(side="left", padx=3)
        ttk.Button(actions, text="Отменить сегмент", command=self.undo_contour_point).pack(side="left", padx=3)
        ttk.Button(actions, text="Добавить особый груз", command=self._enable_special_loads).pack(side="left", padx=3)
        ttk.Button(actions, text="Очистить разметку", command=self.clear_markup).pack(side="right", padx=3)
        zones = ttk.Frame(frame)
        zones.pack(fill="x", padx=6, pady=(0, 5))
        ttk.Button(zones, text="Нарисовать зону разгрузки", command=self._start_manual_unloading_zone).pack(side="left", padx=3)
        ttk.Button(zones, text="Отменить рисование", command=self._cancel_manual_unloading_zone).pack(side="left", padx=3)
        ttk.Button(zones, text="Выбрать автоматическую зону", command=self._edit_selected_unloading_dialog).pack(side="left", padx=3)
        ttk.Button(zones, text="Нарисовать зону складирования", command=lambda: self.set_mode("storage")).pack(side="left", padx=3)
        ttk.Button(zones, text="Редактировать зоны мышью", command=lambda: self.set_mode("zone_edit")).pack(side="left", padx=3)
        self.no_restricted_confirmed=tk.BooleanVar(value=False)
        ttk.Checkbutton(zones,text="Запретных зон нет (проверено)",variable=self.no_restricted_confirmed).pack(side="left",padx=8)
        ttk.Label(zones, text="Точка подачи — место на здании, куда кран должен доставить груз. Для зон укажите вершины и замкните контур.").pack(side="left", padx=10)
        canvas_frame=ttk.Frame(frame,style="Workspace.TFrame"); canvas_frame.pack(fill="both",expand=True,padx=6,pady=5)
        canvas_frame.rowconfigure(0,weight=1); canvas_frame.columnconfigure(0,weight=1)
        self.canvas = tk.Canvas(canvas_frame, bg=UI["workspace"], cursor="crosshair", highlightthickness=1, highlightbackground=UI["border"])
        plan_x=ttk.Scrollbar(canvas_frame,orient="horizontal",command=self.canvas.xview); plan_y=ttk.Scrollbar(canvas_frame,orient="vertical",command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=plan_x.set,yscrollcommand=plan_y.set)
        self.canvas.grid(row=0,column=0,sticky="nsew"); plan_y.grid(row=0,column=1,sticky="ns"); plan_x.grid(row=1,column=0,sticky="ew")
        zone_panel=ttk.LabelFrame(canvas_frame,text="Опасные зоны")
        zone_panel.grid(row=0,column=2,rowspan=2,sticky="ns",padx=(6,0))
        self.zone_tree=ttk.Treeview(zone_panel,columns=("type","height"),show="tree headings",height=12)
        self.zone_tree.heading("#0",text="Имя"); self.zone_tree.heading("type",text="Тип"); self.zone_tree.heading("height",text="H, м")
        self.zone_tree.column("#0",width=120); self.zone_tree.column("type",width=150); self.zone_tree.column("height",width=55,anchor="e")
        self.zone_tree.pack(fill="both",expand=True,padx=5,pady=5)
        self.zone_tree.bind("<<TreeviewSelect>>",self._on_zone_table_select)
        zone_buttons=ttk.Frame(zone_panel); zone_buttons.pack(fill="x",padx=5,pady=(0,5))
        ttk.Button(zone_buttons,text="Изменить",command=self.edit_selected_restricted_zone).pack(side="left",padx=2)
        ttk.Button(zone_buttons,text="Удалить",command=self.delete_selected_restricted_zone).pack(side="left",padx=2)
        self.canvas.bind("<ButtonPress-1>", self._on_plan_press)
        self.canvas.bind("<B1-Motion>", self._on_plan_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_plan_release)
        self.canvas.bind("<MouseWheel>", self._on_plan_wheel)
        self.canvas.bind("<ButtonPress-2>", lambda e:self.canvas.scan_mark(e.x,e.y))
        self.canvas.bind("<B2-Motion>", lambda e:self.canvas.scan_dragto(e.x,e.y,gain=1))
        self.bind("<Escape>", self._cancel_active_plan_edit)

    def _build_section_tab(self):
        frame = self.tabs["3. Разрез"]
        toolbar = ttk.Frame(frame); toolbar.pack(fill="x", padx=6, pady=5)
        self.section_distance_var = tk.StringVar(value="50")
        ttk.Label(toolbar, text="Высота между двумя точками, м:").pack(side="left")
        ttk.Entry(toolbar, textvariable=self.section_distance_var, width=8).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Выбрать низ и верх на разрезе", command=self.start_section_calibration).pack(side="left", padx=3)
        viewbar=ttk.Frame(frame); viewbar.pack(fill="x",padx=6,pady=(0,5))
        ttk.Button(viewbar, text="Окно подложки", command=self.start_section_crop).pack(side="left", padx=3)
        ttk.Button(viewbar, text="Вся страница", command=self.reset_section_crop).pack(side="left", padx=3)
        ttk.Label(viewbar, text="Фон, %:").pack(side="left", padx=(12,2))
        ttk.Entry(viewbar, textvariable=self.section_background_intensity, width=5).pack(side="left")
        ttk.Button(viewbar, text="Применить", command=self.apply_section_background).pack(side="left", padx=3)
        ttk.Button(viewbar, text="−", width=3, command=lambda:self._zoom_section(1/1.2)).pack(side="left", padx=(12,2))
        ttk.Button(viewbar, text="+", width=3, command=lambda:self._zoom_section(1.2)).pack(side="left", padx=2)
        ttk.Button(viewbar, text="100%", command=lambda:self._set_section_zoom(1.0)).pack(side="left", padx=2)
        ttk.Button(viewbar, text="Вписать", command=self._fit_section).pack(side="left", padx=2)
        tiebar=ttk.Frame(frame); tiebar.pack(fill="x",padx=6,pady=(0,5))
        self.floors=tk.StringVar(value="20"); self.tie_length=tk.StringVar(value="12"); self.tie_angle=tk.StringVar(value="60"); self.tie_ins_possible=tk.BooleanVar(value=True)
        ttk.Label(tiebar,text="Этажей:").pack(side="left"); ttk.Entry(tiebar,textvariable=self.floors,width=5).pack(side="left",padx=(2,8))
        ttk.Checkbutton(tiebar,text="Допускаются пристёжки",variable=self.tie_ins_possible).pack(side="left",padx=4)
        ttk.Label(tiebar,text="Тяга, м:").pack(side="left",padx=(8,2)); ttk.Entry(tiebar,textvariable=self.tie_length,width=5).pack(side="left")
        ttk.Label(tiebar,text="Угол, °:").pack(side="left",padx=(8,2)); ttk.Entry(tiebar,textvariable=self.tie_angle,width=5).pack(side="left")
        ttk.Button(tiebar,text="Контур здания",command=self.start_section_building_contour).pack(side="left",padx=(14,3))
        ttk.Button(tiebar,text="Замкнуть",command=self.finish_section_building_contour).pack(side="left",padx=3)
        ttk.Button(tiebar,text="Отменить точку",command=self.undo_section_contour_point).pack(side="left",padx=3)
        ttk.Button(tiebar,text="Очистить контур",command=self.clear_section_building_contour).pack(side="left",padx=3)
        section_frame=ttk.Frame(frame,style="Workspace.TFrame"); section_frame.pack(fill="both",expand=True,padx=6,pady=5)
        section_frame.rowconfigure(0,weight=1); section_frame.columnconfigure(0,weight=1)
        self.section_canvas = tk.Canvas(section_frame, bg=UI["workspace"], cursor="crosshair", highlightthickness=1, highlightbackground=UI["border"])
        section_x=ttk.Scrollbar(section_frame,orient="horizontal",command=self.section_canvas.xview); section_y=ttk.Scrollbar(section_frame,orient="vertical",command=self.section_canvas.yview)
        self.section_canvas.configure(xscrollcommand=section_x.set,yscrollcommand=section_y.set)
        self.section_canvas.grid(row=0,column=0,sticky="nsew"); section_y.grid(row=0,column=1,sticky="ns"); section_x.grid(row=1,column=0,sticky="ew")
        self.section_canvas.bind("<ButtonPress-1>", self._on_section_press)
        self.section_canvas.bind("<B1-Motion>", self._on_section_drag)
        self.section_canvas.bind("<ButtonRelease-1>", self._on_section_release)
        self.section_canvas.bind("<MouseWheel>", self._on_section_wheel)
        self.section_canvas.bind("<ButtonPress-2>", lambda e:self.section_canvas.scan_mark(e.x,e.y))
        self.section_canvas.bind("<B2-Motion>", lambda e:self.section_canvas.scan_dragto(e.x,e.y,gain=1))

    def _build_loads_tab(self):
        frame = self.tabs["4. Грузы"]
        ttk.Label(
            frame,
            text=("ОСОБЫЕ ГРУЗЫ — НЕОБЯЗАТЕЛЬНО. Стандартный монолитный расчёт уже проверяет "
                  f"{self.standard_case_summary}. Добавляйте строки только для более тяжёлых или нестандартных грузов."),
            wraplength=1000,
        ).pack(anchor="w", padx=10, pady=8)
        columns = ("name", "load", "rigging", "length", "width", "height", "lifts", "active")
        self.load_tree = ttk.Treeview(frame, columns=columns, show="headings", height=16)
        labels = ("Груз", "Масса, кг", "Оснастка, кг", "Длина, м", "Ширина, м", "Высота, м", "Подъёмов", "В проекте")
        for col, label in zip(columns, labels):
            self.load_tree.heading(col, text=label)
            self.load_tree.column(col, width=125 if col == "name" else 90)
        self.load_tree.pack(fill="both", expand=True, padx=10, pady=5)
        for load in self.loads:
            self.load_tree.insert("", "end", values=_load_editor_values(load))
        activation_buttons = ttk.Frame(frame)
        activation_buttons.pack(fill="x", padx=10, pady=(5, 2))
        ttk.Button(
            activation_buttons,
            text="Включить выбранные в проект",
            command=lambda: self.set_selected_loads_active(True),
        ).pack(side="left")
        ttk.Button(
            activation_buttons,
            text="Исключить выбранные из проекта",
            command=lambda: self.set_selected_loads_active(False),
        ).pack(side="left", padx=6)
        edit_buttons = ttk.Frame(frame)
        edit_buttons.pack(fill="x", padx=10, pady=(2, 5))
        ttk.Button(edit_buttons, text="Редактировать выбранный", command=self.edit_load).pack(side="left")
        ttk.Button(edit_buttons, text="Добавить нестандартный груз", command=lambda: self.edit_load(new=True)).pack(side="left", padx=6)
        ttk.Button(edit_buttons, text="Удалить выбранный груз", command=self.delete_load).pack(side="left", padx=6)
        ttk.Checkbutton(
            frame,
            text="Массы грузов и оснастки сверены с проектными документами",
            variable=self.loads_verified,
            command=self._reset_calculation_results,
        ).pack(anchor="w", padx=10, pady=(4, 10))

    def _build_calculation_tab(self):
        frame = self._scrollable_tab_body(self.tabs["5. Расчёт"])
        stage = ttk.LabelFrame(frame, text="ЭТАП 1 — РАСЧЁТ И ВЫБОР РАССТАНОВКИ")
        stage.pack(fill="x", padx=10, pady=(10, 2))
        ttk.Label(
            stage,
            text=("План и разрез → инженерная проверка → до трёх вариантов → "
                  "2/3 расчётных листа. Паспорт ППРк на этом этапе не требуется."),
            wraplength=1050,
        ).pack(anchor="w", padx=8, pady=6)
        ttk.Label(stage, text=f"Стандартный расчётный случай: {self.standard_case_summary}").pack(anchor="w", padx=8, pady=(0, 6))
        ttk.Button(stage, text="Добавить особый груз", command=self._enable_special_loads).pack(anchor="w", padx=8, pady=(0, 6))
        options = ttk.LabelFrame(frame, text="Настройки")
        options.pack(fill="x", padx=10, pady=4)
        self.priority = tk.StringVar(value="balanced")
        ttk.Label(options, text="Что важнее?").grid(row=0, column=0, padx=5, pady=5)
        ttk.Radiobutton(options, text="Баланс", variable=self.priority, value="balanced").grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(options, text="Стоимость / сложность", variable=self.priority, value="cost").grid(row=0, column=2, sticky="w")
        ttk.Radiobutton(options, text="Скорость", variable=self.priority, value="speed").grid(row=0, column=3, sticky="w")
        self.hours = self._field(options, 1, "Рабочих часов в сутки", "24", 10)
        self.utilization = self._field(options, 2, "Коэффициент использования", "0.7", 10)
        self.min_distance = self._field(options, 3, "Минимум от здания, м", "1", 10)
        self.max_distance = self._field(options, 4, "Максимум от здания, м", "25", 10)
        self.screen_possible = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Возможно защитное ограждение на монтажном горизонте", variable=self.screen_possible).grid(row=5, column=1, columnspan=2, sticky="w", pady=4)
        ttk.Label(options, text="?  Положительный ответ не отменяет отдельный проект и повторную проверку опасной зоны.").grid(row=6, column=1, columnspan=2, sticky="w")
        self.commercial_offer = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Есть коммерческое предложение", variable=self.commercial_offer).grid(row=7,column=1,columnspan=2,sticky="w",pady=4)
        self.daily_cost = self._field(options, 8, "Стоимость одного крана в сутки, руб.", "0", 14)
        self.stage1_time_limit = tk.StringVar(value="120")
        ttk.Label(options, text="Лимит расчёта, с").grid(row=9, column=0, padx=5, pady=5, sticky="e")
        ttk.Entry(options, textvariable=self.stage1_time_limit, width=10).grid(row=9, column=1, sticky="w")
        self.research_catalog_mode = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            options,
            text="Исследовательский подбор — без приоритета модели",
            variable=self.research_catalog_mode,
            command=self._reset_calculation_results,
        ).grid(row=10, column=1, columnspan=3, sticky="w", pady=(6, 2))
        ttk.Label(
            options,
            text="Только для научного сравнения; не для коммерческого выпуска.",
            foreground="#C05000",
        ).grid(row=11, column=1, columnspan=3, sticky="w", pady=(0, 5))
        calculation_bar=ttk.Frame(frame); calculation_bar.pack(fill="x",padx=10,pady=8)
        self.stage1_calculate_button = ttk.Button(
            calculation_bar, text="РАССЧИТАТЬ ВАРИАНТЫ", command=self._run_stage1_calculation,
            style="Accent.TButton",
        )
        self.stage1_calculate_button.pack(side="left")
        self.stage1_cancel_button = ttk.Button(
            calculation_bar, text="Отменить", command=self._cancel_stage1_calculation, state="disabled",
        )
        self.stage1_cancel_button.pack(side="left", padx=6)
        self.stability_button = ttk.Button(
            calculation_bar,
            text="ОЦЕНИТЬ ЗАПАС УСТОЙЧИВОСТИ",
            command=self._configure_stability_analysis,
            state="disabled",
        )
        self.stability_button.pack(side="left", padx=6)
        self.stability_cancel_button = ttk.Button(
            calculation_bar, text="Остановить оценку",
            command=self._cancel_stability_analysis, state="disabled",
        )
        self.stability_cancel_button.pack(side="left", padx=3)
        self.calculation_state_var=tk.StringVar(value="Нет актуального расчёта")
        ttk.Label(calculation_bar,textvariable=self.calculation_state_var).pack(side="left",padx=12)
        ttk.Button(calculation_bar,text="Игнорировать предупреждение",command=self.accept_selected_warning).pack(side="right")
        self.stage1_progress_var = tk.StringVar(value="Расчёт не запущен")
        ttk.Label(frame, textvariable=self.stage1_progress_var).pack(anchor="w", padx=12)
        self.stage1_progress_bar = ttk.Progressbar(frame, mode="determinate", maximum=100)
        self.stage1_progress_bar.pack(fill="x", padx=10, pady=(2, 5))
        release_bar = ttk.Frame(frame)
        release_bar.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Label(release_bar, text="Вариант для выпуска:").pack(side="left")
        self.release_variant_combo = ttk.Combobox(
            release_bar,
            textvariable=self.release_variant_var,
            values=(),
            state="readonly",
            width=52,
        )
        self.release_variant_combo.pack(side="left", padx=8)
        self.release_variant_combo.bind("<<ComboboxSelected>>", self._on_release_variant_selected)
        ttk.Button(
            release_bar,
            text="Выбрать вариант и сформировать ППРк",
            command=self._accept_selected_stage1_variant,
        ).pack(side="left", padx=4)
        self.stage1_cards_frame = ttk.Frame(frame)
        self.stage1_cards_frame.pack(fill="x", padx=10, pady=4)
        self.results = tk.Text(frame, height=24, wrap="word", bg=UI["field"], fg=UI["text"], insertbackground=UI["text"], selectbackground=UI["selection"], relief="flat", padx=10, pady=8)
        self.results.pack(fill="both", expand=True, padx=10, pady=8)

    def _build_report_tab(self):
        frame = self.tabs["6. Отчёт"]
        gate_panel = ttk.LabelFrame(frame, text="ЭТАП 2 — ПАСПОРТ ПРОЕКТА И ПОЛНЫЙ ППРк")
        gate_panel.pack(fill="x", padx=6, pady=5)
        self.stage2_gate_var = tk.StringVar(value="MISSING — примите вариант этапа 1")
        ttk.Label(gate_panel, textvariable=self.stage2_gate_var, wraplength=1050).pack(anchor="w", padx=8, pady=6)
        self.release_config = PPRKReleaseConfig()
        self.preview_fingerprint = None
        self._release_refresh_job = None
        self.release_vars = {}
        self.report_selection_var = tk.StringVar(value="Предпросмотр ещё не сформирован")
        self.report_path_var = tk.StringVar()
        self.include_stability_sheet_var = tk.BooleanVar(value=False)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", padx=6, pady=4)
        self.stage2_preview_button = ttk.Button(buttons, text="Предпросмотр", command=self.preview_report_pages, state="disabled")
        self.stage2_preview_button.pack(side="left")
        ttk.Checkbutton(
            buttons,
            text="Включить лист оценки устойчивости",
            variable=self.include_stability_sheet_var,
            command=self._invalidate_release,
        ).pack(side="left", padx=8)
        self.stage2_save_button = ttk.Button(buttons, text="Сохранить проект и PDF", command=self.save_and_report, state="disabled")
        self.stage2_save_button.pack(side="left", padx=4)
        self.stage2_confirm_button = ttk.Button(
            buttons,
            text="Подтвердить маршруты этапа 2",
            command=self._confirm_stage2_logistics,
            state="disabled",
        )
        self.stage2_confirm_button.pack(side="left", padx=4)
        ttk.Label(frame, textvariable=self.report_selection_var).pack(anchor="w", padx=8)
        ttk.Style(self).map("Release.TCombobox", fieldbackground=[("readonly", UI["field"])], foreground=[("readonly", UI["text"])])
        self.release_tabs = ttk.Notebook(frame)
        self.release_tabs.pack(fill="both", expand=True, padx=4)
        panels = {}
        for title in ("Реквизиты", "Согласования", "Разделы", "Приложения", "Комплектность"):
            panels[title] = ttk.Frame(self.release_tabs)
            self.release_tabs.add(panels[title], text=title)
        fields = self._scrollable_tab_body(panels["Реквизиты"])
        fields.columnconfigure(1, weight=1)
        for row, (key, label) in enumerate(RELEASE_FIELDS.items()):
            self.release_vars[key] = self._field(fields, row, label, width=16)
        self.approval_tree = self._release_table(panels["Согласования"],
            ("№", "Организация", "Должность", "ФИО", "Подпись", "Дата", "Роль"), 8,
            (30, 110, 95, 110, 80, 75, 80))
        bar = ttk.Frame(panels["Согласования"])
        bar.pack(fill="x")
        for action, label in (("edit", "Изменить"), ("add", "Добавить"), ("remove", "Удалить"), ("reset", "Очистить все")):
            ttk.Button(bar, text=label, command=lambda a=action: self._edit_approval(a)).pack(side="left")
        self.approval_tree.bind("<Double-1>", lambda _: self._edit_approval("edit"))

        sections = self._scrollable_tab_body(panels["Разделы"])
        sections.columnconfigure(1, weight=1)
        self.release_vars["included_section_ids"] = self._field(sections, 0, "Включить (ID через запятую)", width=16)
        self.release_vars["excluded_section_ids"] = self._field(sections, 1, "Исключить (ID через запятую)", width=16)
        table_frame = ttk.Frame(sections)
        table_frame.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.section_tree = self._release_table(table_frame, ("ID", "Раздел", "Включён", "Причина"), 6,
                                                (145, 210, 65, 340))
        override_frame = ttk.LabelFrame(sections, text="Ручные правки абзацев")
        override_frame.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.override_tree = self._release_table(override_frame, ("ID абзаца", "Версия", "Текст"), 3, (170, 70, 300))
        self._record_buttons(override_frame, "overrides")

        self.external_tree = self._release_table(panels["Приложения"],
            tuple(EXTERNAL_FIELDS.values()), 7, (120, 160, 65, 65, 80, 90, 120, 100, 260, 65))
        self._record_buttons(panels["Приложения"], "external_documents")
        checks = panels["Комплектность"]
        status_bar = ttk.Frame(checks)
        status_bar.pack(anchor="w", pady=3)
        ttk.Label(status_bar, text="Запросить статус").pack(side="left")
        self.release_status_var = tk.StringVar(value=release_status_label(ReleaseStatus.PRELIMINARY))
        ttk.Combobox(status_bar, style="Release.TCombobox", textvariable=self.release_status_var, state="readonly", width=16,
                     values=[release_status_label(s) for s in ReleaseStatus]).pack(side="left", padx=4)
        ttk.Button(status_bar, text="Проверить", command=self._refresh_completeness).pack(side="left")
        ttk.Button(
            status_bar,
            text="Сформировать предварительный комплект",
            command=self._select_preliminary_release,
        ).pack(side="left", padx=4)
        ttk.Button(
            status_bar,
            text="Технические подробности",
            command=self._show_release_technical_details,
        ).pack(side="left", padx=4)
        self.release_summary = ttk.Label(checks, text="Выберите вариант расчёта", wraplength=465)
        self.release_summary.pack(anchor="w", padx=4)
        self.issue_text = tk.Text(checks, wrap="word", height=6, width=40, bg=UI["field"], fg=UI["text"])
        issue_scroll = ttk.Scrollbar(checks, command=self.issue_text.yview)
        self.issue_text.configure(yscrollcommand=issue_scroll.set)
        issue_scroll.pack(side="right", fill="y")
        self.issue_text.pack(fill="both", expand=True)
        ttk.Label(frame, textvariable=self.report_path_var, wraplength=480).pack(anchor="w", padx=6)
        self._load_release_config(self.release_config)
        for var in (*self.release_vars.values(), self.release_status_var, self.release_variant_var):
            var.trace_add("write", self._invalidate_release)

    @staticmethod
    def _release_table(parent, columns, height, widths):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height, selectmode="browse")
        for name, width in zip(columns, widths):
            tree.heading(name, text=name)
            tree.column(name, width=width, stretch=False)
        tree.grid(row=0, column=0, sticky="nsew")
        for orientation, command, row, column, sticky in (
            ("horizontal", tree.xview, 1, 0, "ew"), ("vertical", tree.yview, 0, 1, "ns")
        ):
            scroll = ttk.Scrollbar(frame, orient=orientation, command=command)
            scroll.grid(row=row, column=column, sticky=sticky)
            tree.configure(**{("xscrollcommand" if orientation == "horizontal" else "yscrollcommand"): scroll.set})
        return tree

    def _load_release_config(self, config):
        self.release_config = replace(config, approvals=approval_rows(config.approvals))
        for key, var in self.release_vars.items():
            value = getattr(config, key)
            var.set(", ".join(value) if isinstance(value, list) else "" if value is None else str(value))
        self.release_status_var.set(release_status_label(config.status))
        self._refresh_release_records()

    def _editor_config(self):
        config = edit_release_fields(self.release_config, {key: var.get() for key, var in self.release_vars.items()})
        if config.lifting_equipment_type.strip() != self.release_config.lifting_equipment_type.strip():
            config = replace(config, auto_lifting_equipment_type="")
        return replace(config, status=release_status_from_label(self.release_status_var.get()))

    def _select_preliminary_release(self) -> None:
        self.release_status_var.set(release_status_label(ReleaseStatus.PRELIMINARY))
        self._refresh_completeness()

    def _show_release_technical_details(self) -> None:
        issues = tuple(self.__dict__.get("_last_release_issues", ()))
        parts = [
            f"{item.code}\nПоле: {item.field_id or '—'}\n{item.message}"
            for item in issues
        ]
        exception_details = self.__dict__.get("_last_technical_exception_details", "")
        if exception_details:
            parts.append(f"Последняя внутренняя ошибка\n{exception_details}")
        stage1_details = self.__dict__.get("_last_stage1_technical_details", "")
        if stage1_details:
            parts.append(f"Последняя проверка расчёта\n{stage1_details}")
        text = "\n\n".join(parts) or "Технических замечаний нет."
        messagebox.showinfo("Технические подробности", text, parent=self)

    def _refresh_release_records(self):
        for tree, records in ((self.approval_tree, self.release_config.approvals),
                              (self.override_tree, self.release_config.overrides),
                              (self.external_tree, self.release_config.external_documents)):
            tree.delete(*tree.get_children())
            for index, record in enumerate(records):
                values = []
                for key, value in vars(record).items():
                    if isinstance(value, bool):
                        values.append("да" if value else "нет")
                    elif tree is self.external_tree and key == "verification_status":
                        values.append(external_status_label(value))
                    else:
                        values.append(value or "")
                if tree is self.approval_tree:
                    values.insert(0, index + 1)
                tree.insert("", "end", iid=str(index), values=values)

    def _invalidate_release(self, *_args):
        if "release_tabs" not in self.__dict__:
            return
        self.preview_fingerprint = None
        self.report_selection_var.set("Предпросмотр устарел — сформируйте комплект заново")
        if self._release_refresh_job is not None:
            self.after_cancel(self._release_refresh_job)
        self._release_refresh_job = self.after(250, self._refresh_completeness)

    def _refresh_completeness(self):
        self._release_refresh_job = None
        if self.notebook.select() != str(self.tabs["6. Отчёт"]):
            return
        self.section_tree.delete(*self.section_tree.get_children())
        try:
            inputs = CranePlanApp._current_release_inputs(self)
            view = prepare_accepted_release(inputs, **self._release_stability_kwargs())
            verification = inputs.verification
            self.release_summary.configure(text=(
                f"Запрошен: {release_status_label(view.bundle.requested_status)}  •  "
                f"Доступен: {release_status_label(view.bundle.effective_status)}"
            ))
            for key, title, included, reason in view.sections:
                self.section_tree.insert("", "end", values=(key, title, "да" if included else "нет", reason))
            lines = []
            self._last_release_issues = tuple(view.issues)
            for group, level, message in issue_presentation(
                view.issues, view.bundle.requested_status,
            ):
                lines.append(f"{group} • {level}\n{message}")
            if verification.messages:
                lines.extend(
                    public_diagnostic(message.partition(":")[0], message)
                    for message in verification.messages
                )
            text = "\n\n".join(lines) or "Замечаний нет."
        except (ValueError, OSError) as exc:
            self.release_summary.configure(text=f"Запрошен: {self.release_status_var.get()}  •  Выпуск недоступен")
            text = f"Блокирует • {_public_error(self, exc, 'проверить комплектность')}"
        self.issue_text.configure(state="normal")
        self.issue_text.delete("1.0", "end")
        self.issue_text.insert("1.0", text)
        self.issue_text.configure(state="disabled")

    def _record_buttons(self, panel, field):
        bar = ttk.Frame(panel)
        bar.pack(fill="x")
        for label, action in (("Добавить", "add"), ("Изменить", "edit"), ("Удалить", "remove")):
            ttk.Button(bar, text=label, command=lambda a=action: self._edit_record(field, a)).pack(side="left")

    def _edit_approval(self, action):
        rows = self.release_config.approvals
        selected = self.approval_tree.selection()
        if action == "add":
            index = next((i for i, row in enumerate(rows) if not any(vars(row).values())), None)
            if index is None:
                messagebox.showinfo("Согласования", "Все восемь строк заняты. Выберите строку для изменения.")
                return
        elif action == "reset":
            if not messagebox.askyesno("Согласования", "Очистить все восемь строк?"):
                return
            index = None
        elif selected:
            index = int(selected[0])
        else:
            return
        if action in ("edit", "add"):
            values = self._record_dialog("Согласование", APPROVAL_FIELDS, rows[index])
            if values is None:
                return
            rows[index] = ApprovalSlot(**values)
        else:
            self.release_config.approvals = approval_rows(rows, action, index)
        self._refresh_release_records()
        self._invalidate_release()

    def _edit_record(self, field, action):
        external = field == "external_documents"
        tree = self.external_tree if external else self.override_tree
        records = getattr(self.release_config, field)
        selected = tree.selection()
        if not selected and action != "add":
            return
        index = len(records) if action == "add" else int(selected[0])
        if action == "remove":
            del records[index]
        else:
            if action == "add":
                record = ExternalDocument("", "") if external else TemplateOverride("", "", "")
            else:
                record = records[index]
            values = self._record_dialog("Внешний документ" if external else "Правка абзаца",
                                         EXTERNAL_FIELDS if external else OVERRIDE_FIELDS, record)
            if values is None:
                return
            result = type(record)(**values)
            if action == "add":
                records.append(result)
            else:
                records[index] = result
        self._refresh_release_records()
        self._invalidate_release()

    def _record_dialog(self, title, labels, record):
        paragraphs = {}
        if isinstance(record, TemplateOverride):
            try:
                paragraphs = {p.paragraph_id: p for section in load_template_catalog() for p in section.paragraphs}
            except ValueError as exc:
                messagebox.showwarning(title, _public_error(self, exc, "проверить каталог шаблонов"))
                return None
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self)
        dialog.grab_set()
        dialog.columnconfigure(1, weight=1)
        variables = {}
        confirmed_digest = getattr(record, "verified_sha256", "")
        result = []
        for row, (key, label) in enumerate(labels.items()):
            ttk.Label(dialog, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=3)
            value = getattr(record, key)
            if isinstance(value, bool):
                var = tk.BooleanVar(dialog, value=value)
                widget = ttk.Checkbutton(dialog, variable=var)
            elif key == "replacement_text":
                widget = tk.Text(dialog, height=7, width=45, wrap="word")
                widget.insert("1.0", value)
                var = None
                replacement = widget
            else:
                var = tk.StringVar(dialog, value="" if value is None else str(value))
                if key == "paragraph_id":
                    widget = ttk.Combobox(dialog, textvariable=var, values=tuple(paragraphs), width=37)
                    def select_paragraph(_event):
                        paragraph = paragraphs[variables["paragraph_id"].get()]
                        variables["base_version"].set(paragraph.version)
                        replacement.delete("1.0", "end")
                        replacement.insert("1.0", paragraph.text)
                    widget.bind("<<ComboboxSelected>>", select_paragraph)
                elif key == "verification_status":
                    var.set(external_status_label(value))
                    widget = ttk.Combobox(
                        dialog, style="Release.TCombobox", textvariable=var,
                        values=(external_status_label("UNVERIFIED"), external_status_label("VERIFIED")),
                        state="readonly",
                    )
                    def confirm_revision(_event):
                        nonlocal confirmed_digest
                        confirmed_digest = ""
                        if external_status_from_label(variables["verification_status"].get()) == "VERIFIED":
                            try:
                                selected = replace(record, present=variables["present"].get(),
                                                   attachment_path=variables["attachment_path"].get())
                                confirmed_digest = verify_external_revision(selected).verified_sha256
                            except ValueError as exc:
                                variables["verification_status"].set(external_status_label("UNVERIFIED"))
                                messagebox.showwarning(title, _public_error(self, exc, "сохранить запись"), parent=dialog)
                    widget.bind("<<ComboboxSelected>>", confirm_revision)
                else:
                    widget = ttk.Entry(dialog, textvariable=var, width=37)
            widget.grid(row=row, column=1, sticky="ew", padx=6, pady=3)
            variables[key] = var
            if key == "attachment_path":
                def choose_pdf():
                    path = filedialog.askopenfilename(parent=dialog, filetypes=[("PDF", "*.pdf")])
                    if path:
                        variables["attachment_path"].set(path)
                        variables["present"].set(True)
                var.trace_add("write", lambda *_: variables["verification_status"].set(external_status_label("UNVERIFIED")))
                ttk.Button(dialog, text="PDF…", command=choose_pdf).grid(row=row, column=2)
        def apply():
            values = {k: var.get() if var is not None else replacement.get("1.0", "end-1c")
                      for k, var in variables.items()}
            if "verification_status" in values:
                values["verification_status"] = external_status_from_label(values["verification_status"])
            if "appendix_order" in values:
                values["verified_sha256"] = confirmed_digest if values["verification_status"] == "VERIFIED" else ""
                if values["verification_status"] == "VERIFIED" and (
                    not values["verified_sha256"] or values["verified_sha256"] != source_digest(values["attachment_path"])
                ):
                    variables["verification_status"].set("UNVERIFIED")
                    messagebox.showwarning(title, "PDF изменился. Подтвердите проверку текущей ревизии.", parent=dialog)
                    return
                try:
                    values["appendix_order"] = int(values["appendix_order"]) if values["appendix_order"].strip() else None
                except ValueError:
                    messagebox.showwarning(title, "Укажите целое число для порядка приложения.", parent=dialog)
                    return
                if not values["document_id"].strip() or not values["title"].strip():
                    messagebox.showwarning(title, "Заполните ID и название документа.", parent=dialog)
                    return
            result.append(values)
            dialog.destroy()
        ttk.Button(dialog, text="Сохранить", command=apply).grid(row=len(labels), column=1, sticky="e", pady=5)
        self.wait_window(dialog)
        return result[0] if result else None

    def _current_release_inputs(self):
        project = self._project()
        if "release_vars" in self.__dict__:
            project.pprk_release = self._editor_config()
        accepted_sha256 = self.__dict__.get("accepted_stage1_sha256", "")
        accepted_project_dir = self.__dict__.get("_stage1_project_dir")
        if (
            self.__dict__.get("workflow_stage") is WorkflowStage.PPRK
            and accepted_sha256
            and accepted_project_dir is not None
        ):
            resolved = resolve_accepted_release_inputs(
                accepted_project_dir, project, self._stage1_catalog(),
            )
            intended_variant = self.__dict__.get("_accepted_stage1_variant_id", "")
            if intended_variant and resolved.variant_id != intended_variant:
                raise ValueError(
                    "Принятый вариант изменён в другом окне КранПлан. "
                    "Откройте проект заново и повторите выпуск."
                )
            return resolved

        index = self._selected_release_index()
        if index is None or index >= len(self.scenarios):
            raise ValueError("Выполните расчёт и выберите вариант для выпуска.")
        require_selected_protocol(index, self.scenario_verifications[index])
        accepted_current = (
            self.__dict__.get("workflow_stage") is WorkflowStage.PPRK
            and bool(accepted_sha256)
            and engineering_input_sha256(project)
            == accepted_sha256
        )
        if not accepted_current and not self._calculation_is_current(project):
            raise ValueError("Данные изменились после расчёта. Выполните расчёт повторно.")
        return AcceptedReleaseInputs(
            project,
            self.scenarios[index],
            self.scenario_verifications[index],
            index,
            self.__dict__.get("_accepted_stage1_variant_id", str(index)),
            accepted_sha256 or engineering_input_sha256(project),
        )

    def _current_stability_protocol(self):
        protocol = self.__dict__.get("_stability_protocol")
        variant_id = self.__dict__.get("_accepted_stage1_variant_id", "")
        stage1_sha256 = self.__dict__.get("accepted_stage1_sha256", "")
        if protocol is None or not variant_id or not stage1_sha256:
            return None
        from .stability.reporting import select_current_stability_result

        result = select_current_stability_result(
            protocol, variant_id, stage1_sha256=stage1_sha256,
        )
        return protocol if result is not None else None

    def _persist_current_stability_protocol(self, folder: Path) -> None:
        protocol = self._current_stability_protocol()
        if protocol is None:
            return
        target = Path(folder) / "reports" / "stability_analysis.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        write_stability_protocol(
            target, protocol.settings, protocol.results, protocol.metadata,
        )

    def _release_stability_kwargs(self) -> dict[str, object]:
        include = (
            self.include_stability_sheet_var.get()
            if "include_stability_sheet_var" in self.__dict__ else False
        )
        protocol = self._current_stability_protocol()
        variant_id = self.__dict__.get("_accepted_stage1_variant_id", "")
        if not include or protocol is None:
            return {}
        return {
            "stability_protocol": protocol,
            "stability_variant_id": variant_id,
        }

    def _current_release_fingerprint(self):
        return release_fingerprint(*self._current_release_inputs())

    def _watch_preview_sources(self, fingerprint):
        if self.preview_fingerprint != fingerprint:
            return
        try:
            current = self._current_release_fingerprint()
        except (OSError, ValueError):
            current = None
        if current != fingerprint:
            self._invalidate_release()
        else:
            self.after(1500, lambda: self._watch_preview_sources(fingerprint))


    def save_project_draft(self):
        """Persist the editable project independently of calculation/PPRk release gates."""
        accepted_project_dir = self.__dict__.get("_stage1_project_dir")
        if accepted_project_dir is None:
            return self._save_project_draft_locked()
        opened_folder = self.__dict__.get("_current_project_folder")
        guarded_folders = [Path(accepted_project_dir)]
        if opened_folder is not None:
            guarded_folders.append(Path(opened_folder))
        try:
            with stage1_project_guards(*guarded_folders):
                return self._save_project_draft_locked()
        except (OSError, ValueError) as exc:
            if "tk" in self.__dict__:
                messagebox.showwarning(
                    "Проект не сохранён",
                    _public_error(self, exc, "сохранить проект"),
                )
                return None
            raise

    def _save_project_draft_locked(self):
        try:
            project = self._project(require_geometry=False)
            if "release_vars" in self.__dict__:
                project.pprk_release = self._editor_config()
            folder = self.__dict__.get("_current_project_folder")
            if folder is None:
                if project.name.strip() or project.city.strip():
                    folder = create_project_folder(self.project_root, project)
                else:
                    folder = Path(self.project_root) / f"Черновик {datetime.now():%Y-%m-%d %H-%M-%S}"
                    for child in ("sources", "revisions", "reports"):
                        (folder / child).mkdir(parents=True, exist_ok=True)
                self._current_project_folder = Path(folder)

            accepted_project_dir = self.__dict__.get("_stage1_project_dir")
            if project.workflow_stage is WorkflowStage.PPRK and project.accepted_stage1_sha256:
                if accepted_project_dir is None:
                    raise ValueError("Не найдена папка принятого расчёта; проект не сохранён неполным")
                source_calculation = Path(accepted_project_dir) / "calculation"
                if not (source_calculation / "accepted-package.json").is_file():
                    raise ValueError("Не найден защищённый пакет принятого расчёта")
                accepted_package = load_project_calculation_package(accepted_project_dir)
                accepted_package_sha256 = accepted_package.envelope.get(
                    "engineering_input_sha256", "",
                )
                if accepted_package_sha256 != project.accepted_stage1_sha256:
                    raise ValueError(
                        "Принятый расчёт изменён в другом окне КранПлан. "
                        "Откройте проект заново перед сохранением черновика."
                    )
                intended_variant = self.__dict__.get("_accepted_stage1_variant_id", "")
                if intended_variant and accepted_package.selected_id != intended_variant:
                    raise ValueError(
                        "Принятый вариант изменён в другом окне КранПлан. "
                        "Откройте проект заново перед сохранением черновика."
                    )
                target_calculation = Path(folder) / "calculation"
                if source_calculation.resolve() != target_calculation.resolve():
                    target_package_path = target_calculation / "accepted-package.json"
                    if target_package_path.is_file():
                        target_package = load_project_calculation_package(folder)
                        source_identity = _accepted_package_identity(accepted_package)
                        target_identity = _accepted_package_identity(target_package)
                        if target_identity != source_identity:
                            raise ValueError(
                                "В папке черновика уже принят другой вариант. "
                                "Откройте этот проект заново перед сохранением."
                            )
                    shutil.copytree(source_calculation, target_calculation, dirs_exist_ok=True)

            self._persist_current_stability_protocol(Path(folder))

            scenarios = [item.to_dict() for item in self.__dict__.get("scenarios", ())]
            verifications = [item.to_dict() for item in self.__dict__.get("scenario_verifications", ())]
            selected = self.__dict__.get("selected_release_index")
            if selected is not None and not 0 <= selected < len(scenarios):
                selected = None
            target = save_project(
                folder,
                project,
                scenarios,
                selected_scenario_index=selected,
                scenario_verifications=verifications,
            )
            if "release_config" in self.__dict__:
                self.release_config = project.pprk_release
            self.status.set(f"Черновик проекта сохранён: {target}")
            if "tk" in self.__dict__:
                messagebox.showinfo("Проект сохранён", f"Черновик сохранён:\n{target}")
            return target
        except (OSError, ValueError) as exc:
            if "tk" in self.__dict__:
                messagebox.showwarning("Проект не сохранён", _public_error(self, exc, "сохранить проект"))
                return None
            raise

    def _resolve_stage1_project_dir(self, opened_folder: Path, project: ProjectInput) -> Path:
        """Locate a matching protected package when an older draft split it from project.json."""
        opened_folder = Path(opened_folder)
        direct = opened_folder / "calculation" / "accepted-package.json"
        if direct.is_file() or not (
            project.workflow_stage is WorkflowStage.PPRK and project.accepted_stage1_sha256
        ):
            return opened_folder
        for package_path in Path(self.project_root).glob("*/calculation/accepted-package.json"):
            try:
                package = load_project_calculation_package(package_path.parent.parent)
            except (OSError, ValueError, TypeError):
                continue
            if package.envelope.get("engineering_input_sha256") == project.accepted_stage1_sha256:
                return package_path.parent.parent
        return opened_folder

    def open_project(self):
        path=filedialog.askopenfilename(title="Открыть проект КранПлан",filetypes=[("Проект КранПлан","project.json"),("JSON","*.json")])
        if not path: return
        project_guard = stage1_project_guard(Path(path).parent)
        guard_entered = False
        try:
            project_guard.__enter__()
            guard_entered = True
            project=load_project(path)
            opened_folder = Path(path).parent
            resolved_stage1_folder = self._resolve_stage1_project_dir(opened_folder, project)
            if resolved_stage1_folder.resolve(strict=False) != opened_folder.resolve(strict=False):
                project_guard.__exit__(None, None, None)
                guard_entered = False
                project_guard = stage1_project_guards(opened_folder, resolved_stage1_folder)
                project_guard.__enter__()
                guard_entered = True
                project = load_project(path)
                confirmed_stage1_folder = self._resolve_stage1_project_dir(opened_folder, project)
                if confirmed_stage1_folder.resolve(strict=False) != resolved_stage1_folder.resolve(strict=False):
                    raise ValueError("Папка принятого расчёта изменилась. Откройте проект повторно.")
            previous_mode = self.mode
            self._manual_unloading_snapshot = None
            self._manual_unloading_draft_points = []
            if previous_mode == "unloading":
                self.mode = "calibration"
            if "canvas" in self.__dict__:
                self.canvas.delete("draw_unloading_draft")
            self._current_project_folder = opened_folder
            self._stage1_run = None
            self._stage1_project_dir = resolved_stage1_folder
            self._stage1_restored_settings = None
            self._load_release_config(project.pprk_release)
            for var,value in (
                (self.project_name,project.name),(self.city,project.city),(self.year,project.year),(self.author,project.author),(self.email,project.email),
                (self.pit_bottom,project.pit_bottom_m),(self.parapet,project.parapet_m),(self.organization,project.organization),(self.project_code,project.project_code),
                (self.project_stage,project.project_stage),(self.checked_by,project.checked_by),(self.approved_by,project.approved_by),(self.hours,project.hours_per_day),
                (self.utilization,project.utilization),(self.min_distance,project.site.min_crane_to_building_m),(self.max_distance,project.site.max_crane_to_building_m),
                (self.daily_cost,project.commercial_offer_daily_cost),
                (self.floors,project.floors),(self.tie_length,project.tie_length_m),(self.tie_angle,project.tie_angle_deg),
            ): var.set(str(value))
            self.priority.set(project.priority); self.screen_possible.set(project.protective_screen_possible); self.commercial_offer.set(project.commercial_offer_present); self.tie_ins_possible.set(project.tie_ins_possible); self.loads_verified.set(project.loads_verified)
            self.site_points=list(project.site.boundary); self.building_points=list(project.site.building); self.restricted_zones=list(project.site.restricted_zones)
            self.logistics_zones=deepcopy(project.site.logistics_zones)
            self.unloading_points=list(project.site.unloading_zone); self.storage_zones=[list(z) for z in project.site.storage_zones]; self.work_points=list(project.work_points)
            self.site_entrances=list(project.site.entrances)
            self.unloading_proposals=list(project.site.unloading_proposals)
            self.selected_unloading_proposal_id=(
                project.site.unloading_selection.selected_proposal_ids[0]
                if project.site.unloading_selection.selected_proposal_ids else None
            )
            self.unloading_mode=project.site.unloading_mode
            self._restore_workflow_project_state(project)
            self.current_zone_points=[]; self.current_storage_points=[]; self.closed_contours={"site","building"}
            if self.unloading_points: self.closed_contours.add("unloading")
            self.m_per_pixel=project.plan_m_per_pixel or None; self.origin_px=(project.plan_origin_x_px,project.plan_origin_y_px) if self.m_per_pixel else None
            self.section_m_per_pixel=project.section_m_per_pixel or None
            self.section_origin_px=(project.section_origin_x_px,project.section_origin_y_px) if self.section_m_per_pixel else None
            self.section_axis=(project.section_axis_dx,project.section_axis_dy)
            self.section_building_points=list(project.section_building_contour); self.section_contour_closed=bool(self.section_building_points)
            self._normalize_section_building_reference()
            self.plan_crop_box=normalize_crop_box(project.plan_crop_box); self.section_crop_box=normalize_crop_box(project.section_crop_box)
            self.plan_background_intensity.set(str(round(project.plan_background_intensity*100)))
            self.section_background_intensity.set(str(round(project.section_background_intensity*100)))
            self.plan_pdf=project.source_plan_pdf if project.source_plan_pdf and Path(project.source_plan_pdf).is_file() else ""
            self.section_pdf=project.source_section_pdf if project.source_section_pdf and Path(project.source_section_pdf).is_file() else ""
            self.load_tree.delete(*self.load_tree.get_children())
            for load in project.loads: self.load_tree.insert("","end",values=_load_editor_values(load))
            self.no_restricted_confirmed.set(project.restricted_zones_confirmed)
            self.warning_acceptances=list(project.warning_acceptances)
            self._refresh_zone_table()
            if self.plan_pdf:
                self.plan_label.config(text=Path(self.plan_pdf).name); self._show_plan(); self._redraw_loaded_markup()
            else: self.plan_label.config(text="Исходный план не найден; выберите PDF повторно")
            if self.section_pdf:
                self.section_label.config(text=Path(self.section_pdf).name); self._show_section(); self._redraw_section_calibration()
            else: self.section_label.config(text="Исходный разрез не найден; выберите PDF повторно")
            self._reset_calculation_results(); self.report_page_order=None; self.report_excluded_pages.clear()
            self._restore_stage1_settings(self._stage1_project_dir)
            if project.workflow_stage is WorkflowStage.PPRK and project.accepted_stage1_sha256:
                self._restore_accepted_release_inputs(project)
            self._refresh_stage2_gate()
            self.status.set(f"Проект открыт: {Path(path).parent}")
        except Exception as exc:
            messagebox.showerror("Проект не открыт", _public_error(self, exc, "открыть проект"))
        finally:
            if guard_entered:
                project_guard.__exit__(None, None, None)

    def _world_to_canvas(self, point):
        px=self.origin_px[0]+point[0]/self.m_per_pixel; py=self.origin_px[1]-point[1]/self.m_per_pixel
        return px*self.image_scale,py*self.image_scale

    def _redraw_loaded_markup(self):
        self.canvas.delete("logistics")
        for px,py in self.calibration_points:
            x,y=px*self.image_scale,py*self.image_scale
            self.canvas.create_oval(x-4,y-4,x+4,y+4,fill="#ff8800",tags="markup")
        if not self.origin_px or not self.m_per_pixel: return
        active_unloading_draft = self.__dict__.get("_manual_unloading_snapshot") is not None
        draft_points = list(self.__dict__.get("_manual_unloading_draft_points", ()))
        storage_draft_points = list(self.__dict__.get("current_storage_points", ()))
        self.contour_pixels={"site":[],"building":[],"restricted":[],"unloading":[],"storage":[]}
        def draw_polygon(points,color,tag):
            if not points: return
            pixels=[self._world_to_canvas(p) for p in points]; coords=[v for p in pixels for v in p]
            self.canvas.create_polygon(*coords,outline=color,fill="",width=2,tags=("markup",tag)); return pixels
        self.contour_pixels["site"]=draw_polygon(self.site_points,DRAW_COLORS["site"],"draw_site") or []
        self.contour_pixels["building"]=draw_polygon(self.building_points,DRAW_COLORS["building"],"draw_building") or []
        if not self.__dict__.get("logistics_zones"):
            saved_pixels = draw_polygon(
                self.unloading_points, DRAW_COLORS["unloading"], "draw_unloading",
            ) or []
            if not active_unloading_draft:
                self.contour_pixels["unloading"] = saved_pixels
        for index, entrance in enumerate(self.__dict__.get("site_entrances", ()), 1):
            x, y = self._world_to_canvas(entrance.point)
            self.canvas.create_oval(
                x - 5, y - 5, x + 5, y + 5,
                fill=DRAW_COLORS["entrance"], outline="#ffffff", tags="markup",
            )
            self.canvas.create_text(
                x + 8, y - 8, text=f"В{index}", anchor="w",
                fill=DRAW_COLORS["entrance"], tags="markup",
            )
        selected = next(
            (
                item for item in self.__dict__.get("unloading_proposals", ())
                if item.id == self.__dict__.get("selected_unloading_proposal_id")
            ),
            None,
        )
        if selected is not None:
            draw_polygon(selected.vehicle_polygon, DRAW_COLORS["unloading_proposal"], "draw_vehicle")
            if selected.access_corridor:
                draw_polygon(selected.access_corridor, DRAW_COLORS["entrance"], "draw_access")
        for i,zone in enumerate(self.restricted_zones): self._draw_restricted_zone(zone,i)
        if not self.__dict__.get("logistics_zones"):
            for i,zone in enumerate(self.storage_zones): draw_polygon(zone,DRAW_COLORS["storage"],f"draw_storage_{i}")
        for zone, preview in self._visible_logistics_zones():
            self._draw_logistics_zone(
                zone, preview=preview,
                selected=(not preview and zone.id == self.__dict__.get("selected_logistics_zone_id")),
            )
        if active_unloading_draft:
            self.canvas.delete("draw_unloading_draft")
            pixels = [self._world_to_canvas(point) for point in draft_points]
            self.contour_pixels["unloading"] = pixels
            for index, (x, y) in enumerate(pixels):
                if index:
                    self.canvas.create_line(
                        *pixels[index - 1], x, y,
                        fill=DRAW_COLORS["unloading"], width=2,
                        tags=("markup", "draw_unloading_draft"),
                    )
                self.canvas.create_oval(
                    x - 3, y - 3, x + 3, y + 3,
                    fill=DRAW_COLORS["unloading"],
                    outline=DRAW_COLORS["unloading"],
                    tags=("markup", "draw_unloading_draft"),
                )
        if storage_draft_points:
            self.canvas.delete("draw_storage_draft")
            pixels = [self._world_to_canvas(point) for point in storage_draft_points]
            self.contour_pixels["storage"] = pixels
            for index, (x, y) in enumerate(pixels):
                if index:
                    self.canvas.create_line(
                        *pixels[index - 1], x, y,
                        fill=DRAW_COLORS["storage"], width=2,
                        tags=("markup", "draw_storage_draft"),
                    )
                self.canvas.create_oval(
                    x - 3, y - 3, x + 3, y + 3,
                    fill=DRAW_COLORS["storage"],
                    outline=DRAW_COLORS["storage"],
                    tags=("markup", "draw_storage_draft"),
                )
        for i,wp in enumerate(self.work_points,1):
            x,y=self._world_to_canvas(wp.point); self.canvas.create_oval(x-4,y-4,x+4,y+4,fill=DRAW_COLORS["workpoint"],tags="markup"); self.canvas.create_text(x+7,y-7,text=str(i),anchor="w",fill=DRAW_COLORS["workpoint"],tags="markup")
        self._draw_selected_sozr()
        self.canvas.tag_raise("markup")

    def _on_release_variant_selected(self,_event=None) -> None:
        if self._selected_stage1_variant_id() is not None:
            if "canvas" in self.__dict__ and self.origin_px and self.m_per_pixel:
                self._redraw_loaded_markup()
            return
        self._selected_release_index()
        self._draw_selected_sozr()
        if "canvas" in self.__dict__ and self.origin_px and self.m_per_pixel:
            self._redraw_loaded_markup()

    def _draw_selected_sozr(self) -> None:
        if "canvas" not in self.__dict__:
            return
        self.canvas.delete("sozr")
        index=self._selected_release_index()
        if index is None or index>=len(self.scenarios) or not self.origin_px or not self.m_per_pixel:
            return
        primitives=[]
        for placement in self.scenarios[index].placements:
            if placement.sozr_plan is not None:
                primitives.extend(build_sozr_canvas_primitives(placement.sozr_plan,self._world_to_canvas))
        draw_sozr_canvas(self.canvas,primitives)

    def _draw_restricted_zone(self, zone: RestrictedZone, index: int) -> None:
        if not zone.polygon or not self.origin_px or not self.m_per_pixel:
            return
        pixels=[self._world_to_canvas(point) for point in zone.polygon]
        coords=[value for point in pixels for value in point]
        selected=zone.id==self.selected_restricted_zone_id
        color="#ff9d2e" if zone.kind is RestrictedZoneKind.HEIGHT_OBSTACLE else DRAW_COLORS["restricted"]
        stipple={
            RestrictedZoneKind.FULL_EXCLUSION:"",
            RestrictedZoneKind.LOAD_PROHIBITED:"gray25",
            RestrictedZoneKind.HEIGHT_OBSTACLE:"gray50",
        }[zone.kind]
        fill=color
        tag=f"draw_restricted_{index}"
        self.canvas.create_polygon(
            *coords,outline=color,fill=fill,stipple=stipple,width=4 if selected else 2,
            tags=("markup",tag,f"restricted_zone_{zone.id}"),
        )
        cx=sum(point[0] for point in pixels)/len(pixels); cy=sum(point[1] for point in pixels)/len(pixels)
        label=zone.name
        label+=f"\nH={zone.height_m:g} м"
        self.canvas.create_text(cx,cy,text=label,fill=color,justify="center",tags=("markup",tag))

    def _visible_logistics_zones(self):
        accepted = list(self.__dict__.get("logistics_zones", ()))
        result = [(zone, False) for zone in accepted]
        accepted_variants = {zone.stage1_variant_id for zone in accepted}
        run = self.__dict__.get("_stage1_run")
        selected_id = self._selected_stage1_variant_id() if run is not None else None
        if run is not None and selected_id not in accepted_variants:
            selected = next(
                (item for item in run.variants if item.candidate_id == selected_id), None,
            )
            if selected is not None:
                result.extend(
                    (zone, True)
                    for zone in selected.candidate.suggested_logistics_zones
                )
        return result

    def _draw_logistics_zone(self, zone, *, preview, selected):
        if not zone.polygon or not self.origin_px or not self.m_per_pixel:
            return
        primitives = build_logistics_zone_canvas_primitives(
            zone, self._world_to_canvas, preview=preview, selected=selected,
        )
        draw_logistics_zone_canvas(
            self.canvas, primitives,
            f"logistics_{'preview' if preview else 'accepted'}_{zone.id}",
        )

    def _hit_test_logistics_zone(self, canvas_point):
        candidates = []
        for index, (zone, _preview) in enumerate(self._visible_logistics_zones()):
            pixels = [self._world_to_canvas(point) for point in zone.polygon]
            if len(pixels) < 3:
                continue
            boundary_distance = min(
                distance_point_to_segment(
                    canvas_point, pixels[edge], pixels[(edge + 1) % len(pixels)],
                )
                for edge in range(len(pixels))
            )
            if point_in_polygon(canvas_point, pixels) or boundary_distance <= 8.0:
                candidates.append((boundary_distance, -index, zone.id))
        return min(candidates)[2] if candidates else None

    def _zone_edit_scenario(self):
        scenarios = self.__dict__.get("scenarios", ())
        index = self.__dict__.get("selected_release_index")
        if self.__dict__.get("_accepted_stage1_variant_id"):
            if index is not None and 0 <= index < len(scenarios):
                return scenarios[index]
            if scenarios:
                return scenarios[0]
        run = self.__dict__.get("_stage1_run")
        selected_id = self._selected_stage1_variant_id() if run is not None else None
        if run is not None:
            selected = next(
                (item for item in run.variants if item.candidate_id == selected_id), None,
            )
            if selected is not None:
                return selected.candidate
        if index is not None and 0 <= index < len(scenarios):
            return scenarios[index]
        return scenarios[0] if scenarios else None

    def _canvas_world(self, canvas_point):
        point_px = (
            canvas_point[0] / self.image_scale,
            canvas_point[1] / self.image_scale,
        )
        return pixel_to_world(point_px, self.origin_px, self.m_per_pixel)

    def _zone_edit_press(self, canvas_point):
        identity = self._hit_test_logistics_zone(canvas_point)
        accepted = {
            zone.id: zone for zone in self.__dict__.get("logistics_zones", ())
        }
        if identity not in accepted:
            self.selected_logistics_zone_id = None
            self._cancel_zone_edit()
            return False
        self.selected_logistics_zone_id = identity
        zone = accepted[identity]
        frame = editing_frame(zone)
        handles = [self._world_to_canvas(point) for point in frame.corners]
        center = self._world_to_canvas(frame.center)
        if distance(center, canvas_point) <= 8.0:
            self._zone_drag_handle = "center"
        else:
            corner = next(
                (index for index, point in enumerate(handles)
                 if distance(point, canvas_point) <= 8.0),
                None,
            )
            self._zone_drag_handle = corner if corner is not None else "center"
        self._zone_drag_start_world = self._canvas_world(canvas_point)
        self._zone_drag_original = list(zone.polygon)
        self._zone_drag_preview = list(zone.polygon)
        self._zone_drag_validation = None
        self.canvas.delete("zone_edit_preview")
        self._redraw_loaded_markup()
        return True

    def _zone_edit_drag(self, canvas_point):
        if self._zone_drag_handle is None or self._zone_drag_original is None:
            return False
        zone = next(
            (item for item in self.logistics_zones
             if item.id == self.selected_logistics_zone_id),
            None,
        )
        scenario = self._zone_edit_scenario()
        if zone is None or scenario is None:
            return False
        target = self._canvas_world(canvas_point)
        if self._zone_drag_handle == "center":
            start = self._zone_drag_start_world
            polygon = translate_polygon(
                self._zone_drag_original,
                (target[0] - start[0], target[1] - start[1]),
            )
        else:
            original = replace(zone, polygon=list(self._zone_drag_original))
            try:
                polygon = resize_zone_from_corner(
                    original, int(self._zone_drag_handle), target,
                )
            except ValueError:
                return False
        validation = validate_zone_edit(
            self._project(require_geometry=False), zone, polygon, scenario,
        )
        self._zone_drag_preview = polygon
        self._zone_drag_validation = validation
        preview = replace(zone, polygon=polygon)
        primitives = build_logistics_zone_canvas_primitives(
            preview, self._world_to_canvas, selected=True,
        )
        if validation.hard_errors:
            primitives = [replace(item, color="#ef5350") for item in primitives]
        elif validation.warnings:
            primitives = [replace(item, color="#ffb74d") for item in primitives]
        draw_logistics_zone_canvas(self.canvas, primitives, "zone_edit_preview")
        return True

    def _sync_logistics_legacy_state(self):
        unloading = next(
            (zone for zone in self.logistics_zones if zone.kind.value == "UNLOADING"),
            None,
        )
        self.unloading_points = list(unloading.polygon) if unloading is not None else []
        self.storage_zones = [
            list(zone.polygon) for zone in self.logistics_zones
            if zone.kind.value == "STORAGE"
        ]

    def _zone_edit_release(self):
        if self._zone_drag_handle is None:
            return False
        zone = next(
            (item for item in self.logistics_zones
             if item.id == self.selected_logistics_zone_id),
            None,
        )
        validation = self._zone_drag_validation
        polygon = self._zone_drag_preview
        if zone is None or validation is None or polygon is None:
            self._cancel_zone_edit()
            return False
        if validation.hard_errors:
            self.status.set("Зона не изменена: недопустимое положение или размер.")
            self._cancel_zone_edit()
            self._redraw_loaded_markup()
            return False
        old_center = editing_frame(zone).center
        new_center = editing_frame(replace(zone, polygon=polygon)).center
        zone.polygon = list(polygon)
        if zone.vehicle_polygon:
            zone.vehicle_polygon = translate_polygon(
                zone.vehicle_polygon,
                (new_center[0] - old_center[0], new_center[1] - old_center[1]),
            )
        zone.origin = LogisticsZoneOrigin.USER_ADJUSTED
        zone.warnings = list(validation.warnings)
        zone.state = (
            LogisticsZoneState.WARNING if validation.warnings
            else LogisticsZoneState.VALID
        )
        self._sync_logistics_legacy_state()
        self._mark_logistics_changed()
        self.status.set(
            "Зона изменена с предупреждением." if validation.warnings
            else "Положение и размер зоны сохранены."
        )
        self._cancel_zone_edit()
        self._redraw_loaded_markup()
        return True

    def _cancel_zone_edit(self, _event=None):
        if "canvas" in self.__dict__:
            self.canvas.delete("zone_edit_preview")
        self._zone_drag_handle = None
        self._zone_drag_start_world = None
        self._zone_drag_original = None
        self._zone_drag_preview = None
        self._zone_drag_validation = None
        return "break"

    def _cancel_active_plan_edit(self, event=None):
        if self.__dict__.get("_manual_unloading_snapshot") is not None:
            self._cancel_manual_unloading_zone(event)
            return "break"
        return self._cancel_zone_edit(event)

    def _refresh_zone_table(self) -> None:
        if not hasattr(self,"zone_tree"):
            return
        self.zone_tree.delete(*self.zone_tree.get_children())
        for zone in self.restricted_zones:
            self.zone_tree.insert("","end",iid=zone.id,text=zone.name,values=(ZONE_KIND_LABELS[zone.kind],f"{zone.height_m:g}"))
        if self.selected_restricted_zone_id in {zone.id for zone in self.restricted_zones}:
            self.zone_tree.selection_set(self.selected_restricted_zone_id)

    def _on_zone_table_select(self, _event=None) -> None:
        selection=self.zone_tree.selection()
        if selection:
            self.select_restricted_zone(selection[0])

    def select_restricted_zone(self, zone_id: str) -> None:
        self.selected_restricted_zone_id=zone_id
        self.canvas.delete("markup")
        self._redraw_loaded_markup()

    def edit_selected_restricted_zone(self) -> None:
        zone=next((item for item in self.restricted_zones if item.id==self.selected_restricted_zone_id),None)
        if zone is None:
            messagebox.showinfo("Опасные зоны","Выберите зону в таблице.")
            return
        result=edit_restricted_zone(self,zone.polygon,zone)
        if result.cancelled or result.zone is None:
            return
        self.restricted_zones=[result.zone if item.id==zone.id else item for item in self.restricted_zones]
        self._refresh_zone_table(); self.canvas.delete("markup"); self._redraw_loaded_markup()
        self._mark_calculation_changed()

    def delete_selected_restricted_zone(self) -> None:
        zone=next((item for item in self.restricted_zones if item.id==self.selected_restricted_zone_id),None)
        if zone is None:
            messagebox.showinfo("Опасные зоны","Выберите зону в таблице.")
            return
        if not messagebox.askyesno("Удаление зоны",f"Удалить зону «{zone.name}»?"):
            return
        self.restricted_zones=[item for item in self.restricted_zones if item.id!=zone.id]
        self.selected_restricted_zone_id=None
        self._refresh_zone_table(); self.canvas.delete("markup"); self._redraw_loaded_markup()
        self._mark_calculation_changed()

    def _redraw_section_calibration(self):
        if not self.section_origin_px or not self.section_m_per_pixel: return
        if len(self.section_calibration_points) >= 2:
            p1,p2=self.section_calibration_points[:2]
        else:
            p1=self.section_origin_px; distance=float(self.parapet.get())-float(self.pit_bottom.get())
            p2=(p1[0]+self.section_axis[0]*distance/self.section_m_per_pixel,p1[1]+self.section_axis[1]*distance/self.section_m_per_pixel)
        for p in (p1,p2):
            x,y=p[0]*self.section_image_scale,p[1]*self.section_image_scale; self.section_canvas.create_oval(x-4,y-4,x+4,y+4,fill=DRAW_COLORS["section"],tags="section_markup")
        self.section_canvas.create_line(p1[0]*self.section_image_scale,p1[1]*self.section_image_scale,p2[0]*self.section_image_scale,p2[1]*self.section_image_scale,fill=DRAW_COLORS["section"],width=2,tags="section_markup")
        self._redraw_section_building_contour()

    def _section_pixel_to_world(self,point):
        dx=point[0]-self.section_origin_px[0]; dy=point[1]-self.section_origin_px[1]; ux,uy=self.section_axis
        return ((dx*uy-dy*ux)*self.section_m_per_pixel,(dx*ux+dy*uy)*self.section_m_per_pixel)

    def _section_world_to_pixel(self,point):
        horizontal,height=point; ux,uy=self.section_axis
        return (self.section_origin_px[0]+(height*ux+horizontal*uy)/self.section_m_per_pixel,self.section_origin_px[1]+(height*uy-horizontal*ux)/self.section_m_per_pixel)

    def _normalize_section_building_reference(self):
        """Use the contour bottom as height zero without moving its PDF overlay."""
        if not self.section_building_points or not self.section_origin_px or not self.section_m_per_pixel:
            return
        bottom=min(height for _,height in self.section_building_points)
        if abs(bottom)<=1e-9:
            return
        ux,uy=self.section_axis; shift=bottom/self.section_m_per_pixel
        self.section_origin_px=(self.section_origin_px[0]+ux*shift,self.section_origin_px[1]+uy*shift)
        self.section_building_points=[(horizontal,height-bottom) for horizontal,height in self.section_building_points]

    def _redraw_section_building_contour(self):
        self.section_canvas.delete("section_building")
        if not self.section_origin_px or not self.section_m_per_pixel or not self.section_building_points: return
        pixels=[self._section_world_to_pixel(point) for point in self.section_building_points]; self.section_contour_pixels=[(x*self.section_image_scale,y*self.section_image_scale) for x,y in pixels]
        for index,(x,y) in enumerate(self.section_contour_pixels):
            if index: self.section_canvas.create_line(*self.section_contour_pixels[index-1],x,y,fill="#00bcd4",width=3,tags="section_building")
            self.section_canvas.create_oval(x-3,y-3,x+3,y+3,fill="#00bcd4",outline="#00bcd4",tags="section_building")
        if self.section_contour_closed and len(self.section_contour_pixels)>=3:
            self.section_canvas.create_line(*self.section_contour_pixels[-1],*self.section_contour_pixels[0],fill="#00bcd4",width=3,tags="section_building")

    def choose_plan(self):
        path = filedialog.askopenfilename(title="Выберите PDF-план", filetypes=[("PDF", "*.pdf")])
        if not path: return
        try:
            inspection = inspect_pdf(path)
            if not inspection.likely_vector:
                messagebox.showwarning(
                    "Растровая PDF-подложка",
                    "В документе недостаточно распознаваемых векторных элементов. "
                    "PDF будет загружен как подложка: выполните обрезку и масштабирование вручную.",
                )
            self.plan_pdf = path
            self._mark_calculation_changed()
            self.plan_crop_box=(0.0,0.0,1.0,1.0); self._clear_plan_geometry()
            self.plan_label.config(text=f"{Path(path).name}; страниц: {inspection.pages}; векторных элементов: {inspection.vector_lines + inspection.vector_rects}")
            self._show_plan()
            self.status.set("План загружен. Выберите две точки с известным расстоянием.")
            self._update_properties()
        except Exception as exc:
            messagebox.showerror("Ошибка PDF", _public_error(self, exc, "загрузить PDF"))

    def choose_section(self):
        path = filedialog.askopenfilename(title="Выберите PDF-разрез", filetypes=[("PDF", "*.pdf")])
        if path:
            self.section_pdf = path
            self._mark_calculation_changed()
            self.section_crop_box=(0.0,0.0,1.0,1.0); self._clear_section_calibration()
            self.section_label.config(text=Path(path).name)
            self._show_section()
            self.status.set("Разрез загружен. На вкладке «3. Разрез» задайте нижнюю и верхнюю отметки.")
            self._update_properties()

    def _background_value(self, variable):
        value=float(variable.get())/100.0
        if not 0.05 <= value <= 1.0: raise ValueError("Интенсивность фона должна быть от 5 до 100 %")
        return value

    def _show_plan(self, full_page=False):
        if not self.plan_pdf: return
        crop=None if full_page else self.plan_crop_box
        image = render_page(self.plan_pdf, 0, 1.5, crop, self._background_value(self.plan_background_intensity))
        self.canvas.update_idletasks()
        max_w=max(320,self.canvas.winfo_width()-4); max_h=max(240,self.canvas.winfo_height()-4)
        self.plan_fit_scale=min(max_w/image.width,max_h/image.height,1.0)
        factor=max(0.05,min(8.0,self.plan_fit_scale*self.plan_zoom))
        self.image_scale = factor
        if factor != 1:
            image = image.resize(display_size(image.size, factor))
        self.plan_image = image
        self.plan_photo = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.plan_photo, anchor="nw", tags="pdf")
        self.canvas.configure(scrollregion=(0,0,image.width,image.height))

    def _show_section(self, full_page=False):
        if not self.section_pdf: return
        crop=None if full_page else self.section_crop_box
        image = render_page(self.section_pdf, 0, 1.5, crop, self._background_value(self.section_background_intensity))
        self.section_canvas.update_idletasks()
        max_w=max(320,self.section_canvas.winfo_width()-4); max_h=max(240,self.section_canvas.winfo_height()-4)
        self.section_fit_scale=min(max_w/image.width,max_h/image.height,1.0)
        factor=max(0.05,min(8.0,self.section_fit_scale*self.section_zoom))
        self.section_image_scale = factor
        if factor != 1:
            image = image.resize(display_size(image.size, factor))
        self.section_image = image; self.section_photo = ImageTk.PhotoImage(image)
        self.section_canvas.delete("all")
        self.section_canvas.create_image(0, 0, image=self.section_photo, anchor="nw", tags="pdf")
        self.section_canvas.configure(scrollregion=(0,0,image.width,image.height))

    def _set_plan_zoom(self,value,anchor=None):
        if not self.plan_pdf: return
        old_scale=self.image_scale; canvas=self.canvas
        x,y=anchor or (canvas.winfo_width()/2,canvas.winfo_height()/2)
        doc=(canvas.canvasx(x)/old_scale,canvas.canvasy(y)/old_scale) if old_scale else (0,0)
        self.plan_zoom=max(.1,min(8.0,float(value))); self._show_plan(full_page=self.plan_crop_active); self._redraw_loaded_markup()
        canvas.update_idletasks(); width=max(1,self.plan_image.width); height=max(1,self.plan_image.height)
        canvas.xview_moveto(max(0,min(1,(doc[0]*self.image_scale-x)/width))); canvas.yview_moveto(max(0,min(1,(doc[1]*self.image_scale-y)/height)))
        self.status.set(f"Масштаб плана: {self.plan_zoom*100:.0f}%")

    def _zoom_plan(self,factor,anchor=None): self._set_plan_zoom(self.plan_zoom*factor,anchor)
    def _fit_plan(self): self.plan_zoom=1.0; self._show_plan(full_page=self.plan_crop_active); self._redraw_loaded_markup(); self.canvas.xview_moveto(0); self.canvas.yview_moveto(0)
    def _on_plan_wheel(self,event):
        if self.plan_crop_active: return "break"
        self._zoom_plan(1.2 if event.delta>0 else 1/1.2,(event.x,event.y)); return "break"

    def _set_section_zoom(self,value,anchor=None):
        if not self.section_pdf: return
        old_scale=self.section_image_scale; canvas=self.section_canvas
        x,y=anchor or (canvas.winfo_width()/2,canvas.winfo_height()/2)
        doc=(canvas.canvasx(x)/old_scale,canvas.canvasy(y)/old_scale) if old_scale else (0,0)
        self.section_zoom=max(.1,min(8.0,float(value))); self._show_section(full_page=self.section_crop_active); self._redraw_section_calibration()
        canvas.update_idletasks(); width=max(1,self.section_image.width); height=max(1,self.section_image.height)
        canvas.xview_moveto(max(0,min(1,(doc[0]*self.section_image_scale-x)/width))); canvas.yview_moveto(max(0,min(1,(doc[1]*self.section_image_scale-y)/height)))
        self.status.set(f"Масштаб разреза: {self.section_zoom*100:.0f}%")

    def _zoom_section(self,factor,anchor=None): self._set_section_zoom(self.section_zoom*factor,anchor)
    def _fit_section(self): self.section_zoom=1.0; self._show_section(full_page=self.section_crop_active); self._redraw_section_calibration(); self.section_canvas.xview_moveto(0); self.section_canvas.yview_moveto(0)
    def _on_section_wheel(self,event):
        if self.section_crop_active: return "break"
        self._zoom_section(1.2 if event.delta>0 else 1/1.2,(event.x,event.y)); return "break"

    def _clear_plan_geometry(self):
        self.calibration_points.clear(); self.m_per_pixel=None; self.origin_px=None
        self.site_points.clear(); self.building_points.clear(); self.current_zone_points.clear(); self.restricted_zones.clear(); self.work_points.clear()
        self.unloading_points.clear(); self.current_storage_points.clear(); self.storage_zones.clear()
        self.logistics_zones.clear(); self.selected_logistics_zone_id=None; self._cancel_zone_edit()
        self.site_entrances.clear(); self.unloading_proposals.clear(); self.selected_unloading_proposal_id=None
        self.unloading_mode=UnloadingMode.AUTOMATIC
        self._manual_unloading_snapshot=None; self._manual_unloading_draft_points=[]
        self.contour_pixels={"site":[],"building":[],"restricted":[],"unloading":[],"storage":[]}; self.closed_contours.clear(); self.scenarios=[]

    def _clear_section_calibration(self):
        self.section_calibration_points.clear(); self.section_m_per_pixel=None; self.section_origin_px=None; self.section_axis=(0.0,-1.0)
        self.section_building_points.clear(); self.section_contour_pixels.clear(); self.section_contour_closed=False; self.section_mode="calibration"; self.scenarios=[]

    def _confirm_crop_reset(self, section=False):
        has_data=(self.section_m_per_pixel is not None) if section else (self.m_per_pixel is not None or bool(self.site_points or self.building_points or self.work_points))
        return not has_data or messagebox.askyesno("Изменить окно подложки", "Изменение окна пересчитает систему координат. Текущая калибровка%s будет сохранена и привязана к новому окну. Продолжить?" % (" разреза" if section else " и разметка плана"))

    def start_plan_crop(self):
        if not self.plan_pdf:
            messagebox.showwarning("Нет плана","Сначала загрузите PDF-план."); return
        if not self._confirm_crop_reset(): return
        self.plan_crop_active=True; self.crop_drag_start=None; self._show_plan(full_page=True)
        self.status.set("Обрезка плана: протяните рамку вокруг нужного фрагмента страницы.")

    def start_section_crop(self):
        if not self.section_pdf:
            messagebox.showwarning("Нет разреза","Сначала загрузите PDF-разрез."); return
        if not self._confirm_crop_reset(section=True): return
        self.section_crop_active=True; self.crop_drag_start=None; self._show_section(full_page=True)
        self.status.set("Обрезка разреза: протяните рамку вокруг нужного фрагмента страницы.")

    def _crop_press(self, canvas, event):
        self.crop_drag_start=(canvas.canvasx(event.x),canvas.canvasy(event.y))
        if self.crop_rect_id: canvas.delete(self.crop_rect_id)
        self.crop_rect_id=canvas.create_rectangle(*self.crop_drag_start,*self.crop_drag_start,outline=UI["cyan"],width=2,dash=(6,3),tags="crop_preview")

    def _crop_drag(self, canvas, event):
        if self.crop_drag_start and self.crop_rect_id:
            canvas.coords(self.crop_rect_id,*self.crop_drag_start,canvas.canvasx(event.x),canvas.canvasy(event.y))

    def _finish_crop(self, event, section=False):
        canvas=self.section_canvas if section else self.canvas; scale=self.section_image_scale if section else self.image_scale
        if not self.crop_drag_start: return
        x0,y0=self.crop_drag_start; x1,y1=canvas.canvasx(event.x),canvas.canvasy(event.y); self.crop_drag_start=None
        image=self.section_image if section else self.plan_image
        full_w=image.width/scale; full_h=image.height/scale
        try:
            box=normalize_crop_box((x0/scale/full_w,y0/scale/full_h,x1/scale/full_w,y1/scale/full_h))
        except Exception as exc:
            messagebox.showwarning("Окно не принято", _public_error(self, exc, "принять окно подложки")); canvas.delete("crop_preview"); return
        if section:
            self._rebase_crop(section=True,new_box=box); self.section_crop_active=False; self._show_section(); self._redraw_section_calibration()
            self.status.set("Окно разреза принято; калибровка и контур сохранены.")
        else:
            self._rebase_crop(section=False,new_box=box); self.plan_crop_active=False; self._show_plan(); self._redraw_loaded_markup()
            self.status.set("Окно плана принято; масштаб, точки и границы сохранены.")
        self.crop_rect_id=None

    def _rebase_crop(self,section,new_box):
        path=self.section_pdf if section else self.plan_pdf
        old_box=self.section_crop_box if section else self.plan_crop_box
        full=render_page(path,0,1.5)
        old_left,old_top,_,_=crop_pixel_box(full.size,old_box); new_left,new_top,_,_=crop_pixel_box(full.size,new_box)
        dx=old_left-new_left; dy=old_top-new_top
        if section:
            if self.section_origin_px: self.section_origin_px=(self.section_origin_px[0]+dx,self.section_origin_px[1]+dy)
            self.section_calibration_points=[(x+dx,y+dy) for x,y in self.section_calibration_points]
            self.section_crop_box=new_box
        else:
            if self.origin_px: self.origin_px=(self.origin_px[0]+dx,self.origin_px[1]+dy)
            self.calibration_points=[(x+dx,y+dy) for x,y in self.calibration_points]
            self.plan_crop_box=new_box

    def _on_plan_press(self,event):
        if self.mode == "zone_edit" and not self.plan_crop_active:
            self._zone_edit_press((self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)))
        elif self.plan_crop_active: self._crop_press(self.canvas,event)
        else:
            self.on_canvas_click(event)
            if self.mode not in {"entrance", "unloading", "storage"}:
                self._mark_calculation_changed()

    def _on_plan_drag(self,event):
        if self.mode == "zone_edit" and not self.plan_crop_active:
            self._zone_edit_drag((self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)))
        elif self.plan_crop_active: self._crop_drag(self.canvas,event)

    def _on_plan_release(self,event):
        if self.mode == "zone_edit" and not self.plan_crop_active:
            self._zone_edit_release()
        elif self.plan_crop_active:
            self._finish_crop(event)
            self._mark_calculation_changed()

    def _on_section_press(self,event):
        if self.section_crop_active: self._crop_press(self.section_canvas,event)
        else:
            self.on_section_click(event)
            self._mark_calculation_changed()

    def _on_section_drag(self,event):
        if self.section_crop_active: self._crop_drag(self.section_canvas,event)

    def _on_section_release(self,event):
        if self.section_crop_active:
            self._finish_crop(event,section=True)
            self._mark_calculation_changed()

    def reset_plan_crop(self):
        if not self.plan_pdf or not self._confirm_crop_reset(): return
        self._rebase_crop(False,(0.0,0.0,1.0,1.0)); self._show_plan(); self._redraw_loaded_markup(); self.status.set("План возвращён к полной странице без потери разметки.")
        self._mark_calculation_changed()

    def reset_section_crop(self):
        if not self.section_pdf or not self._confirm_crop_reset(section=True): return
        self._rebase_crop(True,(0.0,0.0,1.0,1.0)); self._show_section(); self._redraw_section_calibration(); self.status.set("Разрез возвращён к полной странице без потери калибровки.")
        self._mark_calculation_changed()

    def apply_plan_background(self):
        try: self._show_plan(); self._redraw_loaded_markup(); self.status.set("Интенсивность подложки плана обновлена.")
        except Exception as exc: messagebox.showerror("Фон не изменён", _public_error(self, exc, "изменить фон"))

    def apply_section_background(self):
        try: self._show_section(); self._redraw_section_calibration(); self.status.set("Интенсивность подложки разреза обновлена.")
        except Exception as exc: messagebox.showerror("Фон не изменён", _public_error(self, exc, "изменить фон"))

    def start_section_calibration(self):
        if not self.section_pdf:
            messagebox.showwarning("Нет разреза", "Сначала выберите PDF-разрез на вкладке проекта.")
            return
        self.section_mode="calibration"; self.section_calibration_points.clear(); self.section_canvas.delete("section_markup")
        self.status.set("На разрезе укажите нижнюю, затем верхнюю точку с известной разностью отметок.")

    def on_section_click(self, event):
        if not self.section_pdf: return
        vx,vy=self.section_canvas.canvasx(event.x),self.section_canvas.canvasy(event.y)
        point=(vx/self.section_image_scale,vy/self.section_image_scale)
        if self.section_mode=="building":
            if not self.section_origin_px or not self.section_m_per_pixel:
                messagebox.showwarning("Сначала масштаб","Сначала задайте низ и верх на разрезе."); return
            if self.section_contour_closed:
                messagebox.showinfo("Контур замкнут","Очистите контур, чтобы нанести его заново."); return
            world=self._section_pixel_to_world(point); self.section_building_points.append(world); self.section_contour_pixels.append((vx,vy))
            if len(self.section_contour_pixels)>1: self.section_canvas.create_line(*self.section_contour_pixels[-2],vx,vy,fill="#00bcd4",width=3,tags="section_building")
            self.section_canvas.create_oval(vx-3,vy-3,vx+3,vy+3,fill="#00bcd4",outline="#00bcd4",tags="section_building")
            self.status.set(f"Контур здания на разрезе: {len(self.section_building_points)} точек. После последней нажмите «Замкнуть»."); return
        if len(self.section_calibration_points)>=2: self.start_section_calibration()
        self.section_calibration_points.append(point)
        self.section_canvas.create_oval(vx-4,vy-4,vx+4,vy+4,fill=DRAW_COLORS["section"],tags="section_markup")
        if len(self.section_calibration_points)==2:
            try:
                p1,p2=self.section_calibration_points; distance=float(self.section_distance_var.get())
                order_note=""
                dx,dy=p2[0]-p1[0],p2[1]-p1[1]
                if abs(dy)>=abs(dx) and dy>0:
                    p1,p2=p2,p1
                    self.section_calibration_points[:]=[p1,p2]
                    order_note=" Порядок точек исправлен автоматически: низ расположен ниже верха."
                contour_pixels=(
                    [self._section_world_to_pixel(point) for point in self.section_building_points]
                    if self.section_building_points and self.section_origin_px and self.section_m_per_pixel
                    else []
                )
                self.section_m_per_pixel=calibration_m_per_pixel(p1,p2,distance); self.section_origin_px=p1
                length=math.hypot(p2[0]-p1[0],p2[1]-p1[1]); self.section_axis=((p2[0]-p1[0])/length,(p2[1]-p1[1])/length)
                if contour_pixels:
                    self.section_building_points=[self._section_pixel_to_world(point) for point in contour_pixels]
                    self._normalize_section_building_reference()
                    self._redraw_section_building_contour()
                height_sync_note=""
                try:
                    if "pit_bottom" in self.__dict__ and "parapet" in self.__dict__:
                        pit=float(self.pit_bottom.get().replace(",",".")); parapet=float(self.parapet.get().replace(",","."))
                        if abs((parapet-pit)-distance)>.5:
                            self.parapet.set(f"{pit+distance:g}")
                            height_sync_note=" Отметка верха парапета синхронизирована с выбранной высотой."
                except ValueError:
                    pass
                self.section_canvas.create_line(p1[0]*self.section_image_scale,p1[1]*self.section_image_scale,p2[0]*self.section_image_scale,p2[1]*self.section_image_scale,fill=DRAW_COLORS["section"],width=2,tags="section_markup")
                self.status.set(f"Масштаб разреза принят: {self.section_m_per_pixel:.5f} м/пиксель. Высотная схема попадёт в ППРк.{order_note}{height_sync_note}")
            except Exception as exc:
                messagebox.showerror("Ошибка масштаба разреза", _public_error(self, exc, "задать масштаб разреза")); self.section_calibration_points.clear()

    def start_section_building_contour(self):
        if not self.section_m_per_pixel:
            messagebox.showwarning("Сначала масштаб","Сначала откалибруйте разрез по двум точкам."); return
        self.section_mode="building"; self.status.set("Режим: контур здания на разрезе. Нанесите вершины по порядку.")

    def finish_section_building_contour(self):
        if self.section_mode!="building" or len(self.section_building_points)<3:
            messagebox.showwarning("Недостаточно точек","Для контура здания требуется минимум три точки."); return
        self._normalize_section_building_reference()
        self.section_contour_closed=True; self._redraw_section_building_contour(); self.scenarios=[]; self.status.set("Контур здания на разрезе замкнут.")
        self._mark_calculation_changed()

    def undo_section_contour_point(self):
        if self.section_contour_closed or not self.section_building_points: return
        self.section_building_points.pop(); self._redraw_section_building_contour(); self.scenarios=[]
        self._mark_calculation_changed()

    def clear_section_building_contour(self):
        self.section_building_points.clear(); self.section_contour_pixels.clear(); self.section_contour_closed=False; self.section_canvas.delete("section_building"); self.scenarios=[]; self.status.set("Контур здания на разрезе очищен.")
        self._mark_calculation_changed()

    def set_mode(self, mode):
        if mode != "calibration" and self.m_per_pixel is None:
            messagebox.showwarning("Сначала масштаб", "Сначала выберите две точки масштаба.")
            return
        if self.mode == "zone_edit" and mode != "zone_edit":
            self._cancel_zone_edit()
        if self.__dict__.get("_manual_unloading_snapshot") is not None and mode != "unloading":
            self._cancel_manual_unloading_zone()
        if mode == "unloading":
            self._start_manual_unloading_zone()
            return
        if mode == "zone_edit" and not self.__dict__.get("logistics_zones"):
            messagebox.showinfo(
                "Нет закреплённых зон",
                "Сначала примите рассчитанный вариант или создайте зоны вручную.",
            )
            return
        self.mode = mode
        names = {"calibration":"масштаб", "site":"граница площадки", "building":"контур здания", "entrance":"точка въезда", "restricted":"запретная зона", "workpoint":"точки подачи особых грузов", "unloading":"ручная зона разгрузки", "storage":"зона складирования", "zone_edit":"перемещение и изменение размеров зон"}
        instruction = " Щёлкайте вершины по порядку: линии строятся автоматически, затем нажмите «Замкнуть контур»." if mode in self.contour_pixels else " Щёлкните требуемые точки."
        self.status.set(f"Режим: {names[mode]}.{instruction}")
        self._update_properties()

    def on_canvas_click(self, event):
        if not self.plan_pdf: return
        vx,vy=self.canvas.canvasx(event.x),self.canvas.canvasy(event.y)
        point_px = (vx / self.image_scale, vy / self.image_scale)
        if self.mode == "calibration":
            self.calibration_points.append(point_px)
            self.canvas.create_oval(vx-4,vy-4,vx+4,vy+4,fill="#ff8800",tags="markup")
            if len(self.calibration_points) == 2:
                try:
                    self.m_per_pixel = calibration_m_per_pixel(*self.calibration_points, float(self.distance_var.get()))
                    self.origin_px = self.calibration_points[0]
                    self.status.set(f"Масштаб принят: {self.m_per_pixel:.5f} м/пиксель. Нанесите границу площадки.")
                except Exception as exc:
                    messagebox.showerror("Ошибка масштаба", _public_error(self, exc, "задать масштаб плана")); self.calibration_points.clear()
            elif len(self.calibration_points) > 2:
                self.calibration_points = [point_px]
            return
        world = pixel_to_world(point_px, self.origin_px, self.m_per_pixel)
        if self.mode == "entrance":
            try:
                self._create_entrance_at(world)
                self._mark_logistics_changed()
                self.canvas.delete("markup")
                self._redraw_loaded_markup()
            except ValueError as exc:
                messagebox.showwarning("Въезд не добавлен", _public_error(self, exc, "добавить въезд"))
            return
        if self.mode in self.contour_pixels and self.mode in self.closed_contours:
            messagebox.showinfo("Контур уже замкнут", "Очистите разметку, если требуется нарисовать этот контур заново.")
            return
        if self.mode == "site": self.site_points.append(world); color=DRAW_COLORS["site"]
        elif self.mode == "building": self.building_points.append(world); color=DRAW_COLORS["building"]
        elif self.mode == "restricted": self.current_zone_points.append(world); color=DRAW_COLORS["restricted"]
        elif self.mode == "unloading":
            self._manual_unloading_draft_points.append(world); color=DRAW_COLORS["unloading"]
        elif self.mode == "storage": self.current_storage_points.append(world); color=DRAW_COLORS["storage"]
        else:
            if not self.special_loads_enabled:
                self._enable_special_loads()
            self._add_work_point_dialog(world, (vx, vy))
            return
        pixels = self.contour_pixels[self.mode]
        draw_tag = self._current_contour_tag()
        if pixels:
            x0, y0 = pixels[-1]
            self.canvas.create_line(x0, y0, vx, vy, fill=color, width=2, tags=("markup", draw_tag))
        pixels.append((vx, vy))
        self.canvas.create_oval(vx-3,vy-3,vx+3,vy+3,fill=color,outline=color,tags=("markup", draw_tag))

    def _current_contour_tag(self):
        if self.mode == "restricted":
            return f"draw_restricted_{len(self.restricted_zones)}"
        if self.mode == "storage":
            return "draw_storage_draft"
        if self.mode == "unloading" and self.__dict__.get("_manual_unloading_snapshot") is not None:
            return "draw_unloading_draft"
        return f"draw_{self.mode}"

    def finish_contour(self):
        if self.mode not in self.contour_pixels:
            messagebox.showinfo("Выберите контур", "Сначала выберите границу площадки, контур здания или запретную зону.")
            return
        pixels = self.contour_pixels[self.mode]
        if len(pixels) < 3:
            messagebox.showwarning("Недостаточно точек", "Для замкнутого контура требуется минимум три вершины.")
            return
        if self.mode == "unloading":
            if not self._commit_manual_unloading_zone():
                return
            self.canvas.create_line(
                *pixels[-1], *pixels[0], fill=DRAW_COLORS[self.mode], width=2,
                tags=("markup", self._current_contour_tag()),
            )
            return
        if self.mode == "storage":
            try:
                self._append_canonical_storage_zone(self.current_storage_points)
            except ValueError as exc:
                messagebox.showwarning(
                    "Зона не сохранена",
                    _public_error(self, exc, "сохранить зону складирования"),
                )
                return
            self.canvas.create_line(
                *pixels[-1], *pixels[0], fill=DRAW_COLORS[self.mode], width=2,
                tags=("markup", self._current_contour_tag()),
            )
            self.current_storage_points.clear()
            self.contour_pixels["storage"] = []
            self._mark_logistics_changed()
            self.status.set(
                f"Зона складирования замкнута. Всего зон: {len(self.storage_zones)}. "
                "Можно рисовать следующую."
            )
            return
        self.canvas.create_line(*pixels[-1], *pixels[0], fill=DRAW_COLORS[self.mode], width=2, tags=("markup", self._current_contour_tag()))
        if self.mode == "restricted":
            polygon=self.current_zone_points[:]
            result=edit_restricted_zone(self,polygon)
            self.canvas.delete(self._current_contour_tag())
            self.current_zone_points.clear()
            self.contour_pixels["restricted"] = []
            if result.cancelled or result.zone is None:
                self.status.set("Добавление опасной зоны отменено.")
                return
            self.restricted_zones.append(result.zone)
            self.selected_restricted_zone_id=result.zone.id
            self._refresh_zone_table()
            self._draw_restricted_zone(result.zone,len(self.restricted_zones)-1)
            self.status.set(f"Опасная зона «{result.zone.name}» добавлена. Всего зон: {len(self.restricted_zones)}.")
            self._mark_calculation_changed()
        else:
            self.closed_contours.add(self.mode)
            label = {"site":"Граница площадки","building":"Контур здания"}[self.mode]
            self.status.set(f"{label} замкнут. Выберите следующий вид разметки.")

    def undo_contour_point(self):
        if self.mode not in self.contour_pixels or self.mode in self.closed_contours:
            messagebox.showinfo("Отмена недоступна", "Отменять можно вершины текущего незамкнутого контура.")
            return
        pixels = self.contour_pixels[self.mode]
        if not pixels:
            return
        pixels.pop()
        points = {
            "site": self.site_points,
            "building": self.building_points,
            "restricted": self.current_zone_points,
            "unloading": self._manual_unloading_draft_points,
            "storage": self.current_storage_points,
        }[self.mode]
        if points:
            points.pop()
        draw_tag = self._current_contour_tag()
        self.canvas.delete(draw_tag)
        color = DRAW_COLORS[self.mode]
        for index, (x, y) in enumerate(pixels):
            if index:
                self.canvas.create_line(*pixels[index-1], x, y, fill=color, width=2, tags=("markup", draw_tag))
            self.canvas.create_oval(x-3,y-3,x+3,y+3,fill=color,outline=color,tags=("markup", draw_tag))
        self.status.set(f"Последняя вершина отменена. Осталось: {len(pixels)}.")
        if self.mode != "unloading":
            self._mark_calculation_changed()

    def clear_markup(self):
        self._clear_plan_geometry()
        self._show_plan(); self.status.set("Разметка очищена. Выберите две точки масштаба.")
        self._mark_calculation_changed()

    def auto_suggest_boundary(self):
        if not self.plan_pdf or self.m_per_pixel is None:
            messagebox.showwarning("Недостаточно данных", "Загрузите план и задайте масштаб по двум точкам.")
            return
        try:
            x0, y0, x1, y1 = suggest_vector_bounds(self.plan_pdf)
            # PDFium рендерится с scale=1.5; переводим PDF-точки в пиксели исходного рендера.
            full_image=render_page(self.plan_pdf,0,1.5); crop_left,crop_top,_,_=crop_pixel_box(full_image.size,self.plan_crop_box)
            points_px = [(x0*1.5-crop_left,y0*1.5-crop_top),(x1*1.5-crop_left,y0*1.5-crop_top),(x1*1.5-crop_left,y1*1.5-crop_top),(x0*1.5-crop_left,y1*1.5-crop_top)]
            if any(px<0 or py<0 or px>self.plan_image.width/self.image_scale or py>self.plan_image.height/self.image_scale for px,py in points_px):
                raise ValueError("Автоматически найденная рамка выходит за выбранное окно подложки; нанесите границу площадки вручную")
            proposed = [pixel_to_world(point,self.origin_px,self.m_per_pixel) for point in points_px]
            if messagebox.askyesno("Автоматическое предложение", "Предложена рамка по векторным элементам. Использовать её как черновую границу площадки? После этого обязательно проверьте все точки."):
                self.site_points = proposed
                self._mark_calculation_changed()
                self.contour_pixels["site"] = [(px*self.image_scale,py*self.image_scale) for px,py in points_px]
                self.closed_contours.add("site")
                coords=[]
                for px,py in points_px: coords += [px*self.image_scale,py*self.image_scale]
                self.canvas.create_polygon(*coords,outline=DRAW_COLORS["site"],fill="",width=2,tags="markup")
                self.status.set("Автоматическая граница добавлена как черновик. Проверьте её; при ошибке очистите и нанесите вручную.")
        except Exception as exc:
            messagebox.showerror("Автоматическое предложение не выполнено", _public_error(self, exc, "предложить границу площадки"))

    def edit_load(self, new=False):
        selected = self.load_tree.selection()
        values = ("Новый груз",1000,100,1,1,1,10,"да") if new or not selected else self.load_tree.item(selected[0], "values")
        dialog = tk.Toplevel(self); dialog.title("Параметры груза"); dialog.configure(bg=UI["panel"]); dialog.transient(self); dialog.grab_set()
        vars_=[]
        for row,(label,value) in enumerate(zip(("Название","Масса, кг","Оснастка, кг","Длина, м","Ширина, м","Высота, м","Подъёмов"),values[:7])):
            ttk.Label(dialog,text=label).grid(row=row,column=0,padx=5,pady=3,sticky="w"); var=tk.StringVar(value=value); vars_.append(var); ttk.Entry(dialog,textvariable=var).grid(row=row,column=1,padx=5,pady=3)
        active_var=tk.BooleanVar(value=str(values[7]).lower() in ("да","true","1"))
        ttk.Checkbutton(dialog,text="Используется в этом проекте",variable=active_var).grid(row=7,column=0,columnspan=2,pady=4)
        extra = tuple(values[8:14]) if len(values) >= 14 else ("", "", "", "", "", "нет")
        rig_vars = []
        for index, (label, value) in enumerate(zip(("Тип оснастки", "Число ветвей", "Марка / номер стропа",
                "Допустимая масса по паспорту, кг", "Документ, подтверждающий оснастку"), extra[:5]), 8):
            var = tk.StringVar(value=value)
            rig_vars.append(var)
            ttk.Label(dialog, text=label).grid(row=index, column=0, padx=5, pady=3, sticky="w")
            ttk.Entry(dialog, textvariable=var, width=40).grid(row=index, column=1, padx=5, pady=3)
        rig_verified = tk.BooleanVar(value=str(extra[5]).lower() in ("да", "true", "1"))
        ttk.Checkbutton(dialog, text="Паспорт и схема строповки проверены разработчиком", variable=rig_verified).grid(row=13,column=0,columnspan=2,pady=4)
        def apply():
            try:
                row=(vars_[0].get().strip(),)+tuple(float(v.get()) for v in vars_[1:6])+(int(float(vars_[6].get())),)+("да" if active_var.get() else "нет",)
                if not row[0] or row[1]<=0 or row[2]<0 or min(row[3:6])<=0 or row[6]<=0: raise ValueError("Проверьте название, массы, габариты и количество подъёмов")
                rig = tuple(v.get().strip() for v in rig_vars)
                if rig[1] and int(rig[1]) <= 0:
                    raise ValueError("Число ветвей должно быть положительным целым")
                if rig[3] and (not math.isfinite(float(rig[3])) or float(rig[3]) <= 0):
                    raise ValueError("Паспортная грузоподъёмность должна быть положительной")
                if rig_verified.get() and (not all(rig) or float(rig[3]) < row[1] + row[2]):
                    raise ValueError("Заполните подтверждение оснастки и проверьте допустимую массу")
                row += rig + ("да" if rig_verified.get() else "нет",)
                if new or not selected: self.load_tree.insert("","end",values=row)
                else: self.load_tree.item(selected[0],values=row)
                dialog.destroy(); self._invalidate_load_confirmation()
            except Exception as exc: messagebox.showerror("Груз не сохранён", _public_error(self, exc, "сохранить груз"), parent=dialog)
        ttk.Button(dialog,text="Сохранить",command=apply).grid(row=14,column=0,columnspan=2,pady=8)

    def set_selected_loads_active(self, active: bool) -> None:
        selected = self.load_tree.selection()
        if not selected:
            messagebox.showwarning(
                "Груз не выбран",
                "Выберите в таблице один или несколько грузов.",
            )
            return
        desired = "да" if active else "нет"
        changed = 0
        for item in selected:
            values = list(self.load_tree.item(item, "values"))
            if len(values) <= 7 or str(values[7]).lower() == desired:
                continue
            values[7] = desired
            self.load_tree.item(item, values=values)
            changed += 1
        if changed:
            self._invalidate_load_confirmation()
            action = "Включено в проект" if active else "Исключено из проекта"
            self.status.set(f"{action}: {changed}.")
        else:
            self.status.set("Состояние выбранных грузов уже соответствует команде.")

    def delete_load(self):
        selected=self.load_tree.selection()
        if not selected:
            messagebox.showinfo("Выберите груз","Выберите строку груза для удаления.")
            return
        index=self.load_tree.index(selected[0])
        self.load_tree.delete(selected[0])
        for wp in self.work_points:
            if wp.load_index==index: wp.load_index=0
            elif wp.load_index>index: wp.load_index-=1
        self._invalidate_load_confirmation()
        self.status.set("Груз удалён. Точки, относившиеся к нему, переназначены на первый груз; проверьте их.")

    def _invalidate_load_confirmation(self) -> None:
        self.loads_verified.set(False)
        self._reset_calculation_results()

    def _stage1_catalog(self, mode: str | None = None) -> CatalogBundle:
        """Load the exact offline catalog and normative evidence used by Stage 1."""
        selected_mode = mode or (
            "research"
            if "research_catalog_mode" in self.__dict__ and self.research_catalog_mode.get()
            else "commercial"
        )
        if selected_mode not in {"commercial", "research"}:
            raise ValueError("Неизвестный режим каталога кранов")
        catalog_path = (
            self.catalog_research_v3_path
            if selected_mode == "research"
            else self.catalog_v3_path
        )
        verified = tuple(load_catalog_v3(catalog_path))
        if selected_mode == "research":
            verified = tuple(replace(config, priority=0) for config in verified)
        # Stage 1 must optimize and independently verify the exact same
        # passport-backed configurations.  The legacy catalogue remains for
        # the old preview workflow, but mixing its IDs with V3 makes every
        # Stage 1 run fail readiness validation before search starts.
        optimizer = tuple(
            CraneConfiguration(
                id=config.id,
                model=config.model,
                priority=0 if selected_mode == "research" else config.priority,
                jib_length_m=config.jib_length_m,
                max_capacity_kg=max(point.capacity_kg for point in config.capacity_curve),
                max_free_standing_hook_height_m=config.max_free_standing_hook_height_m,
                capacity_curve=tuple(
                    (point.radius_m, point.capacity_kg) for point in config.capacity_curve
                ),
                source=(
                    f"PASSPORT: {config.source.document_id}; {config.source.locator}; "
                    f"SHA-256 {config.source.sha256}"
                ),
            )
            for config in verified
        )
        rules_path = self.resource_root / "02_processed_data/regulations/fnp_461_rules.json"
        parts = [catalog_path.read_bytes(), rules_path.read_bytes()]
        digest = hashlib.sha256(b"\0".join(parts)).hexdigest()
        rule_digest = hashlib.sha256(rules_path.read_bytes()).hexdigest()
        normative = SourceLocator(
            SourceKind.NORMATIVE,
            "Приказ Ростехнадзора от 26.11.2020 № 461",
            "пункты 156, 164; приложение № 2, пункт 1, таблица 1",
            note="Локальная проверенная запись правил Stage 1",
            sha256=rule_digest,
        )
        return CatalogBundle(optimizer, verified, digest, (normative,))

    def _stage1_settings(self) -> CalculationSettings:
        limit = float(self.stage1_time_limit.get()) if "stage1_time_limit" in self.__dict__ else 120.0
        if not math.isfinite(limit) or limit <= 0:
            raise ValueError("Лимит расчёта должен быть положительным числом секунд")
        priority = self.priority.get() if "priority" in self.__dict__ else "balanced"
        if priority not in {"balanced", "speed", "cost"}:
            priority = "balanced"
        catalog_mode = (
            "research"
            if "research_catalog_mode" in self.__dict__ and self.research_catalog_mode.get()
            else "commercial"
        )
        base = self._stage1_restored_settings or CalculationSettings()
        return replace(base, time_limit_s=limit, priority=priority, catalog_mode=catalog_mode)

    def _restore_stage1_settings(self, project_dir: Path) -> None:
        try:
            settings = load_accepted_stage1_settings(project_dir)
        except (ValueError, OSError):
            self._stage1_restored_settings = None
            return
        self._stage1_restored_settings = settings
        self.priority.set(settings.priority)
        self.stage1_time_limit.set(f"{settings.time_limit_s:g}")
        if "research_catalog_mode" in self.__dict__:
            self.research_catalog_mode.set(settings.catalog_mode == "research")

    def _run_stage1_calculation(self) -> bool:
        """Start the public Stage 1 service without invoking PPRk completeness."""
        if "recalculation" in self.__dict__:
            self.recalculation.invalidate()
        self._stage1_results_owned = True
        try:
            project = deepcopy(self._project(require_geometry=False))
            settings = self._stage1_settings()
            catalog = self._stage1_catalog()
        except (ValueError, OSError) as exc:
            if "tk" in self.__dict__:
                messagebox.showwarning("Расчёт не запущен", _public_error(self, exc, "запустить расчёт"))
            self.status.set(public_exception_message(exc, "запустить расчёт"))
            return False
        self._stage1_restored_settings = settings
        if "_stability_revision" in self.__dict__:
            self._invalidate_stability_analysis()

        if self._stage1_cancel_event is not None:
            self._stage1_cancel_event.set()
        self._stage1_revision += 1
        revision = self._stage1_revision
        cancellation = threading.Event()
        events: queue.SimpleQueue = queue.SimpleQueue()
        self._stage1_cancel_event = cancellation
        self._stage1_event_queue = events
        self._stage1_progress_checked = 0
        self.stage1_progress_bar.configure(value=0, maximum=100)
        self.stage1_progress_var.set("Запуск инженерной проверки…")
        self.calculation_state_var.set("Выполняется расчёт этапа 1…")
        self.stage1_calculate_button.configure(state="disabled")
        self.stage1_cancel_button.configure(state="normal")

        def worker():
            return run_stage1(
                project,
                catalog,
                settings,
                progress=lambda item: events.put(("progress", item)),
                cancelled=cancellation.is_set,
            )

        self._stage1_future = self._calculation_executor.submit(worker)
        self._stage1_future.add_done_callback(lambda future: events.put(("done", future)))
        self._stage1_poll_job = self.after(0, self._poll_stage1_worker, revision)
        return True

    def _poll_stage1_worker(self, revision: int) -> None:
        self._stage1_poll_job = None
        if revision != self._stage1_revision:
            return
        events = self._stage1_event_queue
        if events is None:
            return
        completed = False
        while True:
            try:
                kind, payload = events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self._on_stage1_progress(revision, payload)
            else:
                completed = True
                self._finish_stage1_calculation(revision, payload)
        if not completed and revision == self._stage1_revision:
            self._stage1_poll_job = self.after(50, self._poll_stage1_worker, revision)

    def _on_stage1_progress(self, revision: int, progress: SearchProgress) -> None:
        if revision != self._stage1_revision:
            return
        checked = max(self._stage1_progress_checked, int(progress.checked))
        self._stage1_progress_checked = checked
        self.stage1_progress_bar.configure(value=checked, maximum=max(100, checked + 1))
        self.stage1_progress_var.set(
            f"{progress.phase}: проверено {checked}, допустимо {progress.feasible}, "
            f"{progress.elapsed_s:.1f} с"
        )

    def _cancel_stage1_calculation(self) -> None:
        if self._stage1_cancel_event is not None:
            self._stage1_cancel_event.set()
        self.stage1_progress_var.set("Отмена запрошена — сохраняются только уже проверенные варианты")
        self.stage1_cancel_button.configure(state="disabled")

    def _finish_stage1_calculation(self, revision: int, future) -> None:
        if revision != self._stage1_revision:
            return
        self.stage1_calculate_button.configure(state="normal")
        self.stage1_cancel_button.configure(state="disabled")
        try:
            run = future.result()
        except Exception as exc:
            self._pending_stage1_accept = False
            self.stage1_progress_var.set("Расчёт завершён с ошибкой")
            self.calculation_state_var.set("Расчёт этапа 1 не выполнен")
            self.results.delete("1.0", "end")
            self.results.insert("end", public_exception_message(exc, "выполнить расчёт"))
            if "tk" in self.__dict__:
                messagebox.showerror("Расчёт не выполнен", _public_error(self, exc, "выполнить расчёт"))
            return
        self._stage1_run = run
        self._stability_input_stale = False
        self._render_stage1_results(run)
        self._refresh_stage1_variant_choices(run)
        status = search_status_label(run.search.status if run.search is not None else "BLOCKED")
        self.stage1_progress_var.set(f"Расчёт завершён: {status}")
        self.calculation_state_var.set("Расчёт этапа 1 завершён")
        self._refresh_stage2_gate()
        self._refresh_stability_availability()
        if not run.variants and "tk" in self.__dict__:
            title, text = self._stage1_problem_dialog(run)
            messagebox.showwarning(title, text)
        self._pending_stage1_accept = False

    def _stability_available(self) -> bool:
        run = self.__dict__.get("_stage1_run")
        active = self.__dict__.get("_stability_future")
        return bool(
            run is not None
            and run.variants
            and not self.__dict__.get("_stability_input_stale", True)
            and all(item.candidate.stage1_release_verified for item in run.variants)
            and not (active is not None and not active.done())
        )

    def _refresh_stability_availability(self) -> None:
        if "stability_button" in self.__dict__:
            self.stability_button.configure(
                state="normal" if self._stability_available() else "disabled",
            )

    def _configure_stability_analysis(self) -> None:
        if not self._stability_available():
            messagebox.showinfo(
                "Оценка недоступна",
                "Сначала выполните актуальный расчёт этапа 1.",
            )
            return
        dialog = _StabilitySettingsDialog(self)
        if dialog.result is not None:
            self._run_stability_analysis(dialog.result)

    def _run_stability_analysis(self, settings: StabilitySettings) -> bool:
        if not self._stability_available():
            return False
        run = self._stage1_run
        project = deepcopy(run.project)
        variants = tuple(run.variants)
        catalog = run.catalog
        identity = (
            stage1_engineering_sha256(project, catalog.digest),
            catalog.digest,
            tuple((item.candidate_id, ranked_variant_fingerprint(item)) for item in variants),
        )
        if self._stability_cancel_event is not None:
            self._stability_cancel_event.set()
        self._stability_revision += 1
        revision = self._stability_revision
        cancellation = threading.Event()
        events: queue.SimpleQueue = queue.SimpleQueue()
        self._stability_cancel_event = cancellation
        self._stability_event_queue = events
        self.stability_button.configure(state="disabled")
        self.stability_cancel_button.configure(state="normal")
        self.stage1_progress_var.set("Запуск оценки устойчивости…")

        def worker():
            return analyse_variants_stability(
                project, variants, catalog, settings,
                cancelled=cancellation.is_set,
                progress=lambda item: events.put(("progress", item)),
            )

        self._stability_future = self._calculation_executor.submit(worker)
        self._stability_future.add_done_callback(
            lambda future: events.put(("done", (future, settings, identity))),
        )
        self._stability_poll_job = self.after(0, self._poll_stability_worker, revision)
        return True

    def _poll_stability_worker(self, revision: int) -> None:
        self._stability_poll_job = None
        if revision != self._stability_revision:
            return
        completed = False
        while True:
            try:
                kind, payload = self._stability_event_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                parameter = _STABILITY_PARAMETER_LABELS.get(
                    payload.parameter, "Параметр устойчивости",
                )
                self.stage1_progress_var.set(
                    f"{parameter}; проверок {payload.completed_checks} — "
                    f"{public_diagnostic('', payload.message)}"
                )
            else:
                completed = True
                self._finish_stability_analysis(revision, *payload)
        if not completed and revision == self._stability_revision:
            self._stability_poll_job = self.after(
                50, self._poll_stability_worker, revision,
            )

    @staticmethod
    def _stability_category(result) -> str:
        if result.status is AnalysisStatus.BLOCKED:
            return "анализ заблокирован"
        if result.status in {AnalysisStatus.INDETERMINATE, AnalysisStatus.ERROR}:
            return "требуется дополнительное исследование"
        if result.status is AnalysisStatus.CANCELLED:
            return "анализ остановлен"
        limit = result.joint_limit
        if limit is None:
            return "требуется дополнительное исследование"
        if limit.lower_bound_only:
            return "высокий запас"
        if limit.first_fail_alpha is not None and limit.first_fail_alpha < 1.0:
            return "пограничное решение"
        return "достаточный запас"

    @staticmethod
    def _stability_limit_text(limit) -> str:
        if limit.lower_bound_only:
            value = f"ρ ≥ {limit.last_pass_alpha:g}"
        elif limit.last_pass_alpha is not None and limit.first_fail_alpha is not None:
            value = f"ρ ∈ [{limit.last_pass_alpha:.3f}; {limit.first_fail_alpha:.3f}]"
        else:
            value = "предел не определён"
        if limit.critical_code or limit.critical_operation_id or limit.critical_crane_id:
            value += "; критическое расчётное условие"
        return value

    @classmethod
    def _stability_result_lines(cls, result) -> tuple[str, ...]:
        lines = [
            f"  Результат варианта: {cls._stability_category(result)}; "
            f"уровень {stability_guarantee_label(result.guarantee_level.value)}",
        ]
        if result.joint_limit is not None:
            lines.append(f"    Совместный предел: {cls._stability_limit_text(result.joint_limit)}")
        for limit in result.individual_limits:
            label = _STABILITY_PARAMETER_LABELS.get(limit.parameter, "Параметр устойчивости")
            lines.append(f"    {label}: {cls._stability_limit_text(limit)}")
        lines.extend(
            f"    Примечание: {public_diagnostic('', message)}"
            for message in result.messages
        )
        return tuple(lines)

    def _finish_stability_analysis(self, revision, future, settings, identity) -> None:
        if revision != self._stability_revision:
            return
        self._stability_future = None
        self.stability_cancel_button.configure(state="disabled")
        try:
            results = tuple(future.result())
        except Exception as exc:
            self.stage1_progress_var.set(_public_error(self, exc, "выполнить оценку устойчивости"))
            self._refresh_stability_availability()
            return
        run = self.__dict__.get("_stage1_run")
        current_identity = None
        if run is not None and run.variants:
            current_identity = (
                stage1_engineering_sha256(run.project, run.catalog.digest),
                run.catalog.digest,
                tuple((item.candidate_id, ranked_variant_fingerprint(item)) for item in run.variants),
            )
        if current_identity != identity:
            self.stage1_progress_var.set("Результат оценки устарел и не опубликован")
            self._refresh_stability_availability()
            return
        self._stability_results = results
        cancelled = any(item.status is AnalysisStatus.CANCELLED for item in results)
        protocol_save_failed = False
        if not cancelled and self.__dict__.get("_stage1_project_dir") is not None:
            try:
                metadata = StabilityProtocolMetadata(
                    identity[0], identity[1], identity[2], "STABILITY-1.0",
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                target = Path(self._stage1_project_dir) / "reports" / "stability_analysis.json"
                write_stability_protocol(target, settings, results, metadata)
                self._stability_protocol = read_stability_protocol(target)
            except (OSError, ValueError) as exc:
                self._stability_protocol = None
                protocol_save_failed = True
                self.stage1_progress_var.set(
                    _public_error(self, exc, "сохранить протокол оценки устойчивости")
                )
        self.results.insert("end", "\nОЦЕНКА ЗАПАСА УСТОЙЧИВОСТИ\n")
        for item in results:
            for line in self._stability_result_lines(item):
                self.results.insert("end", line + "\n")
        if not protocol_save_failed:
            self.stage1_progress_var.set(
                "Оценка устойчивости остановлена" if cancelled
                else "Оценка устойчивости завершена"
            )
        self._refresh_stability_availability()

    def _cancel_stability_analysis(self) -> None:
        if self._stability_cancel_event is not None:
            self._stability_cancel_event.set()
        if "stability_cancel_button" in self.__dict__:
            self.stability_cancel_button.configure(state="disabled")
        self.stage1_progress_var.set("Остановка оценки запрошена…")

    def _invalidate_stability_analysis(self) -> None:
        if self._stability_cancel_event is not None:
            self._stability_cancel_event.set()
        self._stability_revision += 1
        self._stability_results = ()
        self._stability_protocol = None
        self._stability_input_stale = True
        self._refresh_stability_availability()

    @staticmethod
    def _stage1_result_cards(run) -> tuple[dict[str, object], ...]:
        cards = []
        for item in tuple(run.variants)[:3]:
            cranes = len(item.candidate.placements)
            cards.append({
                "variant_id": item.candidate_id,
                "rank": item.rank,
                "crane_count": cranes,
                "configurations": tuple(p.crane_id for p in item.candidate.placements),
                "score": item.metrics.total_score,
                "score_components": dict(item.metrics.weighted),
                "page_count": 3 if cranes == 2 else 2,
                "explanation": item.selection_explanation,
                "cost_note": item.metrics.cost_note,
            })
        return tuple(cards)

    @staticmethod
    def _stage1_problem_dialog(run) -> tuple[str, str]:
        diagnostics = tuple(run.diagnostics or run.issues)
        summary = [public_diagnostic(item.code, item.message) for item in diagnostics[:5]]
        if not summary:
            summary = [public_diagnostic("", item) for item in run.issue_summary[:5]]
        if not summary and run.no_result_reason:
            summary = [public_diagnostic("", run.no_result_reason)]
        lines = [f"Обнаружено проблем: {len(run.diagnostics or run.issues)}."]
        lines.extend(f"• {item}" for item in summary[:5])
        lines.append("Полный список находится на вкладке «5. Расчёт».")
        return "Расчётный вариант не найден", "\n".join(lines)

    def _render_stage1_results(self, run) -> None:
        self.results.delete("1.0", "end")
        if getattr(getattr(run, "settings", None), "catalog_mode", "commercial") == "research":
            self.results.insert(
                "end",
                "ИССЛЕДОВАТЕЛЬСКИЙ РЕЖИМ — ПРИОРИТЕТ МОДЕЛИ ОТКЛЮЧЁН\n"
                "Результат предназначен для научного сравнения, а не для коммерческого выпуска.\n\n",
            )
        if run.no_result_reason:
            self.results.insert(
                "end", public_diagnostic("", run.no_result_reason) + "\n\n",
            )
        if run.issue_summary:
            self.results.insert("end", "КРАТКОЕ РЕЗЮМЕ\n")
            diagnostics = tuple(run.diagnostics or run.issues)
            public_items = (
                [public_diagnostic(item.code, item.message) for item in diagnostics[:5]]
                if diagnostics else [public_diagnostic("", item) for item in run.issue_summary[:5]]
            )
            for item in public_items:
                self.results.insert("end", f"  • {item}\n")
            self.results.insert("end", "\n")
        if run.diagnostics or run.issues:
            technical = tuple(run.diagnostics or run.issues)
            self._last_stage1_technical_details = "\n".join(
                f"[{issue.code}] {issue.message}" for issue in technical
            )
            self.results.insert("end", "ПОЛНЫЙ ЖУРНАЛ ПРОВЕРКИ\n")
            for issue in technical:
                self.results.insert(
                    "end", f"  • {public_diagnostic(issue.code, issue.message)}\n",
                )
            self.results.insert("end", "\n")

        cards = self._stage1_result_cards(run)
        if "stage1_cards_frame" in self.__dict__:
            for child in self.stage1_cards_frame.winfo_children():
                child.destroy()
            for column, card in enumerate(cards):
                panel = ttk.LabelFrame(
                    self.stage1_cards_frame,
                    text=f"Вариант {card['rank']} — {card['crane_count']} кран(а)",
                )
                panel.grid(row=0, column=column, sticky="nsew", padx=3)
                self.stage1_cards_frame.columnconfigure(column, weight=1)
                configs = ", ".join(card["configurations"])
                component_labels = {
                    "duration": "срок",
                    "cost_or_complexity": "стоимость/сложность",
                    "technical_route": "технический маршрут",
                }
                components = "; ".join(
                    f"{component_labels.get(key, 'показатель')}={value:.3f}"
                    for key, value in card["score_components"].items()
                )
                ttk.Label(
                    panel,
                    text=(f"{configs}\nИтог: {card['score']:.3f}\n{components}\n"
                          f"{card['page_count']} расчётных листа\n{card['cost_note']}"),
                    justify="left",
                ).pack(anchor="w", padx=6, pady=4)
                ttk.Button(
                    panel,
                    text=f"Предпросмотр {card['page_count']} листов",
                    command=lambda identity=card["variant_id"]: self._preview_stage1_variant(identity),
                ).pack(anchor="w", padx=6, pady=(0, 3))
                ttk.Button(
                    panel,
                    text="Выбрать вариант и сформировать ППРк",
                    command=lambda identity=card["variant_id"]: self._accept_stage1_variant(identity),
                ).pack(anchor="w", padx=6, pady=(0, 6))
        for card in cards:
            self.results.insert(
                "end",
                f"ВАРИАНТ {card['rank']}: "
                f"{card['crane_count']} кран(а), балл {card['score']:.3f}, "
                f"листов {card['page_count']}. {card['explanation']}\n",
            )

    def _refresh_stage1_variant_choices(self, run) -> None:
        """Expose fresh Stage 1 results through the shared release selector."""
        choices = []
        identities = {}
        for number, item in enumerate(tuple(run.variants)[:3], 1):
            crane_count = len(item.candidate.placements)
            choice = f"Вариант {number} — рассчитан ({crane_count} кран{'а' if crane_count > 1 else ''})"
            choices.append(choice)
            identities[choice] = item.candidate_id
        self._stage1_choice_variant_ids = identities
        if "release_variant_combo" in self.__dict__:
            self.release_variant_combo.configure(values=tuple(choices))
        if "release_variant_var" in self.__dict__:
            self.release_variant_var.set("")

    def _selected_stage1_variant_id(self) -> str | None:
        if self._stage1_run is None or not self._stage1_run.variants:
            return None
        choices = self.__dict__.get("_stage1_choice_variant_ids", {})
        value = self.release_variant_var.get() if "release_variant_var" in self.__dict__ else ""
        selected = choices.get(value)
        return selected

    def _accept_selected_stage1_variant(self) -> None:
        variant_id = self._selected_stage1_variant_id()
        if variant_id is None:
            self._pending_stage1_accept = False
            messagebox.showwarning(
                "Вариант не выбран",
                "Сначала выполните расчёт, затем явно выберите вариант в списке или на его карточке.",
            )
            return
        self._accept_stage1_variant(variant_id)

    def _stage1_accept_paths(self, variant_id: str) -> tuple[Path, Path]:
        project = self._stage1_run.current_project
        opened_folder = self.__dict__.get("_current_project_folder")
        folder = (
            Path(opened_folder)
            if opened_folder is not None
            else create_project_folder(self.project_root, project)
        )
        report = folder / "reports" / f"Расчётные_листы_{variant_id[:12]}.pdf"
        return report, folder

    def _persist_accepted_stage1_project(
        self,
        project_dir: Path,
        *,
        project: ProjectInput | None = None,
        scenarios: list | None = None,
        verifications: list | None = None,
    ) -> Path:
        """Save the accepted Stage 1 state beside its protected package."""
        project = project if project is not None else self._project(require_geometry=False)
        if project is None:  # pragma: no cover - guarded by the assignment above
            raise ValueError("Проект для сохранения не задан")
        if "release_vars" in self.__dict__ and scenarios is None:
            project.pprk_release = self._editor_config()
        scenario_items = self.scenarios if scenarios is None else scenarios
        verification_items = self.scenario_verifications if verifications is None else verifications
        return save_project(
            project_dir,
            project,
            [item.to_dict() for item in scenario_items],
            selected_scenario_index=0,
            scenario_verifications=[item.to_dict() for item in verification_items],
        )

    def _stage1_preview_path(self, variant_id: str) -> Path:
        project = self._project(require_geometry=False)
        folder = create_project_folder(self.project_root, project)
        return folder / "reports" / f"Предпросмотр_{variant_id[:12]}.pdf"

    @staticmethod
    def _open_stage1_report(path: Path) -> None:
        open_local_path(path)

    def _preview_stage1_variant(self, variant_id: str) -> None:
        if self._stage1_run is None:
            raise ValueError("Сначала выполните расчёт этапа 1")
        try:
            current_project = self._project(require_geometry=False)
            current_settings = self._stage1_settings()
            report_path = self._stage1_preview_path(variant_id)
            preview_stage1_variant(
                self._stage1_run,
                variant_id,
                report_path,
                project_dir=report_path.parent.parent,
                current_project=current_project,
                current_settings=current_settings,
            )
        except (ValueError, OSError) as exc:
            if "tk" in self.__dict__:
                messagebox.showwarning("Предпросмотр недоступен", _public_error(self, exc, "сформировать предпросмотр"))
                return
            raise
        self.status.set("Предпросмотр расчётных листов сформирован без принятия варианта.")
        self._open_stage1_report(report_path)

    @staticmethod
    def _stage1_warning_descriptions(run, variant_id: str) -> tuple[str, ...]:
        """Resolve protocol warning codes to the engineering text shown to a user."""
        issues_by_code = {}
        for issue in (*tuple(getattr(run, "issues", ())), *tuple(getattr(run, "diagnostics", ()))):
            code = str(getattr(issue, "code", "")).strip()
            message = str(getattr(issue, "message", "")).strip()
            if code and message:
                issues_by_code.setdefault(code, message)

        selected = next(
            (item for item in getattr(run, "variants", ()) if item.candidate_id == variant_id),
            None,
        )
        candidate_warnings = tuple(getattr(getattr(selected, "candidate", None), "warnings", ()))
        candidate_by_code = {}
        for warning in candidate_warnings:
            normalized = " ".join(str(warning).split())
            if normalized:
                digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16].upper()
                candidate_by_code[f"CANDIDATE_WARNING_{digest}"] = normalized

        standard_messages = {
            "CANDIDATE_PASS_WITH_CONDITIONS": (
                "Вариант прошёл расчёт с условиями, которые должен проверить ответственный специалист."
            ),
            "MULTI_CRANE_TRANSFER_REQUIRED": (
                "Для совместной работы кранов требуется назначить и проверить зону передачи груза."
            ),
        }
        descriptions = []
        for code in tuple(getattr(run, "warning_codes", {}).get(variant_id, ())):
            descriptions.append(
                candidate_by_code.get(code)
                or issues_by_code.get(code)
                or standard_messages.get(code)
                or "Дополнительное условие требует экспертной проверки."
            )
        return tuple(descriptions)

    def _request_stage1_warning_acknowledgement(
        self, variant_id: str, codes: tuple[str, ...],
    ) -> WarningAcknowledgement | None:
        descriptions = self._stage1_warning_descriptions(self._stage1_run, variant_id)
        default_user = ""
        for field_name in ("author", "checked_by"):
            variable = self.__dict__.get(field_name)
            value = str(variable.get()).strip() if variable is not None else ""
            if value:
                default_user = value
                break
        dialog = _Stage1WarningDialog(self, descriptions, default_user)
        if dialog.result is None:
            return None
        user, comment = dialog.result
        return WarningAcknowledgement(user, comment, codes)

    def _accept_stage1_variant(self, variant_id: str) -> None:
        if self._stage1_run is None:
            raise ValueError("Сначала выполните расчёт этапа 1")
        codes = tuple(self._stage1_run.warning_codes.get(variant_id, ()))
        acknowledgement = None
        if codes:
            acknowledgement = self._request_stage1_warning_acknowledgement(variant_id, codes)
            if acknowledgement is None:
                return
        report_path, project_dir = self._stage1_accept_paths(variant_id)
        try:
            current_project = self._project(require_geometry=False)
            if "release_vars" in self.__dict__:
                current_project.pprk_release = self._editor_config()
            elif "release_config" in self.__dict__:
                current_project.pprk_release = self.release_config
            current_settings = self._stage1_settings()
            scenario, verification = accepted_stage1_release_inputs(
                self._stage1_run, variant_id,
            )
            selected = next(
                item for item in self._stage1_run.variants
                if item.candidate_id == variant_id
            )
            crane_models = tuple(
                placement.model for placement in selected.candidate.placements
            )
            current_project.pprk_release = replace(
                prefill_preliminary_release(current_project, crane_models),
                status=ReleaseStatus.PRELIMINARY,
            )

            def stage_selected_project(staged_project_dir, staged_package, staged_project=None):
                project_to_save = staged_project if staged_project is not None else current_project
                project_to_save.workflow_stage = WorkflowStage.PPRK
                project_to_save.accepted_stage1_sha256 = (
                    staged_package.envelope["engineering_input_sha256"]
                )
                self._persist_accepted_stage1_project(
                    staged_project_dir,
                    project=project_to_save,
                    scenarios=[scenario],
                    verifications=[verification],
                )

            package = accept_stage1_variant(
                self._stage1_run, variant_id, report_path, project_dir,
                warning_ack=acknowledgement,
                current_project=current_project,
                current_settings=current_settings,
                stage_project=stage_selected_project,
            )
        except (ValueError, OSError) as exc:
            if "tk" in self.__dict__:
                messagebox.showerror("Вариант не принят", _public_error(self, exc, "принять вариант"))
                return
            raise
        self._current_project_folder = project_dir
        self._stage1_project_dir = project_dir
        self._stage1_restored_settings = current_settings
        self.logistics_zones = deepcopy(current_project.site.logistics_zones)
        self.unloading_points = list(current_project.site.unloading_zone)
        self.storage_zones = [list(zone) for zone in current_project.site.storage_zones]
        self.workflow_stage = WorkflowStage.PPRK
        self.accepted_stage1_sha256 = package.envelope["engineering_input_sha256"]
        self._accepted_stage1_variant_id = variant_id
        self.scenarios = [scenario]
        self.scenario_verifications = [verification]
        self.selected_release_index = 0
        if "release_vars" in self.__dict__:
            self._load_release_config(current_project.pprk_release)
        else:
            self.release_config = current_project.pprk_release
        if "release_variant_combo" in self.__dict__:
            self._refresh_release_variant_choices()
        self._refresh_stage2_gate()
        self.status.set("Вариант этапа 1 принят. Формируется предварительный ППРк.")
        if "report_path_var" in self.__dict__:
            self.report_path_var.set("PDF для выбранного варианта ещё не сформирован")
        self._show_tab(5)
        self.save_and_report()

    def _set_stage2_gate(self, gate) -> None:
        self.stage2_gate_var.set(f"{gate_status_label(gate.status)} — {gate.reason}")
        state = "normal" if gate.unlocked else "disabled"
        self.pprk_stage_locked = not gate.unlocked
        if gate.unlocked:
            self.workflow_stage = WorkflowStage.PPRK
        else:
            self.workflow_stage = WorkflowStage.ARRANGEMENT
        self.stage2_preview_button.configure(state=state)
        self.stage2_save_button.configure(state=state)
        if "stage2_confirm_button" in self.__dict__:
            self.stage2_confirm_button.configure(state=state)
        if "stage2_navigation_button" in self.__dict__:
            self.stage2_navigation_button.configure(state=state)

    def _refresh_stage2_gate(self) -> None:
        if "stage2_gate_var" not in self.__dict__:
            return
        if self._stage1_project_dir is None:
            from .stage1_workflow import Stage2Gate
            self._set_stage2_gate(Stage2Gate(False, "MISSING", "Примите вариант этапа 1."))
            return
        try:
            project = self._project(require_geometry=False)
            settings = self._stage1_settings()
            catalog_digest = (
                self._stage1_run.catalog_digest
                if self._stage1_run is not None else self._stage1_catalog().digest
            )
            algorithm_version = (
                self._stage1_run.algorithm_version
                if self._stage1_run is not None else STAGE1_ALGORITHM_VERSION
            )
            gate = stage2_gate(
                self._stage1_project_dir,
                project,
                settings,
                catalog_digest,
                algorithm_version,
            )
        except (ValueError, OSError) as exc:
            from .stage1_workflow import Stage2Gate
            gate = Stage2Gate(False, "CORRUPT", _public_error(self, exc, "проверить пакет принятого расчёта"))
        self._set_stage2_gate(gate)

    def _recalculation_excluded_variables(self) -> tuple[tk.Variable, ...]:
        values = [
            self.status, self.release_variant_var, self.report_selection_var,
            self.report_path_var, self.calculation_state_var, self.release_status_var,
            self.stage1_progress_var, self.stage2_gate_var,
        ]
        optional = self.__dict__.get("include_stability_sheet_var")
        if optional is not None:
            values.append(optional)
        return tuple(values)

    def _configure_recalculation(self) -> None:
        self._calculation_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="crane-plan-calculation")
        self.recalculation=RecalculationCoordinator(
            snapshot_factory=self._automatic_calculation_snapshot,
            calculate=self._calculate_snapshot,
            schedule=lambda delay,callback:self.after(delay,callback),
            cancel_schedule=self.after_cancel,
            submit=self._calculation_executor.submit,
            on_state=self._show_calculation_state,
            on_result=self._apply_automatic_calculation,
        )
        excluded={id(value) for value in self._recalculation_excluded_variables()}
        self._recalculation_traces=[]
        seen=set()
        for value in self.__dict__.values():
            if isinstance(value,tk.Variable) and id(value) not in excluded and id(value) not in seen:
                seen.add(id(value))
                token=value.trace_add("write",lambda *_args:self._mark_calculation_changed())
                self._recalculation_traces.append((value,token))

    def _mark_calculation_changed(self) -> None:
        if "_stability_revision" in self.__dict__:
            self._invalidate_stability_analysis()
        self._invalidate_release()
        if "recalculation" in self.__dict__:
            self.recalculation.mark_changed()
        if "stage2_gate_var" in self.__dict__:
            self.after_idle(self._refresh_stage2_gate)

    def _mark_logistics_changed(self) -> None:
        """Invalidate only Stage 2 publication; the accepted crane calculation stays current."""
        self._invalidate_release()
        self.report_page_order = None
        if "report_excluded_pages" in self.__dict__:
            self.report_excluded_pages.clear()
        if "stage2_gate_var" in self.__dict__:
            self.after_idle(self._refresh_stage2_gate)

    def _confirm_stage2_logistics(self) -> None:
        """Bind current editable logistics to the accepted Stage 1 result."""
        try:
            inputs = self._current_release_inputs()
            if not stage2_routes_required(inputs.scenario):
                messagebox.showinfo(
                    "Маршруты не требуются",
                    "Для принятого варианта отдельные подъёмные операции не заданы. "
                    "Подтверждение маршрутов не требуется.",
                    parent=self,
                )
                return
            user = simpledialog.askstring(
                "Подтверждение маршрутов",
                "ФИО или имя пользователя:",
                parent=self,
            )
            if user is None:
                return
            confirmation = build_stage2_logistics_confirmation(
                inputs.project,
                inputs.scenario,
                variant_id=inputs.variant_id,
                stage1_sha256=inputs.engineering_sha256,
                confirmed_by=user,
                confirmed_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            self.release_config = replace(
                self._editor_config(),
                stage2_logistics_confirmation=confirmation,
            )
            self._invalidate_release()
            messagebox.showinfo(
                "Маршруты подтверждены",
                "Текущие зоны, назначения кранов и маршруты этапа 2 подтверждены.",
                parent=self,
            )
        except (OSError, ValueError) as exc:
            messagebox.showwarning(
                "Маршруты не подтверждены",
                _public_error(self, exc, "подтвердить маршруты"),
                parent=self,
            )

    def _show_calculation_state(self,state: CalculationState) -> None:
        labels={
            CalculationState.MISSING_INPUT:"Не хватает исходных данных",
            CalculationState.STALE:"Данные изменены — ожидается перерасчёт",
            CalculationState.RUNNING:"Выполняется расчёт…",
            CalculationState.CURRENT:"Расчёт актуален",
            CalculationState.NO_SOLUTION:"Вариант не найден — см. причины ниже",
            CalculationState.EXPERT_REVIEW:"Требуется экспертная проверка",
        }
        label = labels[state]
        if state is CalculationState.CURRENT and self.__dict__.get("_stage1_run") is None:
            label = "Предварительная проверка актуальна; расчёт этапа 1 не выполнен"
        self.calculation_state_var.set(label)

    def _automatic_calculation_snapshot(self):
        blockers,reminders=self._input_issues()
        if blockers:
            self._show_input_check(blockers,reminders)
            raise ValueError("; ".join(blockers))
        project=self._project()
        serialized=self._project_snapshot(project)
        digest=hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        return digest,(project,reminders)

    def _calculate_snapshot(self,snapshot) -> _CalculationBundle:
        project,reminders=snapshot
        catalog=load_catalog(self.catalog_path,self.user_catalog_path)
        scenarios=optimize(project,catalog,3,2.0)
        verifications=[]
        if scenarios and scenarios[0].status!="BLOCKED":
            run_id=f"GUI-{datetime.now().astimezone():%Y%m%dT%H%M%S}-{uuid4().hex[:8]}"
            created_at=datetime.now().astimezone().isoformat(timespec="seconds")
            try:
                verifications=list(verify_scenarios_v21(project,scenarios,load_catalog_v3(self.catalog_v3_path),run_id=run_id,created_at=created_at))
            except Exception as exc:
                verifications=[ScenarioVerificationV21(index,IntegrationStatus.EXPERT_REVIEW_REQUIRED,False,(f"V3_CATALOG_UNAVAILABLE: каталог V3 не загружен: {exc}",),None,None) for index,_scenario in enumerate(scenarios)]
        return _CalculationBundle(project,reminders,list(scenarios),verifications)

    def _apply_automatic_calculation(self,result) -> None:
        # Tests and non-GUI service callers may construct the Tk subclass with
        # object.__new__.  Tk.__getattr__ recurses without an initialised
        # interpreter, so optional controller state must be read directly.
        if self.__dict__.get("_stage1_results_owned", False):
            return
        if isinstance(result,Exception):
            self.results.delete("1.0","end")
            self.results.insert("end",f"Расчёт не выполнен: {result}")
            return
        current_hash=hashlib.sha256(self._project_snapshot(result.project).encode("utf-8")).hexdigest()
        self.warning_acceptances=current_warning_acceptances(self.warning_acceptances,current_hash)
        result.project.warning_acceptances=list(self.warning_acceptances)
        self.scenarios=result.scenarios; self.scenario_verifications=result.verifications
        self.calculation_input_snapshot=self._project_snapshot(result.project)
        self.report_page_order=None; self.report_excluded_pages.clear()
        self.report_selection_var.set("Состав листов: полный комплект по умолчанию")
        self.results.delete("1.0","end")
        if not self.scenarios or self.scenarios[0].status=="BLOCKED":
            self.results.insert("end","ПОДХОДЯЩИЙ ВАРИАНТ НЕ НАЙДЕН\n\nПочему расчёт не прошёл:\n")
            for text in (self.scenarios[0].reasons if self.scenarios else ["Расчёт не вернул вариантов"]): self.results.insert("end",f"  • {text}\n")
            return
        self._refresh_release_variant_choices()
        for index,scenario in enumerate(self.scenarios,1):
            self.results.insert("end",f"ВАРИАНТ {index}: {scenario.status}\n")
            for crane_index,placement in enumerate(scenario.placements,1):
                self.results.insert("end",f"  К{crane_index} {placement.model}: X={placement.x:.1f}, Y={placement.y:.1f}; стрела {placement.jib_length_m:.1f} м; крюк {placement.required_hook_height_m:.1f} м\n")
            for text in scenario.warnings+scenario.reasons: self.results.insert("end",f"  • {text}\n")
            if index-1<len(self.scenario_verifications): self.results.insert("end",self._render_scenario_verification(self.scenario_verifications[index-1]))
            self.results.insert("end","\n")
        if result.reminders:
            self.results.insert("end","ДОПОЛНИТЬ ДЛЯ ПОЛНОГО ППРк:\n")
            for text in result.reminders:self.results.insert("end",f"  • {text}\n")

    def accept_selected_warning(self) -> None:
        index=self._selected_release_index()
        if index is None or index>=len(self.scenarios):
            messagebox.showinfo("Предупреждения","Сначала выполните расчёт и выберите вариант.")
            return
        warnings=self.scenarios[index].warnings
        if not warnings:
            messagebox.showinfo("Предупреждения","У выбранного варианта нет предупреждений, которые можно принять.")
            return
        warning_index=0
        if len(warnings)>1:
            lines="\n".join(f"{number}. {text}" for number,text in enumerate(warnings,1))
            selected=simpledialog.askinteger(
                "Выбор предупреждения",f"Выберите предупреждение:\n\n{lines}",
                parent=self,minvalue=1,maxvalue=len(warnings),
            )
            if selected is None:return
            warning_index=selected-1
        warning=warnings[warning_index]
        snapshot=self.calculation_input_snapshot or ""
        input_hash=hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
        warning_id=hashlib.sha256(warning.encode("utf-8")).hexdigest()[:16]
        comment=simpledialog.askstring("Принятие предупреждения",f"{warning}\n\nКомментарий (необязательно):",parent=self)
        if comment is None:return
        self.warning_acceptances=accept_warning(self.warning_acceptances,warning_id,input_hash,severity="warning",comment=comment)
        acceptance_rows=tuple((item.warning_id,item.input_sha256,item.comment) for item in current_warning_acceptances(self.warning_acceptances,input_hash))
        if index<len(self.scenario_verifications):
            verification=self.scenario_verifications[index]
            protocol=replace(verification.protocol,warning_acceptances=acceptance_rows) if verification.protocol else None
            engine_result=replace(verification.engine_result,protocol=protocol) if verification.engine_result else None
            self.scenario_verifications[index]=replace(
                verification,status=IntegrationStatus.EXPERT_REVIEW_REQUIRED,release_allowed=True,
                messages=verification.messages+(f"WARNING_ACCEPTED: {warning_id}",),
                engine_result=engine_result,protocol=protocol,
            )
            choices=tuple(
                f"Вариант {number + 1} — {verification_status_label(item.status)}"
                for number,item in enumerate(self.scenario_verifications)
            )
            self.release_variant_combo.configure(values=choices)
            self.selected_release_index=index
            self.release_variant_var.set(choices[index])
            self._draw_selected_sozr()
            if "calculation_state_var" in self.__dict__:
                self.calculation_state_var.set("Требуется экспертная проверка принятого предупреждения")
        self.status.set("Предупреждение принято для текущей ревизии; выпуск требует экспертной проверки.")

    def _reset_calculation_results(self) -> None:
        if "_stability_revision" in self.__dict__:
            self._invalidate_stability_analysis()
        self._invalidate_release()
        self.scenarios = []
        self.scenario_verifications = []
        self.selected_release_index = None
        self.calculation_input_snapshot = None
        self._stage1_choice_variant_ids = {}
        if "release_variant_var" in self.__dict__:
            self.release_variant_var.set("")
        if "release_variant_combo" in self.__dict__:
            self.release_variant_combo.configure(values=())

    def _selected_release_index(self) -> int | None:
        value = self.release_variant_var.get().strip() if "release_variant_var" in self.__dict__ else ""
        if value.startswith("Вариант "):
            token = value.split(" ", 2)[1]
            try:
                candidate = int(token) - 1
            except ValueError:
                candidate = -1
            if 0 <= candidate < len(self.scenario_verifications):
                self.selected_release_index = candidate
        if self.selected_release_index is None or not 0 <= self.selected_release_index < len(self.scenario_verifications):
            return None
        return self.selected_release_index

    @staticmethod
    def _project_snapshot(project: ProjectInput) -> str:
        data=project.to_dict()
        # Expert acknowledgements are bound to the engineering input hash but
        # are not themselves engineering inputs; excluding them avoids a
        # circular hash change immediately after accepting a warning.
        data["warning_acceptances"]=[]
        data.pop("pprk_release", None)
        for key in ("source_plan_pdf", "source_section_pdf"):
            if data.get(key):
                data[key + "_sha256"] = source_digest(data[key])
        return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def _calculation_is_current(self, project: ProjectInput) -> bool:
        return self.calculation_input_snapshot == self._project_snapshot(project)

    def _refresh_release_variant_choices(self) -> None:
        choices = tuple(
            f"Вариант {index + 1} — {verification_status_label(verification.status)}"
            for index, verification in enumerate(self.scenario_verifications)
        )
        self.release_variant_combo.configure(values=choices)
        self.selected_release_index = default_release_index(self.scenario_verifications)
        self.release_variant_var.set(
            choices[self.selected_release_index] if self.selected_release_index is not None else ""
        )
        self._draw_selected_sozr()

    def _render_scenario_verification(self, verification: ScenarioVerificationV21) -> str:
        lines = [f"  НЕЗАВИСИМАЯ ПРОВЕРКА ЯДРОМ 2.1: {verification_status_label(verification.status).upper()}"]
        engine_result = verification.engine_result
        checked = engine_result.accepted_solution if engine_result and engine_result.accepted_solution else (
            engine_result.protocol.solution if engine_result and engine_result.protocol else None
        )
        if checked and checked.stages and checked.stages[0].placements:
            lines.append(f"    Конфигурация: {checked.stages[0].placements[0].configuration_id}")
        checks = engine_result.verification.checks if engine_result and engine_result.verification else ()
        capacity_checks = [check for check in checks if check.code == "CAPACITY_INSUFFICIENT"]
        if capacity_checks:
            critical = min(capacity_checks, key=lambda check: float(check.limit) - float(check.measured_value))
            margin = float(critical.limit) - float(critical.measured_value)
            lines.append(
                f"    Критическая операция: {critical.operation_id or '—'}; "
                f"масса {float(critical.measured_value):g} кг; доступно {float(critical.limit):g} кг; запас {margin:g} кг"
            )
        reach_checks = [check for check in checks if check.code == "REACH"]
        if reach_checks:
            maximum = max(float(check.measured_value) for check in reach_checks)
            lines.append(f"    Максимальный вылет: {maximum:g} м")
        height_checks = [check for check in checks if check.code == "HEIGHT"]
        if height_checks:
            critical_height = min(height_checks, key=lambda check: float(check.limit) - float(check.measured_value))
            margin = float(critical_height.limit) - float(critical_height.measured_value)
            lines.append(
                f"    Высота крюка: требуется {float(critical_height.measured_value):g} м; "
                f"доступно {float(critical_height.limit):g} м; запас {margin:g} м"
            )
        for message in verification.messages:
            lines.append(
                f"    • {public_diagnostic(message.partition(':')[0], message)}"
            )
        if verification.protocol:
            lines.extend(
                (
                    f"    Протокол: {verification.protocol.run_id}",
                    f"    SHA-256 входа: {verification.protocol.input_sha256}",
                    f"    SHA-256 результата: {verification.protocol.result_sha256}",
                )
            )
        return "\n".join(lines) + "\n"

    def _add_work_point_dialog(self, world, canvas_point):
        all_loads=self._collect_loads()
        active_loads=[(index, load) for index, load in enumerate(all_loads) if load.active]
        if not all_loads:
            messagebox.showwarning("Нет грузов","Сначала добавьте хотя бы один груз.")
            return
        if not active_loads:
            messagebox.showwarning(
                "Нет активных грузов",
                "На вкладке «4. Грузы» выберите минимум один груз и нажмите "
                "«Включить выбранные в проект», затем добавьте точку подачи.",
            )
            return
        dialog=tk.Toplevel(self); dialog.title("Точка подачи груза"); dialog.configure(bg=UI["panel"]); dialog.transient(self); dialog.grab_set()
        ttk.Label(dialog,text="Груз").grid(row=0,column=0,sticky="w",padx=8,pady=6)
        load_var=tk.StringVar(value=active_loads[0][1].name)
        combo=ttk.Combobox(dialog,textvariable=load_var,values=[load.name for _, load in active_loads],state="readonly",width=42)
        combo.current(0)
        combo.grid(row=0,column=1,padx=8,pady=6)
        ttk.Label(dialog,text="Высота точки подачи от низа котлована, м").grid(row=1,column=0,sticky="w",padx=8,pady=6)
        try:
            default_level=float(self.parapet.get().replace(",","."))-float(self.pit_bottom.get().replace(",","."))
            default_level_text=f"{default_level:g}"
        except (TypeError,ValueError):
            default_level_text=""
        level_var=tk.StringVar(value=default_level_text)
        level_entry=ttk.Entry(dialog,textvariable=level_var,width=18)
        level_entry.grid(row=1,column=1,sticky="ew",padx=8,pady=6)
        special_var=tk.BooleanVar(value=False)
        ttk.Checkbutton(dialog,text="Специальный подъём выше парапета (оборудование кровли)",variable=special_var).grid(row=2,column=0,columnspan=2,padx=8,pady=5,sticky="w")
        def apply():
            try:
                level=float(level_var.get().replace(",","."))
                if level<0: raise ValueError("Отметка не может быть отрицательной")
                selected_name=load_var.get()
                selected=next(
                    ((index, load) for index, load in active_loads if load.name == selected_name),
                    None,
                )
                if selected is None:
                    raise ValueError("Выберите груз")
                load_index=selected[0]
                load_name=selected[1].name
                self.work_points.append(WorkPoint(world[0],world[1],level,load_index,f"Точка подачи {len(self.work_points)+1}",special_var.get()))
                self._mark_calculation_changed()
                x,y=canvas_point; self.canvas.create_oval(x-4,y-4,x+4,y+4,fill=DRAW_COLORS["workpoint"],tags="markup")
                self.canvas.create_text(x+7,y-7,text=str(len(self.work_points)),anchor="w",fill=DRAW_COLORS["workpoint"],tags="markup")
                dialog.destroy(); self.status.set(f"Добавлена точка подачи для груза «{load_name}».")
            except Exception as exc: messagebox.showerror("Ошибка точки подачи", _public_error(self, exc, "сохранить точку подачи"), parent=dialog)
        ttk.Button(dialog,text="Добавить",command=apply).grid(row=3,column=0,columnspan=2,pady=8)

    def _collect_loads(self):
        result=[]
        for item in self.load_tree.get_children():
            v=self.load_tree.item(item,"values")
            extra = tuple(v[8:14]) if len(v) >= 14 else ("", "", "", "", "", "нет")
            result.append(Load(v[0],float(v[1]),float(v[2]),float(v[3]),float(v[4]),float(v[5]),int(float(v[6])),str(v[7]).lower() in ("да","true","1"),
                rigging_type=extra[0], rigging_branch_count=int(extra[1]) if str(extra[1]).strip() else None,
                sling_identification=extra[2], rigging_capacity_kg=float(extra[3]) if str(extra[3]).strip() else None,
                rigging_evidence=extra[4], rigging_verified=str(extra[5]).lower() in ("да", "true", "1")))
        return result

    def _input_issues(self):
        blockers=[]; reminders=[]
        if not self.plan_pdf: blockers.append("Загрузите векторный PDF-план.")
        if self.m_per_pixel is None or self.origin_px is None: blockers.append("Задайте масштаб плана по двум точкам и известному расстоянию.")
        if len(self.site_points)<3 or "site" not in self.closed_contours: blockers.append("Нарисуйте и замкните границу строительной площадки.")
        if len(self.building_points)<3 or "building" not in self.closed_contours: blockers.append("Нарисуйте и замкните контур строящегося здания.")
        if self.current_zone_points: blockers.append("Завершите или отмените незамкнутую запретную зону.")
        if self.current_storage_points: blockers.append("Завершите или отмените незамкнутую зону складирования.")
        blockers += validate_polygon(self.site_points,"Граница площадки") if self.site_points else []
        blockers += validate_polygon(self.building_points,"Контур здания") if self.building_points else []
        for zone in self.restricted_zones: blockers += validate_zone(zone)
        for i,zone in enumerate(self.storage_zones,1): blockers += validate_polygon(zone,f"Зона складирования {i}")
        if self.unloading_points: blockers += validate_polygon(self.unloading_points,"Зона разгрузки")
        if self.site_points and self.building_points and not polygon_inside_polygon(self.building_points,self.site_points): blockers.append("Контур здания должен полностью находиться внутри границы площадки.")
        if self.building_points:
            for wp in self.work_points:
                if not point_in_polygon(wp.point,self.building_points): blockers.append(f"{wp.name}: точка подачи должна находиться внутри или на контуре здания.")
        try:
            loads=self._collect_loads()
            for load in (item for item in loads if item.active):
                if not load.name.strip() or load.load_kg<=0 or load.rigging_kg<0 or min(load.length_m,load.width_m,load.height_m)<=0 or load.lifts<=0:
                    blockers.append(f"Исправьте параметры груза «{load.name or 'без названия'}»: масса, габариты и количество подъёмов должны быть положительными.")
            for wp in self.work_points:
                if type(wp.load_index) is not int or not 0 <= wp.load_index < len(loads): blockers.append(f"{wp.name}: назначенный груз удалён; создайте точку подачи заново.")
                elif not loads[wp.load_index].active: blockers.append(f"{wp.name}: назначен груз, исключённый из проекта. Выберите активный груз или удалите точку подачи.")
            unassigned=[load.name for index,load in enumerate(loads) if load.active and not any(wp.load_index==index for wp in self.work_points)]
            if unassigned: reminders.append("Для грузов без отдельной точки подачи ("+", ".join(unassigned)+") программа выполнит консервативную проверку на всех нанесённых точках.")
        except Exception:
            blockers.append("Исправьте числовые значения в таблице грузов.")
        try:
            pit=float(self.pit_bottom.get()); parapet=float(self.parapet.get())
            if parapet<=pit: blockers.append("Отметка верха парапета должна быть выше отметки низа котлована.")
            height=parapet-pit
            for wp in self.work_points:
                if wp.level_m>height+.5 and not wp.special_roof_load: blockers.append(f"{wp.name}: отметка {wp.level_m:g} м выше парапета {height:g} м. Исправьте её или отметьте специальный подъём.")
            if self.section_building_points:
                section_height=section_contour_height(self.section_building_points)
                if abs(section_height-height)>.5: reminders.append(f"Высота по контуру разреза {section_height:.2f} м отличается от опорной высоты {height:.2f} м. В расчёте используется опорная высота; проверьте графический контур.")
        except ValueError: blockers.append("Заполните отметки низа котлована и верха парапета числами.")
        try:
            year=int(self.year.get())
            if year<2000 or year>2100: blockers.append("Укажите год проекта в диапазоне 2000-2100.")
        except ValueError: blockers.append("Укажите год проекта целым числом.")
        try:
            hours=float(self.hours.get()); utilization=float(self.utilization.get()); minimum=float(self.min_distance.get()); maximum=float(self.max_distance.get())
            if hours<=0 or hours>24: blockers.append("Рабочее время должно быть больше 0 и не более 24 часов в сутки.")
            if utilization<=0 or utilization>1: blockers.append("Коэффициент использования должен быть больше 0 и не более 1.")
            if minimum<0 or maximum<minimum: blockers.append("Максимальное расстояние от здания должно быть не меньше минимального; минимум не может быть отрицательным.")
            daily=float(self.daily_cost.get())
            if self.commercial_offer.get() and daily<=0: blockers.append("При наличии коммерческого предложения укажите положительную стоимость одного крана в сутки.")
        except ValueError: blockers.append("Исправьте числовые настройки расчёта: часы, коэффициент и расстояния от здания.")
        if not self.project_name.get().strip(): reminders.append("Заполните название объекта для титульного листа ППРк.")
        if not self.city.get().strip(): reminders.append("Заполните город для титульного листа ППРк.")
        if self.unloading_mode is UnloadingMode.AUTOMATIC and not self.site_entrances:
            blockers.append("Укажите хотя бы одну точку въезда на границе площадки.")
        elif self.unloading_mode is UnloadingMode.MANUAL and not self.unloading_points:
            blockers.append("Нарисуйте ручную зону разгрузки.")
        if not self.storage_zones: reminders.append("Нанесите минимум одну зону складирования.")
        if not self.restricted_zones and not self.no_restricted_confirmed.get(): reminders.append("Нанесите запретные зоны либо подтвердите, что их нет.")
        if not self.section_pdf: reminders.append("Загрузите PDF-разрез для высотной схемы.")
        elif self.section_m_per_pixel is None: reminders.append("Откалибруйте разрез по нижней и верхней точкам.")
        try:
            floors=int(self.floors.get()); tie_length=float(self.tie_length.get()); tie_angle=float(self.tie_angle.get())
            if floors<=0: blockers.append("Количество этажей должно быть положительным целым числом.")
            if tie_length<=0: blockers.append("Длина тяги должна быть положительной.")
            if not 0<tie_angle<180: blockers.append("Угол между тягами должен быть больше 0 и меньше 180°.")
        except ValueError: blockers.append("Исправьте количество этажей, длину и угол тяг.")
        if self.tie_ins_possible.get() and not self.section_building_points:
            reminders.append("Обведите контур здания на разрезе для проверки доступности конструкций на уровнях пристёжек.")
        if not self.author.get().strip(): reminders.append("Поле разработчика ППРк не заполнено; в отчёте останется строка для ручного заполнения.")
        if not self.organization.get().strip(): reminders.append("Заполните организацию для проектного штампа.")
        if not self.project_code.get().strip(): reminders.append("Заполните шифр проекта для проектного штампа.")
        if not self.checked_by.get().strip(): reminders.append("Заполните поле «Проверил» для проектного штампа.")
        if not self.approved_by.get().strip(): reminders.append("Заполните поле «Утвердил» для проектного штампа.")
        return list(dict.fromkeys(blockers)), reminders

    def _show_input_check(self, blockers, reminders):
        self.results.delete("1.0","end")
        self.results.insert("end","ПРОВЕРКА ИСХОДНЫХ ДАННЫХ\n\n")
        if blockers:
            self.results.insert("end","Расчёт не запущен. Необходимо заполнить или исправить:\n")
            for item in blockers: self.results.insert("end",f"  • {item}\n")
        if reminders:
            self.results.insert("end","\nДля полного комплекта ППРк рекомендуется дополнить:\n")
            for item in reminders: self.results.insert("end",f"  • {item}\n")

    def _project(self, *, require_geometry=True):
        if require_geometry and (len(self.site_points)<3 or len(self.building_points)<3): raise ValueError("Нужно нанести границу площадки и контур здания минимум по трём точкам")
        all_loads=self._collect_loads()
        loads=all_loads if self.special_loads_enabled else []
        work_points=[replace(wp) for wp in self.work_points] if self.special_loads_enabled else []
        for number, wp in enumerate(work_points, 1):
            if type(wp.load_index) is not int or not 0 <= wp.load_index < len(loads):
                raise ValueError(f"Точка подачи {number}: назначенный груз отсутствует. Проверьте ведомость и назначение груза.")
        selected_ids = (
            [self.selected_unloading_proposal_id]
            if self.selected_unloading_proposal_id else []
        )
        project = ProjectInput(
            name=self.project_name.get().strip(),city=self.city.get().strip(),year=int(self.year.get()),author=self.author.get().strip(),email=self.email.get().strip(),
            pit_bottom_m=float(self.pit_bottom.get()),parapet_m=float(self.parapet.get()),
            site=SiteInput(
                boundary=self.site_points,
                building=self.building_points,
                restricted_zones=self.restricted_zones,
                unloading_zone=self.unloading_points,
                storage_zones=self.storage_zones,
                logistics_zones=deepcopy(self.__dict__.get("logistics_zones", [])),
                min_crane_to_building_m=float(self.min_distance.get()),
                max_crane_to_building_m=float(self.max_distance.get()),
                entrances=list(self.site_entrances),
                unloading_mode=self.unloading_mode,
                unloading_proposals=list(self.unloading_proposals),
                unloading_selection=UnloadingZoneSelection(
                    selected_ids,
                    bool(selected_ids) and bool(self.__dict__.get("unloading_selection_accepted", False)),
                    user_adjusted=any(
                        item.id in selected_ids and item.origin.value == "USER_ADJUSTED"
                        for item in self.unloading_proposals
                    ),
                ),
            ),
            loads=loads,work_points=work_points,priority=self.priority.get(),hours_per_day=float(self.hours.get()),utilization=float(self.utilization.get()),protective_screen_possible=self.screen_possible.get(),
            commercial_offer_present=self.commercial_offer.get(),commercial_offer_daily_cost=float(self.daily_cost.get()),source_plan_pdf=self.plan_pdf,source_section_pdf=self.section_pdf,
            plan_crop_box=self.plan_crop_box,section_crop_box=self.section_crop_box,
            plan_background_intensity=self._background_value(self.plan_background_intensity),section_background_intensity=self._background_value(self.section_background_intensity),
            floors=int(self.floors.get()),tie_ins_possible=self.tie_ins_possible.get(),tie_length_m=float(self.tie_length.get()),tie_angle_deg=float(self.tie_angle.get()),
            section_building_contour=self.section_building_points,
            restricted_zones_confirmed=self.no_restricted_confirmed.get() or bool(self.restricted_zones),
            loads_verified=self.loads_verified.get(),
            warning_acceptances=list(self.warning_acceptances),
            workflow_stage=self.workflow_stage,
            accepted_stage1_sha256=self.accepted_stage1_sha256,
            calculation_input_mode=self.__dict__.get(
                "calculation_input_mode", CalculationInputMode.STANDARD_AREA,
            ),
            standard_area_case=deepcopy(
                self.__dict__.get("standard_area_case", StandardAreaLoadCase()),
            ),
        )
        if self.origin_px and self.m_per_pixel:
            project.plan_origin_x_px = self.origin_px[0]
            project.plan_origin_y_px = self.origin_px[1]
            project.plan_m_per_pixel = self.m_per_pixel
        if self.section_origin_px and self.section_m_per_pixel:
            project.section_origin_x_px=self.section_origin_px[0]; project.section_origin_y_px=self.section_origin_px[1]
            project.section_axis_dx=self.section_axis[0]; project.section_axis_dy=self.section_axis[1]
            project.section_m_per_pixel=self.section_m_per_pixel
        project.organization=self.organization.get().strip(); project.project_code=self.project_code.get().strip()
        project.project_stage=self.project_stage.get().strip() or "ППРк"; project.checked_by=self.checked_by.get().strip(); project.approved_by=self.approved_by.get().strip()
        if self.warning_acceptances:
            input_hash=hashlib.sha256(self._project_snapshot(project).encode("utf-8")).hexdigest()
            project.warning_acceptances=current_warning_acceptances(self.warning_acceptances,input_hash)
        return project

    def run_calculation(self):
        if "recalculation" in self.__dict__:
            self._show_tab(4)
            return self.recalculation.recalculate_now()
        try:
            blockers,reminders=self._input_issues()
            if blockers:
                self._reset_calculation_results(); self._show_input_check(blockers,reminders)
                self.status.set("Расчёт не запущен: исправьте пункты проверки исходных данных.")
                messagebox.showwarning("Нужно дополнить исходные данные",f"Обнаружено обязательных пунктов: {len(blockers)}. Подробности показаны на вкладке расчёта.")
                return
            self._reset_calculation_results()
            project=self._project(); catalog=load_catalog(self.catalog_path,self.user_catalog_path); self.scenarios=optimize(project,catalog,3,2.0)
            self.report_page_order=None; self.report_excluded_pages.clear(); self.report_selection_var.set("Состав листов: полный комплект по умолчанию")
            self.results.delete("1.0","end")
            if self.scenarios and self.scenarios[0].status=="BLOCKED":
                self.results.insert("end","ПОДХОДЯЩИЙ ВАРИАНТ НЕ НАЙДЕН\n\nПочему расчёт не прошёл:\n")
                for text in self.scenarios[0].reasons: self.results.insert("end",f"  • {text}\n")
                if reminders:
                    self.results.insert("end","\nТакже дополните данные для полного ППРк:\n")
                    for text in reminders: self.results.insert("end",f"  • {text}\n")
                self.status.set("Подходящий вариант не найден. Причины и рекомендации показаны в расчёте.")
                messagebox.showwarning("Вариант не найден","Программа определила причины отказа. Они показаны на вкладке расчёта.")
                return
            run_id=f"GUI-{datetime.now().astimezone():%Y%m%dT%H%M%S}-{uuid4().hex[:8]}"
            created_at=datetime.now().astimezone().isoformat(timespec="seconds")
            try:
                catalog_v3=load_catalog_v3(self.catalog_v3_path)
                self.scenario_verifications=list(
                    verify_scenarios_v21(
                        project,
                        self.scenarios,
                        catalog_v3,
                        run_id=run_id,
                        created_at=created_at,
                    )
                )
            except Exception as exc:
                self.scenario_verifications=[
                    ScenarioVerificationV21(
                        index,
                        IntegrationStatus.EXPERT_REVIEW_REQUIRED,
                        False,
                        (f"V3_CATALOG_UNAVAILABLE: каталог V3 не загружен: {exc}",),
                        None,
                        None,
                    )
                    for index,_scenario in enumerate(self.scenarios)
                ]
            self.calculation_input_snapshot=self._project_snapshot(project)
            self._refresh_release_variant_choices()
            for i,s in enumerate(self.scenarios,1):
                self.results.insert("end",f"ВАРИАНТ {i}: {s.status}\n")
                for j,p in enumerate(s.placements,1):
                    sector=(f"; разрешённый сектор {_sector_text(p.allowed_sector_start_deg,p.allowed_sector_end_deg)}" if p.allowed_sector_start_deg is not None else "")
                    self.results.insert("end",f"  К{j} {p.model}: X={p.x:.1f}, Y={p.y:.1f}; рабочий вылет до {p.max_radius_m:.1f} м; монтажная стрела L={p.jib_length_m:.1f} м; высота крюка {p.required_hook_height_m:.1f} м; уровень стрелы {(p.jib_level_m or p.required_hook_height_m):.1f} м{sector}\n")
                    if p.tie_in_levels_m:
                        levels=", ".join(f"{value:.1f}" for value in p.tie_in_levels_m)
                        self.results.insert("end",f"    ПРИСТЁЖКИ: уровни {levels} м; дополнительных секций 5 м — {p.total_additional_sections}; принятая высота {p.accepted_crane_height_m:.1f} м; требуемая длина тяги {p.required_tie_length_m:.1f} м.\n")
                if s.joint_plan:
                    jp=s.joint_plan
                    self.results.insert("end",f"  СОВМЕСТНАЯ РАБОТА: оси {jp.axis_distance_m:.1f} м; общая зона {jp.overlap_area_m2:.1f} м²; горизонтальный разрыв ≥{jp.working_horizontal_clearance_m:.1f} м; оси стрел разнесены на {jp.vertical_separation_m:.1f} м ({jp.jib_structural_height_m:.1f} м стрела + 1.0 м зазор); защитный габарит башен {jp.tower_protection_radius_m:.1f}+{jp.tower_protection_radius_m:.1f}={jp.combined_tower_envelope_m:.1f} м; приоритет К{jp.priority_crane_index}.\n")
                    self.results.insert("end","  В общей зоне допускается один груз; второй кран ожидает вне зоны. Параметры перед настройкой координатной защиты сверить с паспортами.\n")
                if s.calendar_days is not None: self.results.insert("end",f"  Оценка: {s.calendar_days:.1f} календарных дней\n")
                self.results.insert("end",f"  Баланс подъёмов: {s.accounted_lifts} из {s.total_active_lifts}\n")
                if s.crane_work_hours:
                    self.results.insert("end","  Загрузка: "+", ".join(f"К{n+1} — {hours:.1f} ч" for n,hours in enumerate(s.crane_work_hours))+"\n")
                for text in s.warnings+s.reasons: self.results.insert("end",f"  • {text}\n")
                if i-1 < len(self.scenario_verifications):
                    self.results.insert("end",self._render_scenario_verification(self.scenario_verifications[i-1]))
                self.results.insert("end","\n")
            if reminders:
                self.results.insert("end","ДОПОЛНИТЬ ДЛЯ ПОЛНОГО ППРк:\n")
                for text in reminders: self.results.insert("end",f"  • {text}\n")
            self.status.set("Расчёт завершён. Проверьте условия каждого варианта.")
        except Exception as exc: messagebox.showerror("Расчёт не выполнен", _public_error(self, exc, "выполнить расчёт"))

    def preview_report_pages(self):
        temp = None
        try:
            if (
                self.__dict__.get("workflow_stage") is WorkflowStage.ARRANGEMENT
                and self._stage1_run is not None
                and self._stage1_run.variants
            ):
                variant_id = self._selected_stage1_variant_id()
                if variant_id is None:
                    raise ValueError("Выполните расчёт и выберите вариант для предпросмотра.")
                self._preview_stage1_variant(variant_id)
                return
            if not self.scenarios:
                self.run_calculation()
            inputs = self._current_release_inputs()
            fingerprint = release_fingerprint(*inputs)
            view = prepare_publishable_release(inputs, **self._release_stability_kwargs())
            temp = TemporaryDirectory(dir=writable_temp_root(), prefix="craneplan_preview_")
            preview_path = Path(temp.name) / "preview.pdf"
            self.status.set("Формируется предпросмотр полного ППРк…")
            self.update_idletasks()
            publish_release(preview_path, view, fingerprint, self._current_release_fingerprint, render=generate_report)
            from pypdf import PdfReader
            with preview_path.open("rb") as stream:
                titles = []
                for number, page in enumerate(PdfReader(stream).pages, 1):
                    lines = (page.extract_text() or "").strip().splitlines()
                    titles.append(lines[0][:100] if lines else f"Лист {number}")
            dialog = tk.Toplevel(self)
            dialog.title(f"Предпросмотр ППРк — {release_status_label(view.bundle.effective_status)}")
            dialog.geometry(f"{min(1080,self.winfo_screenwidth()-40)}x{min(720,self.winfo_screenheight()-80)}")
            dialog.transient(self)
            dialog.grab_set()
            left = ttk.Frame(dialog)
            left.pack(side="left", fill="y", padx=6, pady=6)
            tree = self._release_table(left, ("Стр.", "Физический лист"), 18, (45, 280))
            for i, title in enumerate(titles):
                tree.insert("", "end", iid=str(i), values=(i + 1, title))
            preview = ttk.Label(dialog, anchor="center")
            preview.pack(side="right", fill="both", expand=True)
            def show_selected(_event=None):
                selected = tree.selection()
                if selected:
                    image = render_page(preview_path, int(selected[0]), .7)
                    image.thumbnail((560, 620))
                    preview.photo = ImageTk.PhotoImage(image)
                    preview.configure(image=preview.photo)
            def close():
                dialog.destroy()
                temp.cleanup()
            ttk.Label(left, text="Порядок соответствует физическим ссылкам.\nСостав меняется на вкладках «Разделы» и «Приложения».",
                      wraplength=325).pack(anchor="w", pady=4)
            ttk.Label(left, textvariable=self.report_selection_var, wraplength=325).pack(anchor="w")
            ttk.Button(left, text="Закрыть", command=close).pack()
            tree.bind("<<TreeviewSelect>>", show_selected)
            dialog.protocol("WM_DELETE_WINDOW", close)
            tree.selection_set("0")
            self.preview_fingerprint = fingerprint
            self.report_selection_var.set(
                f"Предпросмотр актуален • {release_status_label(view.bundle.effective_status)} • {len(titles)} стр."
            )
            self._watch_preview_sources(fingerprint)
            self.status.set("Предпросмотр готов.")
        except Exception as exc:
            if temp is not None:
                temp.cleanup()
            messagebox.showerror("Предпросмотр не выполнен", _public_error(self, exc, "сформировать предпросмотр"))

    def save_and_report(self):
        accepted_project_dir = self.__dict__.get("_stage1_project_dir")
        if accepted_project_dir is None:
            return self._save_and_report_locked()
        opened_folder = self.__dict__.get("_current_project_folder")
        guarded_folders = [Path(accepted_project_dir)]
        if opened_folder is not None:
            guarded_folders.append(Path(opened_folder))
        try:
            with stage1_project_guards(*guarded_folders):
                return self._save_and_report_locked()
        except (OSError, ValueError) as exc:
            messagebox.showwarning(
                "Выпуск ППРк заблокирован",
                _public_error(self, exc, "сформировать ППРк"),
            )

    def _save_and_report_locked(self):
        try:
            if not self.scenarios:
                self.run_calculation()
            inputs = self._current_release_inputs()
            project, scenario, verification, index = inputs
            incomplete_requisites = find_incomplete_release_requisites(project)
            if incomplete_requisites and "release_vars" in self.__dict__:
                proceed = messagebox.askyesno(
                    "Незаполненные реквизиты ППРк",
                    format_preliminary_release_prompt(incomplete_requisites),
                    parent=self,
                )
                if not proceed:
                    if "release_tabs" in self.__dict__:
                        self.release_tabs.select(0)
                    self.status.set("Выпуск отменён: заполните или подтвердите реквизиты.")
                    return
                project.pprk_release = replace(
                    project.pprk_release,
                    status=ReleaseStatus.PRELIMINARY,
                )
                self.release_config = project.pprk_release
                if "release_status_var" in self.__dict__:
                    self.release_status_var.set(
                        release_status_label(ReleaseStatus.PRELIMINARY)
                    )
            fingerprint = release_fingerprint(*inputs)
            view = prepare_publishable_release(inputs, **self._release_stability_kwargs())
            saved_release_config = project.pprk_release
            if view.bundle.effective_status == ReleaseStatus.APPROVED:
                saved_release_config = bind_approved_revision(
                    project.pprk_release,
                    fingerprint=release_revision_fingerprint(*inputs),
                    approved_by=project.approved_by,
                    approved_at=datetime.now(timezone.utc).astimezone().isoformat(),
                )
            opened_folder = self.__dict__.get("_current_project_folder")
            folder = (
                Path(opened_folder)
                if opened_folder is not None
                else create_project_folder(self.project_root, project)
            )
            self._current_project_folder = folder
            accepted_project_dir = self.__dict__.get("_stage1_project_dir")
            if accepted_project_dir is not None and Path(accepted_project_dir).resolve() != folder.resolve():
                source_package = load_project_calculation_package(accepted_project_dir)
                target_package_path = folder / "calculation" / "accepted-package.json"
                if target_package_path.is_file():
                    target_package = load_project_calculation_package(folder)
                    source_identity = _accepted_package_identity(source_package)
                    target_identity = _accepted_package_identity(target_package)
                    if target_identity != source_identity:
                        raise ValueError(
                            "В папке проекта уже принят другой вариант. "
                            "Откройте проект заново перед выпуском ППРк."
                        )
            names = {ReleaseStatus.PRELIMINARY: "предварительный", ReleaseStatus.REVIEW: "на_проверку",
                     ReleaseStatus.COORDINATION: "на_согласование", ReleaseStatus.APPROVED: "утверждённый",
                     ReleaseStatus.PRODUCTION: "в_производство"}
            report = folder / "reports" / f"ППРк_{names[view.bundle.effective_status]}.pdf"
            for child in ("reports", "revisions", "sources"):
                (folder / child).mkdir(parents=True, exist_ok=True)
            sources = [project.source_plan_pdf, project.source_section_pdf,
                       *(doc.attachment_path for doc in project.pprk_release.external_documents)]
            if any(source and (Path(source).resolve() == report.resolve()
                               or (report.exists() and Path(source).exists() and report.samefile(source)))
                   for source in sources):
                raise ValueError("Исходный PDF совпадает с выходным файлом. Выберите отдельный исходный документ.")
            def stage_project(directory):
                saved = replace(project)
                saved.pprk_release = saved_release_config
                saved.app_version = APP_VERSION
                saved.engine_version = getattr(
                    verification.protocol,
                    "algorithm_version",
                    saved.engine_version,
                )
                saved.catalog_version = getattr(
                    verification.protocol,
                    "catalog_version",
                    saved.catalog_version,
                )
                saved.calculated_at = getattr(
                    verification.protocol,
                    "created_at",
                    saved.calculated_at,
                )
                saved.release_id = RELEASE_ID
                (directory / "sources").mkdir()
                (directory / "reports").mkdir()
                accepted_project_dir = self.__dict__.get("_stage1_project_dir")
                accepted_calculation = (
                    accepted_project_dir / "calculation"
                    if accepted_project_dir is not None else None
                )
                if accepted_calculation is not None and accepted_calculation.is_dir():
                    shutil.copytree(accepted_calculation, directory / "calculation")
                for key, role in (("source_plan_pdf", "план"), ("source_section_pdf", "разрез")):
                    source = getattr(project, key)
                    if source:
                        copied = copy_source_pdf(source, directory, role)
                        setattr(saved, key, str(folder / copied.relative_to(directory)))
                save_protocol_atomic(directory / "reports" / "calculation_protocol_v21.json", verification.protocol)
                self._persist_current_stability_protocol(directory)
                save_project(directory, saved, [s.to_dict() for s in self.scenarios], selected_scenario_index=index,
                             scenario_verifications=[v.to_dict() for v in self.scenario_verifications])
                return [(p, folder / p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()]

            publish_release(report, view, fingerprint, self._current_release_fingerprint,
                            render=generate_report, stage_files=stage_project)
            if saved_release_config is not project.pprk_release:
                self.release_config = saved_release_config
            self.report_path_var.set(f"Готово: {report}")
            self.status.set("Проект и PDF сохранены.")
            messagebox.showinfo("Готово", f"Проект сохранён:\n{folder}")
        except (ValueError, OSError) as exc:
            messagebox.showwarning("Выпуск ППРк заблокирован", _public_error(self, exc, "сформировать ППРк"))
        except Exception as exc:
            messagebox.showerror("Ошибка сохранения", _public_error(self, exc, "сохранить проект и PDF"))


    def destroy(self):
        if self.__dict__.get("_stability_cancel_event") is not None:
            self._stability_cancel_event.set()
        self._stability_revision = self.__dict__.get("_stability_revision", 0) + 1
        self._stability_event_queue = None
        stability_poll_job = self.__dict__.get("_stability_poll_job")
        if stability_poll_job is not None:
            try:
                self.after_cancel(stability_poll_job)
            except Exception:
                pass
            self._stability_poll_job = None
        if self._stage1_cancel_event is not None:
            self._stage1_cancel_event.set()
        self._stage1_revision += 1
        self._stage1_event_queue = None
        if self._stage1_poll_job is not None:
            try:
                self.after_cancel(self._stage1_poll_job)
            except Exception:
                pass
            self._stage1_poll_job = None
        if "recalculation" in self.__dict__:
            self.recalculation.shutdown()
        if "_calculation_executor" in self.__dict__:
            self._calculation_executor.shutdown(wait=False,cancel_futures=True)
        super().destroy()


def run():
    CranePlanApp().mainloop()
