import sys
import unittest
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "05_src"))

from crane_plan.app import CranePlanApp  # noqa: E402
import crane_plan.app as app_module  # noqa: E402
from crane_plan.engine import IntegrationStatus  # noqa: E402
from crane_plan.models import (  # noqa: E402
    Load, LogisticsZone, LogisticsZoneKind, LogisticsZoneOrigin, Placement, ProjectInput,
    RestrictedZone, RestrictedZoneKind, ScenarioResult, SiteInput, WorkPoint,
)
from crane_plan.zone_editor import ZoneEditorResult  # noqa: E402
from crane_plan.unloading_zone_presentation import build_unloading_zone_choices  # noqa: E402


from test_pprk_context import _fixture


def render_stub_pdf(path, *_args, **_kwargs):
    from reportlab.pdfgen.canvas import Canvas
    canvas = Canvas(str(path), invariant=1)
    canvas.drawString(50, 500, "Controlled publication test")
    canvas.showPage()
    canvas.save()
    return path


class FakeBooleanVar:
    def __init__(self, value=True, **_kwargs):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class FakeCombo:
    def __init__(self):
        self.values = ()

    def configure(self, **kwargs):
        self.values = tuple(kwargs["values"])


class FakeText:
    def __init__(self):
        self.content = ""

    def delete(self, *_args):
        self.content = ""

    def insert(self, _where, text):
        self.content += text


@dataclass(frozen=True)
class DummyProtocol:
    warning_acceptances: tuple = ()


@dataclass(frozen=True)
class DummyEngineResult:
    protocol: DummyProtocol


class AppEngineIntegrationTests(unittest.TestCase):
    def _manual_unloading_app(self):
        class Canvas:
            def __init__(self):
                self.lines = []
                self.ovals = []
                self.deleted = []

            def canvasx(self, value): return value
            def canvasy(self, value): return value
            def create_line(self, *points, **options):
                self.lines.append((points, options))
                return len(self.lines)
            def create_oval(self, *points, **options):
                self.ovals.append((points, options))
                return len(self.ovals)
            def delete(self, tag): self.deleted.append(tag)

        app = object.__new__(CranePlanApp)
        automatic = [(2.0, 2.0), (12.0, 2.0), (12.0, 8.0), (2.0, 8.0)]
        app.plan_pdf = object()
        app.image_scale = 1.0
        app.origin_px = (0.0, 0.0)
        app.m_per_pixel = 1.0
        app.canvas = Canvas()
        app.mode = "site"
        app.unloading_points = list(automatic)
        app.site_points = [(-100, -100), (100, -100), (100, 100), (-100, 100)]
        app.building_points = []
        app.restricted_zones = []
        app.storage_zones = []
        app.logistics_zones = []
        app._zone_edit_scenario = lambda: None
        app.contour_pixels = {
            "site": [], "building": [], "restricted": [],
            "unloading": list(automatic), "storage": [],
        }
        app.closed_contours = {"site", "building", "unloading"}
        app.unloading_mode = app_module.UnloadingMode.AUTOMATIC
        app.unloading_proposals = [SimpleNamespace(id="AUTO-1")]
        app.selected_unloading_proposal_id = "AUTO-1"
        app.unloading_selection_accepted = True
        app.status = FakeBooleanVar("")
        app._update_properties = lambda: None
        app._redraw_loaded_markup = lambda: setattr(app, "redrawn", True)
        app._mark_logistics_changed = lambda: setattr(app, "logistics_changed", True)
        app.redrawn = False
        app.logistics_changed = False
        return app, automatic

    def test_manual_unloading_first_click_starts_an_empty_draft(self):
        app, automatic = self._manual_unloading_app()

        app._start_manual_unloading_zone()
        app.on_canvas_click(SimpleNamespace(x=20, y=30))

        self.assertEqual(app.unloading_points, automatic)
        self.assertEqual(len(app._manual_unloading_draft_points), 1)
        self.assertEqual(len(app.contour_pixels["unloading"]), 1)
        self.assertEqual(len(app.canvas.lines), 0)
        self.assertEqual(len(app.canvas.ovals), 1)

    def test_real_plan_binding_does_not_invalidate_engineering_for_draft_points(self):
        app, _automatic = self._manual_unloading_app()
        app.plan_crop_active = False
        app._mark_calculation_changed = MagicMock()
        app._start_manual_unloading_zone()

        for x, y in ((20, 30), (35, 30), (35, 40)):
            app._on_plan_press(SimpleNamespace(x=x, y=y))

        app._mark_calculation_changed.assert_not_called()
        self.assertEqual(len(app._manual_unloading_draft_points), 3)

    def test_manual_unloading_requires_plan_calibration_before_opening_draft(self):
        app, automatic = self._manual_unloading_app()
        app.m_per_pixel = None

        with patch.object(app_module.messagebox, "showwarning") as warning:
            started = app._start_manual_unloading_zone()

        self.assertFalse(started)
        self.assertEqual(app.unloading_points, automatic)
        self.assertIsNone(app.__dict__.get("_manual_unloading_snapshot"))
        self.assertEqual(warning.call_args.args[0], "Сначала масштаб")

    def test_cancelling_manual_unloading_restores_automatic_selection(self):
        app, automatic = self._manual_unloading_app()
        original_pixels = list(app.contour_pixels["unloading"])
        app._start_manual_unloading_zone()
        app.on_canvas_click(SimpleNamespace(x=20, y=30))

        app._cancel_manual_unloading_zone()

        self.assertEqual(app.unloading_points, automatic)
        self.assertEqual(app.contour_pixels["unloading"], original_pixels)
        self.assertIn("unloading", app.closed_contours)
        self.assertEqual(app.selected_unloading_proposal_id, "AUTO-1")
        self.assertTrue(app.unloading_selection_accepted)
        self.assertIs(app.unloading_mode, app_module.UnloadingMode.AUTOMATIC)
        self.assertTrue(app.redrawn)

    def test_closing_manual_unloading_commits_only_the_new_polygon(self):
        app, _automatic = self._manual_unloading_app()
        proposals = app.unloading_proposals
        app._start_manual_unloading_zone()
        for x, y in ((20, 30), (35, 30), (35, 40)):
            app.on_canvas_click(SimpleNamespace(x=x, y=y))
        draft = list(app._manual_unloading_draft_points)

        app.finish_contour()

        self.assertEqual(len(app.unloading_points), 3)
        self.assertEqual(app.unloading_points, draft)
        self.assertIs(app.unloading_mode, app_module.UnloadingMode.MANUAL)
        self.assertIsNone(app.selected_unloading_proposal_id)
        self.assertFalse(app.unloading_selection_accepted)
        self.assertIs(app.unloading_proposals, proposals)
        self.assertIn("unloading", app.closed_contours)
        self.assertTrue(app.logistics_changed)

    def test_manual_commit_updates_canonical_unloading_and_preserves_assignments(self):
        app, _automatic = self._manual_unloading_app()
        old_zone = LogisticsZone(
            "ZONE-ACCEPTED", LogisticsZoneKind.UNLOADING,
            [(2, 2), (12, 2), (12, 8), (2, 8)],
            assigned_crane_slots=(1,), stage1_variant_id="VAR-1",
            origin=LogisticsZoneOrigin.GENERATED,
        )
        app.logistics_zones = [old_zone]
        app._zone_edit_scenario = lambda: None
        app.site_points = [(-100, -100), (100, -100), (100, 100), (-100, 100)]
        app.building_points = [(40, 20), (50, 20), (50, 30), (40, 30)]
        app.restricted_zones = []
        app.storage_zones = []
        app._start_manual_unloading_zone()
        for x, y in ((20, 30), (35, 30), (35, 40)):
            app.on_canvas_click(SimpleNamespace(x=x, y=y))

        self.assertTrue(app._commit_manual_unloading_zone())

        canonical = next(zone for zone in app.logistics_zones if zone.kind is LogisticsZoneKind.UNLOADING)
        self.assertEqual(canonical.polygon, app.unloading_points)
        self.assertEqual(canonical.id, "ZONE-ACCEPTED")
        self.assertEqual(canonical.assigned_crane_slots, (1,))
        self.assertEqual(canonical.stage1_variant_id, "VAR-1")
        self.assertIs(canonical.origin, LogisticsZoneOrigin.MANUAL)

    def test_invalid_manual_polygon_stays_a_draft_without_drawing_close_line(self):
        app, automatic = self._manual_unloading_app()
        app.site_points = [(-100, -100), (100, -100), (100, 100), (-100, 100)]
        app.building_points = []
        app.restricted_zones = []
        app.logistics_zones = []
        app._zone_edit_scenario = lambda: None
        app._start_manual_unloading_zone()
        for x, y in ((20, 30), (30, 30), (40, 30)):
            app.on_canvas_click(SimpleNamespace(x=x, y=y))
        line_count = len(app.canvas.lines)

        with patch.object(app_module.messagebox, "showwarning") as warning:
            app.finish_contour()

        self.assertEqual(app.unloading_points, automatic)
        self.assertIsNotNone(app._manual_unloading_snapshot)
        self.assertEqual(len(app.canvas.lines), line_count)
        warning.assert_called_once()

    def test_redraw_reprojects_active_draft_instead_of_restoring_saved_pixels(self):
        app, _automatic = self._manual_unloading_app()
        app.site_points = []
        app.building_points = []
        app.restricted_zones = []
        app.storage_zones = []
        app.logistics_zones = []
        app.site_entrances = []
        app.selected_unloading_proposal_id = None
        app.work_points = []
        app.calibration_points = []
        app._draw_selected_sozr = lambda: None
        app.canvas.create_polygon = lambda *_args, **_kwargs: 1
        app.canvas.create_text = lambda *_args, **_kwargs: 1
        app.canvas.tag_raise = lambda *_args: None
        app._redraw_loaded_markup = CranePlanApp._redraw_loaded_markup.__get__(app)
        app._start_manual_unloading_zone()
        app.on_canvas_click(SimpleNamespace(x=20, y=30))
        app.on_canvas_click(SimpleNamespace(x=35, y=30))
        app.image_scale = 2.0

        app._redraw_loaded_markup()

        self.assertEqual(app.contour_pixels["unloading"], [(40.0, 60.0), (70.0, 60.0)])
        self.assertEqual(len(app._manual_unloading_draft_points), 2)

    def test_manual_storage_commit_updates_canonical_zones_without_engineering_reset(self):
        app, _automatic = self._manual_unloading_app()
        app.mode = "storage"
        app.current_storage_points = [(20, -20), (30, -20), (30, -10), (20, -10)]
        app.contour_pixels["storage"] = [(20, 20), (30, 20), (30, 10), (20, 10)]
        app._mark_calculation_changed = MagicMock()

        app.finish_contour()

        storage = [zone for zone in app.logistics_zones if zone.kind is LogisticsZoneKind.STORAGE]
        self.assertEqual(len(storage), 1)
        self.assertEqual(storage[0].polygon, app.storage_zones[0])
        app._mark_calculation_changed.assert_not_called()
        self.assertTrue(app.logistics_changed)

    def _zone_edit_app(self):
        class Canvas:
            def delete(self, *_args): pass
            def create_polygon(self, *_args, **_kwargs): return 1
            def create_oval(self, *_args, **_kwargs): return 2
            def create_rectangle(self, *_args, **_kwargs): return 3
            def create_text(self, *_args, **_kwargs): return 4

        app = object.__new__(CranePlanApp)
        zone = LogisticsZone(
            "ZONE-1", LogisticsZoneKind.UNLOADING,
            [(10, 30), (24, 30), (24, 36), (10, 36)],
            assigned_crane_slots=(1,), stage1_variant_id="V1",
            profile_id="RIGID",
            vehicle_polygon=[(11, 31.7), (23, 31.7), (23, 34.3), (11, 34.3)],
        )
        scenario = ScenarioResult(
            "PASS", [Placement("C1", "Crane", 5, 25, [], 20, 35, jib_length_m=50)],
            [], [], routes=[object()], stage1_release_verified=True,
        )
        project = ProjectInput(
            "Object", "City", 2026, "", "", -3, 30,
            SiteInput(
                [(0, 0), (60, 0), (60, 50), (0, 50)],
                [(25, 10), (40, 10), (40, 25), (25, 25)],
                logistics_zones=[zone],
            ), [], [],
        )
        app.canvas = Canvas()
        app.logistics_zones = [zone]
        app.selected_logistics_zone_id = None
        app._stage1_run = None
        app.scenarios = [scenario]
        app.selected_release_index = 0
        app._zone_drag_handle = None
        app._zone_drag_start_world = None
        app._zone_drag_original = None
        app._zone_drag_preview = None
        app._zone_drag_validation = None
        app.origin_px = (0, 0)
        app.m_per_pixel = 1.0
        app.image_scale = 1.0
        app._world_to_canvas = lambda point: point
        app._canvas_world = lambda point: point
        app._project = lambda **_kwargs: project
        app._redraw_loaded_markup = lambda: None
        app._mark_logistics_changed = lambda: setattr(app, "logistics_changed", True)
        app.status = FakeBooleanVar("")
        app.unloading_points = []
        app.storage_zones = []
        return app, zone

    def test_zone_center_drag_and_corner_resize_save_without_resetting_stage1(self):
        app, zone = self._zone_edit_app()
        self.assertTrue(app._zone_edit_press((17, 33)))
        self.assertTrue(app._zone_edit_drag((20, 35)))
        self.assertTrue(app._zone_edit_release())
        self.assertEqual(zone.polygon[0], (13.0, 32.0))
        self.assertTrue(app.logistics_changed)
        self.assertEqual(app.scenarios[0].status, "PASS")

        self.assertTrue(app._zone_edit_press((27, 38)))
        app._zone_drag_handle = 2
        self.assertTrue(app._zone_edit_drag((33, 42)))
        self.assertTrue(app._zone_edit_release())
        self.assertEqual(zone.polygon[2], (33.0, 42.0))

    def test_application_zone_commit_persists_canonical_geometry_and_stales_stage2_confirmation(self):
        from copy import deepcopy
        from tempfile import TemporaryDirectory

        from crane_plan.project_io import load_project, save_project
        from crane_plan.stage2_logistics import (
            build_stage2_logistics_confirmation,
            stage2_confirmation_state,
        )

        project, scenario, _verification = _fixture()
        unloading = LogisticsZone(
            "UNLOAD-1", LogisticsZoneKind.UNLOADING,
            list(project.site.unloading_zone), (1,), "VAR-1",
            LogisticsZoneOrigin.USER_ADJUSTED,
        )
        storage = LogisticsZone(
            "STORE-1", LogisticsZoneKind.STORAGE,
            list(project.site.storage_zones[0]), (1,), "VAR-1",
            LogisticsZoneOrigin.USER_ADJUSTED,
        )
        project.site.logistics_zones = [unloading, storage]
        scenario.operation_assignment_slots = {"OP-W1-L1": 1}
        project.pprk_release.stage2_logistics_confirmation = build_stage2_logistics_confirmation(
            project, scenario, variant_id="VAR-1", stage1_sha256="a" * 64,
            confirmed_by="Инженер", confirmed_at="2026-11-24T12:00:00+03:00",
        )

        app = object.__new__(CranePlanApp)
        app.site_points = list(project.site.boundary)
        app.building_points = list(project.site.building)
        app.restricted_zones = list(project.site.restricted_zones)
        app.logistics_zones = deepcopy(project.site.logistics_zones)
        app.unloading_points = list(project.site.unloading_zone)
        app.storage_zones = [list(zone) for zone in project.site.storage_zones]
        app._zone_edit_scenario = lambda: scenario

        def current_project(**_kwargs):
            current = deepcopy(project)
            current.site.logistics_zones = deepcopy(app.logistics_zones)
            current.site.unloading_zone = list(app.unloading_points)
            current.site.storage_zones = deepcopy(app.storage_zones)
            return current

        app._project = current_project
        moved = [(x + 1.0, y) for x, y in unloading.polygon]
        app._set_canonical_unloading_zone(moved, origin=LogisticsZoneOrigin.MANUAL)
        project.site.logistics_zones = deepcopy(app.logistics_zones)
        project.site.unloading_zone = list(app.unloading_points)
        project.site.storage_zones = deepcopy(app.storage_zones)

        self.assertEqual(
            stage2_confirmation_state(
                project, scenario, variant_id="VAR-1", stage1_sha256="a" * 64,
            ),
            "STALE",
        )
        with TemporaryDirectory() as tmp:
            reopened = load_project(save_project(Path(tmp), project))
        canonical = next(
            zone for zone in reopened.site.logistics_zones
            if zone.kind is LogisticsZoneKind.UNLOADING
        )
        self.assertEqual(canonical.polygon, moved)
        self.assertEqual(reopened.site.unloading_zone, moved)

    def test_hard_invalid_zone_drag_reverts_and_escape_cancels_preview(self):
        app, zone = self._zone_edit_app()
        original = list(zone.polygon)
        app._zone_edit_press((17, 33))
        app._zone_edit_drag((-20, 33))
        self.assertFalse(app._zone_edit_release())
        self.assertEqual(zone.polygon, original)

        app._zone_edit_press((17, 33))
        app._zone_edit_drag((20, 35))
        app._cancel_zone_edit()
        self.assertEqual(zone.polygon, original)

    def test_overlapping_zone_hit_test_prefers_topmost_then_stable_identity(self):
        app, first = self._zone_edit_app()
        second = replace(first, id="ZONE-2")
        app.logistics_zones = [first, second]
        self.assertEqual(app._hit_test_logistics_zone((17, 33)), "ZONE-2")

    def test_entrance_click_snaps_to_boundary_and_generates_numbered_proposals(self):
        app = object.__new__(CranePlanApp)
        app.site_points = [(0, 0), (60, 0), (60, 50), (0, 50)]
        app.building_points = [(35, 20), (50, 20), (50, 35), (35, 35)]
        app.restricted_zones = []
        app.site_entrances = []
        app.unloading_proposals = []
        app.selected_unloading_proposal_id = None
        app.unloading_points = [(5, 5), (10, 5), (10, 8), (5, 8)]
        app.storage_zones = []
        app.logistics_zones = [LogisticsZone(
            "OLD-ZONE", LogisticsZoneKind.UNLOADING, list(app.unloading_points),
        )]
        app._zone_edit_scenario = lambda: None

        app._create_entrance_at((15, 2))

        self.assertEqual(app.site_entrances[0].point, (15.0, 0.0))
        self.assertTrue(app.unloading_proposals)
        self.assertEqual(app.selected_unloading_proposal_id, app.unloading_proposals[0].id)
        self.assertTrue(app.unloading_proposals[0].id.startswith("UNLOAD-ENT-1-"))
        canonical = next(zone for zone in app.logistics_zones if zone.kind is LogisticsZoneKind.UNLOADING)
        self.assertEqual(canonical.polygon, app.unloading_points)
        self.assertNotEqual(canonical.polygon, [(5, 5), (10, 5), (10, 8), (5, 8)])

    def test_storage_redraw_reprojects_open_draft_points(self):
        app, _automatic = self._manual_unloading_app()
        app.mode = "storage"
        app.current_storage_points = [(20, -20), (30, -20)]
        app.site_points = []
        app.building_points = []
        app.restricted_zones = []
        app.storage_zones = []
        app.logistics_zones = []
        app.site_entrances = []
        app.selected_unloading_proposal_id = None
        app.work_points = []
        app.calibration_points = []
        app._draw_selected_sozr = lambda: None
        app.canvas.create_polygon = lambda *_args, **_kwargs: 1
        app.canvas.create_text = lambda *_args, **_kwargs: 1
        app.canvas.tag_raise = lambda *_args: None
        app._redraw_loaded_markup = CranePlanApp._redraw_loaded_markup.__get__(app)
        app.image_scale = 2.0

        app._redraw_loaded_markup()

        self.assertEqual(app.contour_pixels["storage"], [(40.0, 40.0), (60.0, 40.0)])

    def test_adding_first_storage_zone_preserves_legacy_unloading_geometry(self):
        app, automatic = self._manual_unloading_app()
        app.logistics_zones = []
        app.storage_zones = []
        app._zone_edit_scenario = lambda: None

        app._append_canonical_storage_zone(
            [(20, -20), (30, -20), (30, -10), (20, -10)],
        )

        unloading = [
            zone for zone in app.logistics_zones
            if zone.kind is LogisticsZoneKind.UNLOADING
        ]
        self.assertEqual(len(unloading), 1)
        self.assertEqual(unloading[0].polygon, automatic)
        self.assertEqual(app.unloading_points, automatic)

    def test_unloading_commit_requires_an_active_manual_transaction(self):
        app, automatic = self._manual_unloading_app()
        app._manual_unloading_snapshot = None
        app._manual_unloading_draft_points = [(20, -20), (30, -20), (30, -10)]
        app.contour_pixels["unloading"] = [(20, 20), (30, 20), (30, 10)]

        self.assertFalse(app._commit_manual_unloading_zone())
        self.assertEqual(app.unloading_points, automatic)

    def test_zone_edit_prefers_accepted_release_scenario_over_preview_selection(self):
        accepted = SimpleNamespace(name="accepted-rank-2")
        preview = SimpleNamespace(candidate_id="rank-1", candidate=SimpleNamespace(name="preview-rank-1"))
        app = object.__new__(CranePlanApp)
        app._stage1_run = SimpleNamespace(variants=(preview,))
        app._selected_stage1_variant_id = lambda: "rank-1"
        app.scenarios = [accepted]
        app.selected_release_index = 0
        app._accepted_stage1_variant_id = "rank-2"

        self.assertIs(app._zone_edit_scenario(), accepted)

    def test_unloading_adjustment_stays_in_world_coordinates_and_marks_user_edit(self):
        app = object.__new__(CranePlanApp)
        app.site_points = [(0, 0), (60, 0), (60, 50), (0, 50)]
        app.building_points = [(35, 20), (50, 20), (50, 35), (35, 35)]
        app.restricted_zones = []
        app.site_entrances = []
        app.unloading_proposals = []
        app.selected_unloading_proposal_id = None
        app.unloading_points = []
        app._create_entrance_at((15, 2))

        adjusted = app._adjust_selected_unloading((16.0, 14.0), 24.0, 8.0, 0.0)

        self.assertEqual(adjusted.origin.value, "USER_ADJUSTED")
        self.assertEqual(app.unloading_points, adjusted.working_polygon)
        self.assertAlmostEqual(min(x for x, _ in adjusted.working_polygon), 4.0)
        self.assertAlmostEqual(max(x for x, _ in adjusted.working_polygon), 28.0)

    def test_selecting_unchanged_generated_unloading_zone_does_not_revalidate_as_manual_edit(self):
        app = object.__new__(CranePlanApp)
        app.site_points = [(0, 0), (60, 0), (60, 50), (0, 50)]
        app.building_points = [(35, 20), (50, 20), (50, 35), (35, 35)]
        app.restricted_zones = []
        app.site_entrances = []
        app.unloading_proposals = []
        app.selected_unloading_proposal_id = None
        app.unloading_points = []
        app._create_entrance_at((15.1234567, 2))
        proposal = app.unloading_proposals[0]
        exact_center = (
            sum(x for x, _ in proposal.working_polygon) / len(proposal.working_polygon),
            sum(y for _, y in proposal.working_polygon) / len(proposal.working_polygon),
        )
        center = tuple(float(f"{value:g}") for value in exact_center)

        selected = app._apply_unloading_selection(
            proposal.id,
            center,
            proposal.working_length_m,
            proposal.working_width_m,
            proposal.orientation_deg,
        )

        self.assertIs(selected, proposal)
        self.assertEqual(selected.origin.value, "GENERATED")
        self.assertEqual(app.selected_unloading_proposal_id, proposal.id)
        self.assertEqual(app.unloading_points, proposal.working_polygon)
        self.assertTrue(app.unloading_selection_accepted)

    def test_readable_choice_selects_original_proposal_id_or_manual_polygon(self):
        app = object.__new__(CranePlanApp)
        app.site_points = [(0, 0), (60, 0), (60, 50), (0, 50)]
        app.building_points = [(35, 20), (50, 20), (50, 35), (35, 35)]
        app.restricted_zones = []
        app.site_entrances = []
        app.unloading_proposals = []
        app.selected_unloading_proposal_id = None
        app.unloading_points = []
        app.closed_contours = set()
        app.logistics_zones = []
        app.storage_zones = []
        app._zone_edit_scenario = lambda: None
        app._create_entrance_at((15, 2))
        proposal = app.unloading_proposals[0]
        manual = [(30, 5), (40, 5), (40, 10), (30, 10)]
        automatic_choice, manual_choice = build_unloading_zone_choices(
            (proposal,), manual, app.site_entrances,
        )

        selected = app._apply_unloading_choice(
            automatic_choice,
            (
                sum(x for x, _ in proposal.working_polygon) / 4,
                sum(y for _, y in proposal.working_polygon) / 4,
            ),
            proposal.working_length_m,
            proposal.working_width_m,
            proposal.orientation_deg,
        )
        self.assertIs(selected, proposal)
        self.assertEqual(app.selected_unloading_proposal_id, proposal.id)

        selected = app._apply_unloading_choice(manual_choice, (0, 0), 1, 1, 0)
        self.assertIs(selected, manual_choice)
        self.assertIsNone(app.selected_unloading_proposal_id)
        self.assertEqual(app.unloading_points, manual)
        self.assertIs(app.unloading_mode, app_module.UnloadingMode.MANUAL)

    def test_automatic_choice_after_manual_sets_mode_and_canonical_geometry_together(self):
        app = object.__new__(CranePlanApp)
        app.site_points = [(0, 0), (60, 0), (60, 50), (0, 50)]
        app.building_points = [(35, 20), (50, 20), (50, 35), (35, 35)]
        app.restricted_zones = []
        app.site_entrances = []
        app.unloading_proposals = []
        app.selected_unloading_proposal_id = None
        app.unloading_points = []
        app.storage_zones = []
        app.logistics_zones = []
        app.closed_contours = set()
        app.unloading_mode = app_module.UnloadingMode.MANUAL
        app._zone_edit_scenario = lambda: None
        app._create_entrance_at((15, 2))
        proposal = app.unloading_proposals[0]
        choice = build_unloading_zone_choices((proposal,), (), app.site_entrances)[0]

        app._apply_unloading_choice(
            choice,
            tuple(sum(value[index] for value in proposal.working_polygon) / 4 for index in (0, 1)),
            proposal.working_length_m,
            proposal.working_width_m,
            proposal.orientation_deg,
        )

        self.assertIs(app.unloading_mode, app_module.UnloadingMode.AUTOMATIC)
        canonical = next(zone for zone in app.logistics_zones if zone.kind is LogisticsZoneKind.UNLOADING)
        self.assertEqual(canonical.polygon, proposal.working_polygon)
        self.assertEqual(canonical.profile_id, proposal.profile_id)

    def test_choice_preview_highlights_polygon_without_selecting_it(self):
        class Canvas:
            def __init__(self): self.polygons = []
            def delete(self, *_args): pass
            def create_polygon(self, *coordinates, **options):
                self.polygons.append((coordinates, options))

        app = object.__new__(CranePlanApp)
        app.canvas = Canvas()
        app.selected_unloading_proposal_id = "ORIGINAL"
        app._world_to_canvas = lambda point: point
        choice = build_unloading_zone_choices(
            (), [(1, 2), (5, 2), (5, 6), (1, 6)], (),
        )[0]

        app._preview_unloading_choice(choice)

        self.assertEqual(app.selected_unloading_proposal_id, "ORIGINAL")
        self.assertEqual(app.canvas.polygons[0][0], (1, 2, 5, 2, 5, 6, 1, 6))
        self.assertEqual(app.canvas.polygons[0][1]["tags"], "unloading_choice_preview")

    def test_low_vector_pdf_is_loaded_as_manual_background(self):
        app = object.__new__(CranePlanApp)
        app.plan_pdf = None
        app.plan_label = MagicMock()
        app.status = MagicMock()
        app._mark_calculation_changed = MagicMock()
        app._clear_plan_geometry = MagicMock()
        app._show_plan = MagicMock()
        app._update_properties = MagicMock()
        inspection = SimpleNamespace(
            likely_vector=False,
            pages=1,
            vector_lines=0,
            vector_rects=0,
            text_chars=0,
        )

        with (
            patch.object(app_module.filedialog, "askopenfilename", return_value="C:/tmp/scan.pdf"),
            patch.object(app_module, "inspect_pdf", return_value=inspection),
            patch.object(app_module.messagebox, "showerror") as showerror,
            patch.object(app_module.messagebox, "showwarning") as showwarning,
        ):
            app.choose_plan()

        self.assertEqual(app.plan_pdf, "C:/tmp/scan.pdf")
        app._show_plan.assert_called_once_with()
        showerror.assert_not_called()
        showwarning.assert_called_once()
        self.assertIn("ручн", showwarning.call_args.args[1].lower())

    def test_user_can_select_warning_and_acceptance_enters_protocol(self):
        app = object.__new__(CranePlanApp)
        app.scenarios = [ScenarioResult("PASS_WITH_CONDITIONS", [], [], ["первое", "второе"])]
        protocol = DummyProtocol()
        app.scenario_verifications = [
            app_module.ScenarioVerificationV21(
                0, IntegrationStatus.VERIFIED_WITH_CONDITIONS, True, (),
                DummyEngineResult(protocol), protocol,
            )
        ]
        app.selected_release_index = 0
        app.release_variant_var = FakeBooleanVar("Вариант 1 — VERIFIED_WITH_CONDITIONS")
        app.release_variant_combo = FakeCombo()
        app.calculation_input_snapshot = '{"project":"same"}'
        app.warning_acceptances = []
        app.status = FakeBooleanVar("")
        app._draw_selected_sozr = lambda: None
        with (
            patch.object(app_module.simpledialog, "askinteger", return_value=2),
            patch.object(app_module.simpledialog, "askstring", return_value=""),
        ):
            app.accept_selected_warning()
        self.assertEqual(len(app.warning_acceptances), 1)
        self.assertEqual(app.scenario_verifications[0].status, IntegrationStatus.EXPERT_REVIEW_REQUIRED)
        self.assertTrue(app.scenario_verifications[0].release_allowed)
        self.assertEqual(len(app.scenario_verifications[0].protocol.warning_acceptances), 1)
    def test_finishing_restricted_contour_adds_only_saved_typed_zone(self):
        class FakeCanvas:
            def create_line(self, *_args, **_kwargs):
                return 1

            def delete(self, *_args, **_kwargs):
                return None

        app = object.__new__(CranePlanApp)
        app.mode = "restricted"
        app.canvas = FakeCanvas()
        app.contour_pixels = {"restricted": [(0, 0), (4, 0), (4, 3)]}
        app.current_zone_points = [(0, 0), (4, 0), (4, 3)]
        app.restricted_zones = []
        app.origin_px = None
        app.m_per_pixel = None
        app.selected_restricted_zone_id = None
        app.status = FakeBooleanVar("")
        app._refresh_zone_table = lambda: None
        saved = RestrictedZone(
            "zone-1", "ЛЭП", RestrictedZoneKind.HEIGHT_OBSTACLE,
            [(0, 0), (4, 0), (4, 3)], 12.0,
        )

        with patch.object(app_module, "edit_restricted_zone", return_value=ZoneEditorResult(saved, False)):
            app.finish_contour()

        self.assertEqual(app.restricted_zones, [saved])
        self.assertEqual(app.current_zone_points, [])

        app.contour_pixels["restricted"] = [(0, 0), (1, 0), (1, 1)]
        app.current_zone_points = [(0, 0), (1, 0), (1, 1)]
        with patch.object(app_module, "edit_restricted_zone", return_value=ZoneEditorResult(None, True)):
            app.finish_contour()

        self.assertEqual(app.restricted_zones, [saved])
        self.assertEqual(app.current_zone_points, [])

    def test_project_snapshot_detects_any_input_change_before_release(self):
        first = ProjectInput(
            "Дом", "Москва", 2026, "", "", -3, 27,
            SiteInput([(-10,-10),(10,-10),(10,10),(-10,10)], [(1,-1),(3,-1),(3,1),(1,1)]),
            [Load("Груз",1000,100,1,1,1)], [WorkPoint(2,0,20,0)], loads_verified=True,
        )
        changed = ProjectInput(**{**first.__dict__, "parapet_m": 28})
        app = object.__new__(CranePlanApp)
        app.calculation_input_snapshot = CranePlanApp._project_snapshot(first)
        self.assertTrue(app._calculation_is_current(first))
        self.assertFalse(app._calculation_is_current(changed))

    def test_preview_blocks_expert_status_without_protocol_before_report_generation(self):
        project, selected, verified = _fixture()
        first = ScenarioResult("PASS", [], [], [])
        verifications = [verified, app_module.ScenarioVerificationV21(
            1, IntegrationStatus.EXPERT_REVIEW_REQUIRED, False, ("проверить",), None, None
        )]
        app = object.__new__(CranePlanApp)
        app.scenarios = [first, selected]
        app.scenario_verifications = verifications
        app.selected_release_index = 1
        app.release_variant_var = FakeBooleanVar("Вариант 2 — EXPERT_REVIEW_REQUIRED")
        app._project = lambda: project
        app._calculation_is_current = lambda _project: True
        app.status = FakeBooleanVar("")
        app.update_idletasks = lambda: None
        calls = []

        def stop_after_generation(path, project, scenarios, **kwargs):
            calls.append((path, project, scenarios, kwargs))
            raise RuntimeError("stop after report boundary")

        with (
            patch.object(app_module, "generate_report", side_effect=stop_after_generation),
            patch.object(app_module.messagebox, "showerror") as showerror,
        ):
            app.preview_report_pages()

        self.assertEqual(calls, [])
        self.assertEqual(showerror.call_args.args[0], "Предпросмотр не выполнен")
        self.assertIn("протокол", showerror.call_args.args[1].lower())

    def test_save_is_blocked_before_files_for_expert_status(self):
        project, scenario, verified = _fixture()
        expert = replace(verified,
            status=IntegrationStatus.EXPERT_REVIEW_REQUIRED,
            release_allowed=False,
            messages=("LOGISTICS_SOURCE_REQUIRED: нанесите склад.",),
            protocol=None,
        )
        app = object.__new__(CranePlanApp)
        app.scenarios = [scenario]
        app.scenario_verifications = [expert]
        app.selected_release_index = 0
        app.release_variant_var = FakeBooleanVar("Вариант 1 — EXPERT_REVIEW_REQUIRED")
        app._project = lambda: project
        app.calculation_input_snapshot = app._project_snapshot(project)
        warnings = []
        with patch.object(app_module.messagebox, "showwarning", side_effect=lambda title, text: warnings.append((title, text))):
            app.save_and_report()
        self.assertEqual(len(warnings), 1)
        self.assertIn("эксперт", warnings[0][1].lower())

    def test_verified_save_uses_only_selected_scenario_and_persists_protocol(self):
        project, selected, verified = _fixture()
        first = ScenarioResult("PASS", [], [], [])
        protocol = verified.protocol
        summaries = [verified, app_module.ScenarioVerificationV21(
            1, verified.status, True, (), verified.engine_result, protocol
        )]
        app = object.__new__(CranePlanApp)
        app.scenarios = [first, selected]
        app.scenario_verifications = summaries
        app.selected_release_index = 1
        app.release_variant_var = FakeBooleanVar("Вариант 2 — VERIFIED")
        app._project = lambda: project
        app.calculation_input_snapshot = CranePlanApp._project_snapshot(project)
        app.plan_pdf = ""
        app.section_pdf = ""
        app.report_page_order = None
        app.report_excluded_pages = set()
        app.report_path_var = FakeBooleanVar("")
        app.status = FakeBooleanVar("")
        events = []
        save_errors = []
        test_temp_root = ROOT / "tmp" / "test-temp"
        test_temp_root.mkdir(parents=True, exist_ok=True)
        with __import__("tempfile").TemporaryDirectory(dir=test_temp_root) as tmp:
            app.project_root = Path(tmp)
            app.preview_fingerprint = "previous"
            project.pprk_release.title = "Изменено после предпросмотра"
            def render(path, _project, scenarios, *, bundle, **_kwargs):
                self.assertEqual(dict(bundle.sheet("service.title").fields)["title"], "Изменено после предпросмотра")
                events.append("report")
                render_stub_pdf(path)
                return path
            with (
                patch.object(app_module, "save_project") as save_project_mock,
                patch.object(app_module, "generate_report", side_effect=render) as report_mock,
                patch.object(app_module, "save_protocol_atomic", side_effect=lambda *_args, **_kwargs: events.append("protocol")) as protocol_mock,
                patch.object(app_module.messagebox, "showinfo"),
                patch.object(app_module.messagebox, "showerror", side_effect=lambda title, text: save_errors.append((title, text))),
            ):
                app.save_and_report()
        self.assertEqual(save_errors, [])
        saved_scenarios = save_project_mock.call_args.args[2]
        self.assertEqual(len(saved_scenarios), 2)
        self.assertEqual(save_project_mock.call_args.kwargs["selected_scenario_index"], 1)
        self.assertEqual(len(save_project_mock.call_args.kwargs["scenario_verifications"]), 2)
        self.assertEqual(report_mock.call_args.args[2], [selected])
        protocol_mock.assert_called_once()
        self.assertIn("report", events)

    def test_failed_protocol_save_preserves_previous_pdf(self):
        project, scenario, verification = _fixture()
        app = object.__new__(CranePlanApp)
        app.scenarios = [scenario]
        app.scenario_verifications = [verification]
        app.selected_release_index = 0
        app._project = lambda: project
        app.calculation_input_snapshot = app._project_snapshot(project)
        with __import__("tempfile").TemporaryDirectory() as tmp:
            app.project_root = Path(tmp)
            folder = app_module.create_project_folder(tmp, project)
            prior = folder / "reports" / "ППРк_предварительный.pdf"
            prior.write_bytes(b"previous")
            with (
                patch.object(app_module, "generate_report", side_effect=render_stub_pdf),
                patch.object(app_module, "save_protocol_atomic", side_effect=OSError("Ошибка записи протокола")),
                patch.object(app_module.messagebox, "showwarning"),
                patch.object(app_module.messagebox, "showerror"),
            ):
                app.save_and_report()
            self.assertEqual(prior.read_bytes(), b"previous")

    def test_variant_verification_index_mismatch_is_rejected(self):
        project, scenario, verification = _fixture()
        app = object.__new__(CranePlanApp)
        app.scenarios = [scenario, scenario]
        app.scenario_verifications = [verification, verification]
        app.selected_release_index = 1
        app._project = lambda: project
        app.calculation_input_snapshot = app._project_snapshot(project)
        with self.assertRaisesRegex(ValueError, "вариант"):
            app._current_release_inputs()

    def test_run_calculation_verifies_every_legacy_scenario_and_selects_release_variant(self):
        app = object.__new__(CranePlanApp)
        scenario = SimpleNamespace(
            status="PASS",
            placements=[],
            joint_plan=None,
            calendar_days=None,
            accounted_lifts=0,
            total_active_lifts=0,
            crane_work_hours=[],
            warnings=[],
            reasons=[],
        )
        verification = SimpleNamespace(
            status=IntegrationStatus.VERIFIED,
            release_allowed=True,
            messages=(),
            engine_result=None,
            protocol=None,
        )
        app._input_issues = lambda: ([], [])
        app._project = lambda: SimpleNamespace(to_dict=lambda: {"project": "run"})
        app.catalog_path = Path("legacy.json")
        app.user_catalog_path = Path("user.json")
        app.catalog_v3_path = Path("v3.json")
        app.scenarios = [object()]
        app.scenario_verifications = [object()]
        app.selected_release_index = 0
        app.release_variant_var = FakeBooleanVar("")
        app.release_variant_combo = FakeCombo()
        app.report_page_order = [0]
        app.report_excluded_pages = {0}
        app.report_selection_var = FakeBooleanVar("")
        app.results = FakeText()
        app.status = FakeBooleanVar("")
        with (
            patch.object(app_module, "load_catalog", return_value=(object(),)) as load_catalog_mock,
            patch.object(app_module, "optimize", return_value=[scenario]),
            patch.object(app_module, "load_catalog_v3", return_value=(object(),)),
            patch.object(app_module, "verify_scenarios_v21", return_value=(verification,)) as verify_all,
        ):
            app.run_calculation()

        self.assertEqual(app.scenarios, [scenario])
        self.assertEqual(app.scenario_verifications, [verification])
        self.assertEqual(app.selected_release_index, 0)
        self.assertIn("НЕЗАВИСИМАЯ ПРОВЕРКА", app.results.content)
        load_catalog_mock.assert_called_once_with(app.catalog_path, app.user_catalog_path)
        verify_all.assert_called_once()

    def test_missing_v3_catalog_keeps_legacy_scenario_for_expert_review(self):
        app = object.__new__(CranePlanApp)
        scenario = SimpleNamespace(
            status="PASS", placements=[], joint_plan=None, calendar_days=None,
            accounted_lifts=0, total_active_lifts=0, crane_work_hours=[], warnings=[], reasons=[],
        )
        app._input_issues = lambda: ([], [])
        app._project = lambda: SimpleNamespace(to_dict=lambda: {"project": "missing-catalog"})
        app.catalog_path = Path("legacy.json")
        app.user_catalog_path = Path("user.json")
        app.catalog_v3_path = Path("missing-v3.json")
        app.scenarios = []
        app.scenario_verifications = []
        app.selected_release_index = None
        app.release_variant_var = FakeBooleanVar("")
        app.release_variant_combo = FakeCombo()
        app.report_page_order = None
        app.report_excluded_pages = set()
        app.report_selection_var = FakeBooleanVar("")
        app.results = FakeText()
        app.status = FakeBooleanVar("")
        with (
            patch.object(app_module, "load_catalog", return_value=(object(),)),
            patch.object(app_module, "optimize", return_value=[scenario]),
            patch.object(app_module, "load_catalog_v3", side_effect=FileNotFoundError("missing")),
        ):
            app.run_calculation()
        self.assertEqual(app.scenarios, [scenario])
        self.assertEqual(app.scenario_verifications[0].status, IntegrationStatus.EXPERT_REVIEW_REQUIRED)
        self.assertIn("V3_CATALOG_UNAVAILABLE", app.scenario_verifications[0].messages[0])

    def test_reset_calculation_results_clears_stale_selection_and_combo(self):
        app = object.__new__(CranePlanApp)
        app.scenarios = [object()]
        app.scenario_verifications = [object()]
        app.selected_release_index = 0
        app.release_variant_var = FakeBooleanVar("Вариант 1")
        app.release_variant_combo = FakeCombo()

        app._reset_calculation_results()

        self.assertEqual(app.scenarios, [])
        self.assertEqual(app.scenario_verifications, [])
        self.assertIsNone(app.selected_release_index)
        self.assertEqual(app.release_variant_var.get(), "")
        self.assertEqual(app.release_variant_combo.values, ())

    def test_refresh_release_choices_selects_first_releasable_variant(self):
        app = object.__new__(CranePlanApp)
        app.scenario_verifications = [
            SimpleNamespace(status=IntegrationStatus.EXPERT_REVIEW_REQUIRED, release_allowed=False),
            SimpleNamespace(status=IntegrationStatus.VERIFIED_WITH_CONDITIONS, release_allowed=True),
        ]
        app.release_variant_var = FakeBooleanVar("")
        app.release_variant_combo = FakeCombo()

        app._refresh_release_variant_choices()

        self.assertEqual(app.selected_release_index, 1)
        self.assertEqual(app._selected_release_index(), 1)
        self.assertEqual(len(app.release_variant_combo.values), 2)
        self.assertIn("Вариант 2", app.release_variant_var.get())

    def test_refresh_release_choices_never_exposes_internal_verification_codes(self):
        app = object.__new__(CranePlanApp)
        statuses = (
            IntegrationStatus.VERIFIED,
            IntegrationStatus.VERIFIED_WITH_CONDITIONS,
            IntegrationStatus.EXPERT_REVIEW_REQUIRED,
            IntegrationStatus.REJECTED,
        )
        app.scenario_verifications = [
            SimpleNamespace(status=status, release_allowed=True) for status in statuses
        ]
        app.release_variant_var = FakeBooleanVar("")
        app.release_variant_combo = FakeCombo()

        app._refresh_release_variant_choices()

        self.assertEqual(
            app.release_variant_combo.values,
            (
                "Вариант 1 — Проверен",
                "Вариант 2 — Проверен с условиями",
                "Вариант 3 — Требуется экспертная проверка",
                "Вариант 4 — Отклонён",
            ),
        )
        visible = "\n".join(app.release_variant_combo.values)
        for status in statuses:
            self.assertNotIn(status.value, visible)

    def test_render_verification_includes_measured_values_and_protocol_identity(self):
        checks = (
            SimpleNamespace(code="REACH", measured_value=25.0, limit=60.0, units="m", operation_id="OP-W1-L1"),
            SimpleNamespace(code="CAPACITY_INSUFFICIENT", measured_value=1300.0, limit=6000.0, units="kg", operation_id="OP-W1-L1"),
            SimpleNamespace(code="HEIGHT", measured_value=24.4, limit=44.4, units="m", operation_id="OP-W1-L1"),
        )
        placement = SimpleNamespace(configuration_id="LIEBHERR-130-ECB-6-60-V3")
        solution = SimpleNamespace(stages=(SimpleNamespace(placements=(placement,)),))
        protocol = SimpleNamespace(input_sha256="a" * 64, result_sha256="b" * 64, run_id="RUN-1")
        verification = SimpleNamespace(
            status=IntegrationStatus.VERIFIED,
            messages=(),
            engine_result=SimpleNamespace(
                verification=SimpleNamespace(checks=checks),
                protocol=protocol,
                accepted_solution=solution,
            ),
            protocol=protocol,
        )

        text = CranePlanApp._render_scenario_verification(object.__new__(CranePlanApp), verification)

        self.assertIn("ПРОВЕРЕН", text)
        self.assertIn("LIEBHERR-130-ECB-6-60-V3", text)
        self.assertIn("OP-W1-L1", text)
        self.assertIn("25", text)
        self.assertIn("6000", text)
        self.assertIn("4700", text)
        self.assertIn("24.4", text)
        self.assertIn("20", text)
        self.assertIn("RUN-1", text)
        self.assertIn("a" * 64, text)
        self.assertIn("b" * 64, text)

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
