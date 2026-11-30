"""Headless tests of the same release boundary used by the report tab."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import pytest

import crane_plan.pprk_release_workflow as app
from crane_plan.app import CranePlanApp
from crane_plan.models import (
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    WarningAcceptance,
)
from crane_plan.pprk_models import PPRKReleaseConfig, ApprovalSlot, ExternalDocument, ReleaseStatus, TemplateOverride
from test_pprk_context import _fixture


def test_prefill_preliminary_release_maps_project_identity_and_selected_cranes():
    project, _scenario, _verification = _fixture()
    project.name = "Реконструкция корпуса"
    project.author = "Иванов Иван Иванович"
    project.organization = 'ООО "Кранстрой"'
    project.project_code = "РК-2026-ППРк"
    project.city = "Москва"
    project.year = 2026
    project.pprk_release = PPRKReleaseConfig(object_address="")

    result = app.prefill_preliminary_release(
        project,
        ("LIEBHERR-130-ECB", "LIEBHERR-130-ECB", "LIEBHERR-125-ECB", ""),
    )

    assert result.title == "Реконструкция корпуса"
    assert result.developer_name == "Иванов Иван Иванович"
    assert result.developer_organization == 'ООО "Кранстрой"'
    assert result.project_code == "РК-2026-ППРк"
    assert result.issue_city == "Москва"
    assert result.issue_year == 2026
    assert result.lifting_equipment_type == "LIEBHERR-130-ECB, LIEBHERR-125-ECB"
    assert result.object_address == ""


def test_prefill_preliminary_release_preserves_manual_values():
    project, _scenario, _verification = _fixture()
    project.name = "Название из карточки"
    project.author = "Автор из карточки"
    project.organization = "Организация из карточки"
    project.project_code = "КОД-КАРТОЧКИ"
    project.city = "Город из карточки"
    project.year = 2026
    project.pprk_release = PPRKReleaseConfig(
        title="Ручное название",
        object_address="Ручной адрес",
        lifting_equipment_type="Ручной тип крана",
        developer_organization="Ручная организация",
        project_code="РУЧНОЙ-КОД",
        developer_name="Ручной автор",
        issue_city="Ручной город",
        issue_year=2030,
    )

    result = app.prefill_preliminary_release(project, ("Другая модель",))

    assert result.title == "Ручное название"
    assert result.object_address == "Ручной адрес"
    assert result.lifting_equipment_type == "Ручной тип крана"
    assert result.developer_organization == "Ручная организация"
    assert result.project_code == "РУЧНОЙ-КОД"
    assert result.developer_name == "Ручной автор"
    assert result.issue_city == "Ручной город"
    assert result.issue_year == 2030


def test_prefill_preliminary_release_updates_previous_generated_crane_type_only():
    project, _scenario, _verification = _fixture()
    project.pprk_release = PPRKReleaseConfig(
        lifting_equipment_type="Crane A",
        auto_lifting_equipment_type="Crane A",
    )

    refreshed = app.prefill_preliminary_release(project, ("Crane B", "Crane C"))

    assert refreshed.lifting_equipment_type == "Crane B, Crane C"
    assert refreshed.auto_lifting_equipment_type == "Crane B, Crane C"

    project.pprk_release = replace(
        refreshed,
        lifting_equipment_type="Ручное обозначение крана",
    )
    manual = app.prefill_preliminary_release(project, ("Crane D",))
    assert manual.lifting_equipment_type == "Ручное обозначение крана"
    assert manual.auto_lifting_equipment_type == "Crane B, Crane C"


def test_release_fingerprint_ignores_runtime_but_not_engineering_checks():
    project, scenario, verification = _fixture()
    verification.protocol.duration_seconds = 0.25
    original_duration = verification.protocol.duration_seconds
    baseline = app.release_fingerprint(project, scenario, verification, 0)

    slower = deepcopy(verification)
    slower.protocol.duration_seconds = original_duration + 17.0
    slower.engine_result.protocol.duration_seconds = original_duration + 17.0

    assert app.release_fingerprint(project, scenario, slower, 0) == baseline
    assert verification.protocol.duration_seconds == original_duration

    changed = deepcopy(verification)
    changed_check = replace(changed.engine_result.verification.checks[0], measured_value=12345.0)
    changed_report = replace(
        changed.engine_result.verification,
        checks=(changed_check, *changed.engine_result.verification.checks[1:]),
    )
    changed.engine_result.verification = changed_report
    changed.engine_result.protocol.verification = changed_report
    changed.protocol.verification = changed_report

    assert app.release_fingerprint(project, scenario, changed, 0) != baseline


def test_release_fingerprint_ignores_internal_autofill_provenance():
    project, scenario, verification = _fixture()
    project.pprk_release.auto_lifting_equipment_type = "Generated Crane"
    with_provenance = app.release_fingerprint(project, scenario, verification, 0)

    legacy_payload = project.to_dict()
    legacy_payload["pprk_release"].pop("auto_lifting_equipment_type", None)
    with patch.object(type(project), "to_dict", return_value=legacy_payload):
        legacy = app.release_fingerprint(project, scenario, verification, 0)

    assert with_provenance == legacy


@pytest.mark.parametrize("case", ("assignments", "routes"))
def test_stage2_confirmation_no_operation_shortcut_requires_both_collections_empty(case):
    import crane_plan.app as app_module
    from crane_plan.accepted_release import AcceptedReleaseInputs

    project, scenario, verification = _fixture()
    scenario = deepcopy(scenario)
    if case == "assignments":
        scenario.operation_assignment_slots = {"OP-1": 1}
        scenario.routes = []
    else:
        scenario.operation_assignment_slots = {}
        assert scenario.routes
    inputs = AcceptedReleaseInputs(project, scenario, verification, 0, "VAR-1", "a" * 64)
    ui = object.__new__(CranePlanApp)
    ui._current_release_inputs = lambda: inputs

    with (
        patch.object(app_module.simpledialog, "askstring", return_value=None) as ask,
        patch.object(app_module.messagebox, "showinfo") as showinfo,
    ):
        ui._confirm_stage2_logistics()

    ask.assert_called_once()
    showinfo.assert_not_called()


def test_stage2_confirmation_reports_not_required_without_operations_or_routes():
    import crane_plan.app as app_module
    from crane_plan.accepted_release import AcceptedReleaseInputs

    project, scenario, verification = _fixture()
    scenario = deepcopy(scenario)
    scenario.operation_assignment_slots = {}
    scenario.routes = []
    inputs = AcceptedReleaseInputs(project, scenario, verification, 0, "VAR-1", "a" * 64)
    ui = object.__new__(CranePlanApp)
    ui._current_release_inputs = lambda: inputs

    with (
        patch.object(app_module.simpledialog, "askstring") as ask,
        patch.object(app_module.messagebox, "showinfo") as showinfo,
        patch.object(app_module.messagebox, "showwarning") as showwarning,
    ):
        ui._confirm_stage2_logistics()

    ask.assert_not_called()
    showwarning.assert_not_called()
    assert "Подтверждение маршрутов не требуется" in showinfo.call_args.args[1]


def test_no_operation_preliminary_release_omits_route_confirmation_issue():
    from crane_plan.accepted_release import AcceptedReleaseInputs

    project, scenario, verification = _fixture()
    scenario = deepcopy(scenario)
    scenario.operation_assignment_slots = {}
    scenario.routes = []
    scenario.accounted_lifts = 0
    scenario.total_active_lifts = 0
    inputs = AcceptedReleaseInputs(project, scenario, verification, 0, "VAR-1", "a" * 64)

    view = app.prepare_accepted_release(inputs)

    assert not any(
        issue.code == "PPRK_STAGE2_CONFIRMATION_REQUIRED"
        for issue in view.issues
    )


def _accepted_release_fixture(monkeypatch, tmp_path):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.calculation_models import CalculationSettings
    from crane_plan.models import WorkflowStage
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1
    from test_stage1_workflow import _catalog, _fake_report, _patch_success, _project

    _patch_success(monkeypatch)
    run = run_stage1(_project(), _catalog(), CalculationSettings())
    monkeypatch.setattr(workflow, "generate_stage1_report", _fake_report)
    package = accept_stage1_variant(
        run, run.variants[0].candidate_id, tmp_path / "accepted.pdf", tmp_path,
    )
    project = replace(
        _project(),
        workflow_stage=WorkflowStage.PPRK,
        accepted_stage1_sha256=package.envelope["engineering_input_sha256"],
    )
    return project, _catalog(), package


def test_resolve_accepted_release_inputs_needs_no_legacy_gui_snapshot(monkeypatch, tmp_path):
    from crane_plan.accepted_release import resolve_accepted_release_inputs

    project, catalog, package = _accepted_release_fixture(monkeypatch, tmp_path)
    inputs = resolve_accepted_release_inputs(tmp_path, project, catalog)

    assert inputs.variant_id == package.selected_id
    assert inputs.engineering_sha256 == project.accepted_stage1_sha256
    assert inputs.scenario.placements
    assert inputs.verification.release_allowed


def test_resolve_accepted_release_inputs_rejects_missing_or_stale_package(monkeypatch, tmp_path):
    from crane_plan.accepted_release import resolve_accepted_release_inputs

    project, catalog, _package = _accepted_release_fixture(monkeypatch, tmp_path)
    missing = tmp_path / "missing"
    with pytest.raises(ValueError, match="защищённый пакет"):
        resolve_accepted_release_inputs(missing, project, catalog)

    stale = replace(project, accepted_stage1_sha256="f" * 64)
    with pytest.raises(ValueError, match="не соответствует"):
        resolve_accepted_release_inputs(tmp_path, stale, catalog)


def test_preliminary_publishable_release_allows_blank_admin_and_blocks_rejected(
    monkeypatch, tmp_path,
):
    from crane_plan.accepted_release import AcceptedReleaseInputs
    from crane_plan.engine.integration import IntegrationStatus
    from crane_plan.pprk_release_workflow import prepare_publishable_release

    project, scenario, verification = _fixture()
    project.name = ""
    project.city = ""
    project.organization = ""
    project.project_code = ""
    project.author = ""
    project.checked_by = ""
    project.approved_by = ""
    project.pprk_release.object_address = ""
    project.pprk_release.status = ReleaseStatus.PRELIMINARY
    inputs = AcceptedReleaseInputs(
        project, scenario, verification, 0, "VAR-1", "a" * 64,
    )

    view = prepare_publishable_release(inputs)

    assert view.bundle.effective_status is ReleaseStatus.PRELIMINARY
    assert not any(issue.blocking for issue in view.issues)

    rejected = replace(
        inputs,
        verification=replace(inputs.verification, status=IntegrationStatus.REJECTED),
    )
    with pytest.raises(ValueError, match="отклонён"):
        prepare_publishable_release(rejected)

    corrupt = replace(
        inputs,
        verification=replace(inputs.verification, protocol=None),
    )
    with pytest.raises(ValueError, match="протокол"):
        prepare_publishable_release(corrupt)


def test_preview_and_save_share_publishable_release_boundary():
    import crane_plan.app as app_module
    from crane_plan.accepted_release import AcceptedReleaseInputs

    project, scenario, verification = _fixture()
    inputs = AcceptedReleaseInputs(
        project, scenario, verification, 0, "VAR-1", "a" * 64,
    )
    ui = object.__new__(CranePlanApp)
    ui.scenarios = [scenario]
    ui._current_release_inputs = lambda: inputs
    ui._release_stability_kwargs = lambda: {}
    blocker = ValueError("контрольная блокировка выпуска")

    with (
        patch.object(app_module, "prepare_publishable_release", side_effect=blocker) as prepare,
        patch.object(app_module.messagebox, "showerror") as preview_error,
    ):
        ui.preview_report_pages()
    prepare.assert_called_once_with(inputs)
    preview_error.assert_called_once()

    with (
        patch.object(app_module, "prepare_publishable_release", side_effect=blocker) as prepare,
        patch.object(app_module.messagebox, "showwarning") as save_warning,
    ):
        ui.save_and_report()
    prepare.assert_called_once_with(inputs)
    save_warning.assert_called_once()


def test_save_to_opened_project_creates_missing_reports_directory(tmp_path):
    import crane_plan.app as app_module
    from crane_plan.accepted_release import AcceptedReleaseInputs

    project, scenario, verification = _fixture()
    project.pprk_release.status = ReleaseStatus.PRELIMINARY
    inputs = AcceptedReleaseInputs(
        project, scenario, verification, 0, "VAR-1", "a" * 64,
    )
    opened = tmp_path / "opened-project"
    opened.mkdir()
    ui = object.__new__(CranePlanApp)
    ui.scenarios = [scenario]
    ui._current_release_inputs = lambda: inputs
    ui._release_stability_kwargs = lambda: {}
    ui._current_release_fingerprint = lambda: "fingerprint"
    ui._current_project_folder = opened
    ui.project_root = tmp_path / "default-root"
    ui.report_path_var = MagicMock()
    ui.status = MagicMock()
    view = MagicMock()
    view.bundle.effective_status = ReleaseStatus.PRELIMINARY

    def assert_parent_exists(report, *_args, **_kwargs):
        assert report.parent == opened / "reports"
        assert report.parent.is_dir()
        assert (opened / "revisions").is_dir()
        assert (opened / "sources").is_dir()

    with (
        patch.object(app_module, "prepare_publishable_release", return_value=view),
        patch.object(app_module, "release_fingerprint", return_value="fingerprint"),
        patch.object(app_module, "publish_release", side_effect=assert_parent_exists),
        patch.object(app_module.messagebox, "showinfo"),
    ):
        ui.save_and_report()


def test_publish_release_creates_nested_target_parents(tmp_path):
    project, scenario, verification = _fixture()
    release = app.prepare_release(project, scenario, verification)
    output = tmp_path / "reports" / "report.pdf"

    def render(path, *_args, **_kwargs):
        path.write_bytes(b"pdf")

    def stage_files(directory):
        source = directory / "revision.json"
        source.write_text("{}", encoding="utf-8")
        return [(source, tmp_path / "revisions" / "2026" / "revision.json")]

    with patch.object(app, "validate_release_pdf"):
        app.publish_release(
            output, release, "same", lambda: "same",
            render=render, stage_files=stage_files,
        )

    assert output.read_bytes() == b"pdf"
    assert (tmp_path / "revisions" / "2026" / "revision.json").read_text(encoding="utf-8") == "{}"


def test_editor_clears_generated_crane_provenance_after_manual_change():
    from crane_plan.release_presentation import release_status_label

    ui = object.__new__(CranePlanApp)
    ui.release_config = PPRKReleaseConfig(
        lifting_equipment_type="Ручное обозначение",
        auto_lifting_equipment_type="Автоматическое обозначение",
    )
    ui.release_vars = {
        field: MagicMock(get=lambda value=getattr(ui.release_config, field): str(value or ""))
        for field in app.RELEASE_FIELDS
    }
    ui.release_vars["lifting_equipment_type"].get = MagicMock(
        return_value="Автоматическое обозначение",
    )
    ui.release_status_var = MagicMock(
        get=MagicMock(return_value=release_status_label(ReleaseStatus.PRELIMINARY)),
    )

    edited = ui._editor_config()

    assert edited.lifting_equipment_type == "Автоматическое обозначение"
    assert edited.auto_lifting_equipment_type == ""


class ReleaseEditorTests(unittest.TestCase):
    def test_release_revision_fingerprint_excludes_status_and_approval_binding(self):
        from crane_plan.pprk_release_workflow import (
            bind_approved_revision,
            release_revision_fingerprint,
        )

        project, scenario, verification = _fixture()
        original = release_revision_fingerprint(project, scenario, verification, 0)
        project.pprk_release = bind_approved_revision(
            replace(project.pprk_release, status=ReleaseStatus.APPROVED),
            fingerprint="f" * 64,
            approved_by="ГИП",
            approved_at="2026-11-23T15:00:00+03:00",
        )

        self.assertEqual(
            release_revision_fingerprint(project, scenario, verification, 0),
            original,
        )
        project.pprk_release.title = "Изменённая редакция"
        self.assertNotEqual(
            release_revision_fingerprint(project, scenario, verification, 0),
            original,
        )

    def test_production_requires_approval_of_the_current_release_revision(self):
        from crane_plan.accepted_release import AcceptedReleaseInputs
        from crane_plan.pprk_release_workflow import (
            bind_approved_revision,
            release_revision_fingerprint,
        )

        project, scenario, verification = _fixture()
        project.pprk_release.status = ReleaseStatus.PRODUCTION
        inputs = AcceptedReleaseInputs(
            project, scenario, verification, 0, "VAR-1", "a" * 64,
        )

        unapproved = app.prepare_accepted_release(inputs)
        self.assertEqual(unapproved.bundle.effective_status, ReleaseStatus.COORDINATION)
        self.assertTrue(any(
            issue.code == "PPRK_OFFICIAL_REVISION_REQUIRED" and issue.blocking
            for issue in unapproved.issues
        ))

        revision = release_revision_fingerprint(project, scenario, verification, 0)
        project.pprk_release = bind_approved_revision(
            project.pprk_release,
            fingerprint=revision,
            approved_by="ГИП",
            approved_at="2026-11-23T15:00:00+03:00",
        )
        approved = app.prepare_accepted_release(inputs)
        self.assertFalse(any(
            issue.code == "PPRK_OFFICIAL_REVISION_REQUIRED"
            for issue in approved.issues
        ))

        project.pprk_release.title = "Новая редакция"
        stale = app.prepare_accepted_release(inputs)
        self.assertTrue(any(
            issue.code == "PPRK_OFFICIAL_REVISION_REQUIRED" and issue.blocking
            for issue in stale.issues
        ))

    def test_preliminary_status_changes_only_through_explicit_action(self):
        ui = MagicMock()

        CranePlanApp._select_preliminary_release(ui)

        ui.release_status_var.set.assert_called_once_with("Предварительный")
        ui._refresh_completeness.assert_called_once_with()

    def test_stage2_confirmation_is_advisory_for_preliminary_and_required_later(self):
        from crane_plan.accepted_release import AcceptedReleaseInputs
        from crane_plan.stage2_logistics import build_stage2_logistics_confirmation

        project, scenario, verification = _fixture()
        project.site.logistics_zones = [
            LogisticsZone(
                "UNLOAD-1", LogisticsZoneKind.UNLOADING,
                list(project.site.unloading_zone), (1,), "VAR-1",
                LogisticsZoneOrigin.USER_ADJUSTED, state=LogisticsZoneState.VALID,
            ),
            LogisticsZone(
                "STORE-1", LogisticsZoneKind.STORAGE,
                list(project.site.storage_zones[0]), (1,), "VAR-1",
                LogisticsZoneOrigin.USER_ADJUSTED, state=LogisticsZoneState.VALID,
            ),
        ]
        scenario.operation_assignment_slots = {"OP-W1-L1": 1}
        inputs = AcceptedReleaseInputs(
            project, scenario, verification, 0, "VAR-1", "a" * 64,
        )

        preliminary = app.prepare_accepted_release(inputs)
        issue = next(i for i in preliminary.issues if i.code == "PPRK_STAGE2_CONFIRMATION_REQUIRED")
        self.assertFalse(issue.blocking)

        project.pprk_release.status = ReleaseStatus.PRODUCTION
        later = app.prepare_accepted_release(inputs)
        issue = next(i for i in later.issues if i.code == "PPRK_STAGE2_CONFIRMATION_REQUIRED")
        self.assertTrue(issue.blocking)

        project.pprk_release.stage2_logistics_confirmation = build_stage2_logistics_confirmation(
            project, scenario, variant_id="VAR-1", stage1_sha256="a" * 64,
            confirmed_by="Инженер", confirmed_at="2026-11-23T12:00:00+03:00",
        )
        current = app.prepare_accepted_release(inputs)
        self.assertFalse(any(
            i.code == "PPRK_STAGE2_CONFIRMATION_REQUIRED" for i in current.issues
        ))

    def test_approval_operations_keep_eight_without_fabricating_signatures(self):
        signed = ApprovalSlot("Организация", "Инженер", "Имя", "Внесено вручную", "01.11")
        rows = app.approval_rows([signed], "add")
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0], signed)
        self.assertEqual([row.signature for row in rows[1:]], [""] * 7)
        self.assertEqual(app.approval_rows(rows, "remove", 0), [ApprovalSlot() for _ in range(8)])
        self.assertEqual(app.approval_rows(rows * 2, "reset"), [ApprovalSlot() for _ in range(8)])

    def test_release_fields_are_typed_and_separate_from_engine_identity(self):
        project, _, _ = _fixture()
        before = CranePlanApp._project_snapshot(project)
        edited = app.edit_release_fields(project.pprk_release, {
            "title": "Корпус 3", "issue_year": "2027", "max_wind_speed_m_s": "8,5",
            "receiving_platform_ids": "П1, П2", "bucket_volume_m3": "",
        })
        project.pprk_release = edited
        self.assertEqual((edited.title, edited.issue_year, edited.max_wind_speed_m_s,
                          edited.receiving_platform_ids, edited.bucket_volume_m3),
                         ("Корпус 3", 2027, 8.5, ["П1", "П2"], None))
        self.assertEqual(before, CranePlanApp._project_snapshot(project))
        with self.assertRaisesRegex(ValueError, "Год"):
            app.edit_release_fields(edited, {"issue_year": "текст"})

    def test_section_reasons_status_and_missing_documents_reach_editor(self):
        project, scenario, verification = _fixture()
        config = project.pprk_release
        config.excluded_section_ids = ["orphan", "general"]
        config.status = ReleaseStatus.PRODUCTION
        config.external_documents = [ExternalDocument("passport", "Паспорт", required=True)]
        release = app.prepare_release(project, scenario, verification)
        self.assertNotEqual(release.bundle.effective_status, ReleaseStatus.PRODUCTION)
        self.assertTrue(any(i.field_id == "sections/orphan" for i in release.issues))
        self.assertTrue(any("passport" in i.field_id for i in release.issues))
        self.assertTrue(any(not included for _, _, included, _ in release.sections))
        self.assertTrue(all(any("а" <= c.lower() <= "я" for c in reason)
                            for _, _, _, reason in release.sections))
        self.assertTrue(release.bundle.preliminary_available)
        with self.assertRaises(ValueError):
            release.require_requested_status()

    def test_unverified_or_corrupt_source_is_pending_in_preliminary_copy(self):
        project, scenario, verification = _fixture()
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "passport.pdf"
            source.write_bytes(b"corrupt")
            for state, code in [("UNVERIFIED", "PPRK_EXTERNAL_UNVERIFIED"),
                                ("VERIFIED", "PPRK_EXTERNAL_NOT_PDF")]:
                doc = ExternalDocument("pass", "Паспорт", True, True, verification_status=state,
                                       attachment_path=str(source))
                project.pprk_release.external_documents = [doc]
                release = app.prepare_release(project, scenario, verification)
                self.assertIn(code, [i.code for i in release.issues])
                release.require_requested_status()
                self.assertFalse(release.project.pprk_release.external_documents[0].present)
                self.assertTrue(doc.present)
                self.assertEqual(doc.verification_status, state)

    def test_fingerprint_covers_every_input_family_and_bytes_at_same_path(self):
        project, scenario, verification = _fixture()
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.pdf"
            source.write_bytes(b"A")
            project.pprk_release.external_documents = [ExternalDocument("x", "PDF", attachment_path=str(source))]
            def fingerprint(index=1):
                return app.release_fingerprint(project, scenario, verification, index)
            original = fingerprint()
            self.assertEqual(original, fingerprint())
            self.assertNotEqual(original, fingerprint(0))
            changes = [
                (project, "city", "Омск"), (scenario, "warnings", ["Новое"]),
                (verification.protocol, "run_id", "RUN-2"),
                (project.pprk_release, "title", "Корпус"),
                (project.pprk_release, "approvals", [ApprovalSlot(signature="Подпись")]),
                (project.pprk_release, "included_section_ids", ["other"]),
                (project.pprk_release, "overrides", [TemplateOverride("p", "1", "Замена")]),
                (project.pprk_release, "status", ReleaseStatus.REVIEW),
                (project.pprk_release.external_documents[0], "number", "35"),
            ]
            for target, name, value in changes:
                with self.subTest(name=name), patch.object(target, name, value):
                    self.assertNotEqual(original, fingerprint())
            source.write_bytes(b"B")
            self.assertNotEqual(original, fingerprint())
            with patch.object(app, "release_resource_paths", return_value=[source]):
                before = fingerprint()
                source.write_bytes(b"C")
                self.assertNotEqual(before, fingerprint())

    def test_legacy_engineering_gates_block_advanced_status_in_completeness(self):
        project, scenario, verification = _fixture()
        project.pprk_release.status = ReleaseStatus.COORDINATION
        project.city = ""
        project.site.storage_zones = []
        project.site.unloading_zone = []
        project.site.restricted_zones = []
        project.restricted_zones_confirmed = False
        scenario.accounted_lifts = 0
        fields = {i.field_id for i in app.prepare_release(project, scenario, verification).issues if i.blocking}
        self.assertTrue({"city", "site.storage_zones", "site.unloading_zone",
                         "site.restricted_zones", "scenario.accounted_lifts"} <= fields)

    def test_production_release_remains_blocked_without_stage2_logistics(self):
        project, scenario, verification = ready_project()
        project.site.unloading_zone = []
        project.site.storage_zones = []
        scenario.routes = []

        release = app.prepare_release(project, scenario, verification)

        blocking_fields = {item.field_id for item in release.issues if item.blocking}
        self.assertIn("site.unloading_zone", blocking_fields)
        self.assertIn("site.storage_zones", blocking_fields)
        self.assertIn("routes", blocking_fields)
        with self.assertRaises(ValueError):
            release.require_requested_status()

    def test_canonical_logistics_are_checked_only_at_stage2_release(self):
        project, scenario, verification = ready_project()
        project.site.logistics_zones = [
            LogisticsZone(
                "UNLOAD-K1", LogisticsZoneKind.UNLOADING,
                list(project.site.unloading_zone), (1,), "variant-one",
                LogisticsZoneOrigin.GENERATED, "A20", state=LogisticsZoneState.PREVIEW,
            ),
            LogisticsZone(
                "STORE-K1", LogisticsZoneKind.STORAGE,
                list(project.site.storage_zones[0]), (1,), "variant-one",
                LogisticsZoneOrigin.GENERATED, "STORAGE", state=LogisticsZoneState.VALID,
            ),
        ]

        release = app.prepare_release(project, scenario, verification)

        logistics = [item for item in release.issues if item.field_id.startswith("site.logistics_zones")]
        self.assertTrue(any(item.code == "PPRK_LOGISTICS_ZONE_UNCONFIRMED" for item in logistics))
        self.assertTrue(all(item.blocking for item in logistics))
        with self.assertRaises(ValueError):
            release.require_requested_status()

        project.site.logistics_zones[0].state = LogisticsZoneState.VALID
        accepted = app.prepare_release(project, scenario, verification)
        self.assertFalse(any(
            item.field_id.startswith("site.logistics_zones") and item.blocking
            for item in accepted.issues
        ))

    def test_replaced_plan_bytes_make_engine_result_stale(self):
        project, _, _ = _fixture()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.pdf"
            path.write_bytes(b"original")
            project.source_plan_pdf = str(path)
            snapshot = CranePlanApp._project_snapshot(project)
            path.write_bytes(b"revised")
            self.assertNotEqual(snapshot, CranePlanApp._project_snapshot(project))

    def test_sheet_too_large_for_nominal_scale_auto_fits_a1_before_render(self):
        from dataclasses import replace
        from crane_plan.pprk_sheets import plan_calculated_sheets
        project, scenario, verification = _fixture()
        report = verification.protocol.verification
        check = replace(report.checks[0], code="DANGER_ZONE_INSIDE_SITE", measured_value=9.)
        verification.engine_result.verification = replace(report, checks=(*report.checks, check))
        project.site.boundary = [(-1000, -1000), (1000, -1000), (1000, 1000), (-1000, 1000)]
        release = app.prepare_release(project, scenario, verification)
        sheet = release.bundle.sheet("drawing.SITE_PLAN")
        self.assertNotIn("pending_reason", dict(sheet.fields))
        plan, = plan_calculated_sheets(
            replace(release.bundle, parts=tuple(
                part for part in release.bundle.parts
                if part.part_id == "drawing.SITE_PLAN"
            )),
            release.project,
            release.scenario,
        )
        self.assertEqual(plan.sheet_format.name, "A1")
        self.assertGreater(plan.actual_scale_denominator, 200)
        self.assertFalse(any(i.field_id == sheet.sheet_id for i in release.issues))
        release.require_requested_status()

    def test_preliminary_renders_physical_pending_sheets_for_missing_engine_evidence(self):
        from pypdf import PdfReader
        project, scenario, verification = _fixture()
        scenario.placements[0].sozr_plan = None
        # This legacy result has no nearest-floor row for its claimed tie level.
        view = app.prepare_release(project, scenario, verification)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.pdf"
            app.publish_release(path, view, "same", lambda: "same")
            pages = [p.extract_text() or "" for p in PdfReader(path).pages]
        self.assertIn("предварительная автоматизированная редакция", pages[0].lower())
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "опасной зоны" in text for text in pages))
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "СОЗР" in text for text in pages))
        self.assertTrue(any("ОЖИДАЕТ РАСЧЁТА" in text and "пристежек" in text for text in pages))
        project.pprk_release.status = ReleaseStatus.PRODUCTION
        final = app.prepare_release(project, scenario, verification)
        self.assertTrue(any(i.blocking and i.field_id == "drawing.SITE_PLAN" for i in final.issues))
        with self.assertRaises(ValueError):
            final.require_requested_status()

    def test_staged_publish_preserves_previous_pdf_on_mid_render_edit(self):
        project, scenario, verification = _fixture()
        release = app.prepare_release(project, scenario, verification)
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.pdf"
            output.write_bytes(b"previous")
            def fingerprint():
                return app.release_fingerprint(project, scenario, verification, 0)
            def edit_during_render(path, *_args, **_kwargs):
                path.write_bytes(b"staged")
                project.pprk_release.title = "Новое"
            with patch.object(app, "generate_report", side_effect=edit_during_render):
                with self.assertRaisesRegex(ValueError, "измен"):
                    app.publish_release(output, release, fingerprint(), fingerprint)
            self.assertEqual(output.read_bytes(), b"previous")
            self.assertEqual(list(Path(tmp).iterdir()), [output])


def ready_project():
    from test_pprk_composer import complete_release, complete_approvals
    project, scenario, verification = _fixture()
    project.pprk_release = complete_release(status=ReleaseStatus.PRODUCTION, approvals=complete_approvals())
    crane = scenario.placements[0]
    crane.tie_in_levels_m = []
    crane.sozr_plan = replace(crane.sozr_plan, admissible_contours=(((0, 0), (10, 0), (0, 10)),))
    report = verification.protocol.verification
    danger = replace(report.checks[0], code="DANGER_ZONE_INSIDE_SITE", measured_value=9.)
    verification.protocol.verification = verification.engine_result.verification = replace(
        report, checks=(*report.checks, danger))
    return project, scenario, verification


class ReleaseReviewRegressions(unittest.TestCase):
    def setUp(self):
        from crane_plan.pprk_regulations import load_release_regulations
        registry = tuple(replace(r, verification_status="VERIFIED_SOURCE") for r in load_release_regulations())
        control = patch("crane_plan.pprk_composer.load_release_regulations", return_value=registry)
        control.start()
        self.addCleanup(control.stop)

    def test_warning_acceptance_cannot_replace_restricted_zone_confirmation(self):
        project, scenario, verification = ready_project()
        project.site.restricted_zones = []
        project.restricted_zones_confirmed = False
        project.warning_acceptances = [WarningAcceptance("NO_ZONES", "a" * 64, "принято")]

        release = app.prepare_release(project, scenario, verification)

        issue = next(item for item in release.issues if item.field_id == "site.restricted_zones")
        self.assertTrue(issue.blocking)
        with self.assertRaises(ValueError):
            release.require_requested_status()
    def test_replaced_external_bytes_block_prepared_and_rebuilt_production(self):
        from test_pprk_merge import fixture
        from hashlib import sha256
        project, scenario, verification = ready_project()
        with TemporaryDirectory() as tmp:
            source = fixture(Path(tmp) / "passport.pdf", ("FIRST",))
            doc = ExternalDocument("pass", "Паспорт", required=True, present=True,
                                   verification_status="VERIFIED", attachment_path=str(source))
            doc.verified_sha256 = sha256(source.read_bytes()).hexdigest()
            project.pprk_release.external_documents.append(doc)
            first = app.prepare_release(project, scenario, verification)
            first.require_requested_status()
            fixture(source, ("REPLACEMENT",))
            rebuilt = app.prepare_release(project, scenario, verification)
            self.assertFalse(rebuilt.bundle.production_allowed)
            self.assertIn("PPRK_EXTERNAL_REVISION_CHANGED", [i.code for i in rebuilt.issues if i.blocking])
            output = Path(tmp) / "release.pdf"
            output.write_bytes(b"previous")
            # Old prepared bundle also passes through the merger's snapshot check.
            with self.assertRaisesRegex(ValueError, "повторн"):
                app.publish_release(output, first, "same", lambda: "same")
            self.assertEqual(output.read_bytes(), b"previous")

    def test_legacy_verified_record_requires_explicit_reverification(self):
        from test_pprk_merge import fixture
        from hashlib import sha256
        from crane_plan import pprk_merge
        with TemporaryDirectory() as tmp:
            source = fixture(Path(tmp) / "passport.pdf", ("FIRST",))
            cfg = PPRKReleaseConfig.from_dict({"external_documents": [{
                "document_id": "pass", "title": "Паспорт", "present": True,
                "verification_status": "VERIFIED", "attachment_path": str(source)}]})
            doc, = cfg.external_documents
            self.assertEqual(doc.verification_status, "UNVERIFIED")
            verified = pprk_merge.verify_external_revision(doc)
            cfg.external_documents = [verified]
            restored, = PPRKReleaseConfig.from_dict(cfg.to_dict()).external_documents
            self.assertEqual(restored.verification_status, "VERIFIED")
            self.assertEqual(restored.verified_sha256, sha256(source.read_bytes()).hexdigest())
            self.assertEqual(pprk_merge.inspect_external_document(restored), ())

    def test_unknown_sling_scheme_has_same_visible_gate_and_physical_title(self):
        from pypdf import PdfReader
        project, scenario, verification = ready_project()
        project.loads[0].name = "Неизвестный груз"
        project.pprk_release.status = ReleaseStatus.REVIEW
        view = app.prepare_release(project, scenario, verification)
        self.assertEqual(view.bundle.requested_status, ReleaseStatus.REVIEW)
        self.assertEqual(view.bundle.effective_status, ReleaseStatus.PRELIMINARY)
        self.assertTrue(any(i.code == "PPRK_APPENDIX_REQUIRED" and i.blocking for i in view.issues))
        with self.assertRaises(ValueError):
            view.require_requested_status()
        project.pprk_release.status = view.bundle.effective_status
        draft = app.prepare_release(project, scenario, verification)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.pdf"
            app.publish_release(path, draft, "same", lambda: "same")
            title = PdfReader(path).pages[0].extract_text()
            self.assertIn("предварительная автоматизированная редакция", title.lower())
            self.assertNotIn("На проверку", title)

    def test_completeness_panel_refuses_protocol_from_different_variant(self):
        project, scenario, verification = ready_project()
        ui = MagicMock()
        ui.tabs = {"6. Отчёт": "report"}
        ui.notebook.select.return_value = "report"
        ui._project.return_value = project
        ui._editor_config.return_value = project.pprk_release
        ui._selected_release_index.return_value = 1
        ui._calculation_is_current.return_value = True
        ui.scenarios = [scenario, scenario]
        ui.scenario_verifications = [verification, verification]
        CranePlanApp._refresh_completeness(ui)
        summary = ui.release_summary.configure.call_args.kwargs["text"]
        self.assertNotIn("Доступен PRODUCTION", summary)
        problems = ui.issue_text.insert.call_args.args[1]
        self.assertIn("вариант", problems)
        self.assertIn("Блокирует", problems)

    def workpoint_editor(self):
        from crane_plan.models import WorkflowStage

        project, _, _ = _fixture()
        ui = MagicMock()
        ui.site_points = project.site.boundary
        ui.building_points = project.site.building
        ui.work_points = project.work_points
        ui._collect_loads.return_value = list(project.loads)
        ui.warning_acceptances = []
        ui.unloading_mode = project.site.unloading_mode
        ui.site_entrances = list(project.site.entrances)
        ui.unloading_proposals = list(project.site.unloading_proposals)
        ui.selected_unloading_proposal_id = None
        ui.special_loads_enabled = True
        ui.workflow_stage = WorkflowStage.ARRANGEMENT
        ui.accepted_stage1_sha256 = ""
        return ui, project

    def test_malformed_loaded_index_does_not_reassign_live_point(self):
        ui, _ = self.workpoint_editor()
        point = ui.work_points[0]
        point.load_index = 17
        for require_geometry in (False, True):
            with self.subTest(require_geometry=require_geometry), self.assertRaisesRegex(ValueError, "груз"):
                CranePlanApp._project(ui, require_geometry=require_geometry)
            self.assertEqual(point.load_index, 17)

    def test_read_between_delete_last_load_and_add_replacement_preserves_index(self):
        ui, project = self.workpoint_editor()
        point = ui.work_points[0]
        ui.load_tree.selection.return_value = ("row",)
        ui.load_tree.index.return_value = 0
        ui.load_tree.delete.side_effect = lambda *_: ui._collect_loads.return_value.clear()
        CranePlanApp.delete_load(ui)
        with self.assertRaisesRegex(ValueError, "груз"):
            CranePlanApp._project(ui, require_geometry=False)
        self.assertEqual(point.load_index, 0)
        ui._collect_loads.return_value.append(project.loads[0])
        snapshot = CranePlanApp._project(ui, require_geometry=False)
        self.assertEqual(snapshot.work_points[0].load_index, 0)
