"""Offline production smoke diagnostics for the portable release."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import platform
import sys

from pypdf import PdfReader

from .calculation_models import CalculationSettings, CatalogBundle, SearchStatus
from .calculation_package import ranked_variant_fingerprint
from .engine.catalog import CapacityPoint, CraneConfigurationV3
from .engine.domain import SourceKind, SourceLocator
from .models import CraneConfiguration, Load, ProjectInput, SiteInput, WorkPoint
from .stage1_workflow import (
    WarningAcknowledgement,
    accept_stage1_variant,
    preview_stage1_variant,
    run_stage1,
    stage2_gate,
)


PASSPORT = SourceLocator(SourceKind.PASSPORT, "verified-crane-passport", "load chart", sha256="a" * 64)
NORMATIVE = SourceLocator(SourceKind.NORMATIVE, "engineering-rule", "stage 1", sha256="b" * 64)


def _load(name: str, mass: float, lifts: int, height: float = 1.0) -> Load:
    return Load(
        name, mass, 50.0, 1.0, 1.0, height, lifts=lifts,
        rigging_height_m=1.5, rigging_type="four-leg sling", rigging_branch_count=4,
        sling_identification="REFERENCE-SLING", rigging_capacity_kg=6000.0,
        rigging_evidence="verified reference evidence", rigging_verified=True,
    )


def _one_crane_project() -> ProjectInput:
    return ProjectInput(
        "REFERENCE-CASE-001", "RF", 2026, "", "", 0.0, 10.0,
        SiteInput(
            [(0, 0), (24, 0), (24, 24), (0, 24)],
            [(6, 5), (18, 5), (18, 13), (6, 13)],
            unloading_zone=[(1.25, 2), (4.5, 2), (4.5, 5), (1.25, 5)],
            min_crane_to_building_m=1.0, max_crane_to_building_m=30.0,
        ),
        [_load("A", 2800, 180, 2.4), _load("B", 1200, 120, 2.4), _load("C", 1100, 90, 1.6)],
        [
            WorkPoint(7.5, 6.75, 10, 1, "W1", critical_load_indices=[0, 1]),
            WorkPoint(16.5, 11.25, 10, 0, "W2", critical_load_indices=[0, 2]),
            WorkPoint(12, 5, 8, 2, "W3", critical_load_indices=[2]),
        ],
        protective_screen_possible=True,
        source_plan_pdf="reference-plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="reference-section.pdf", section_m_per_pixel=0.1,
        floors=3, tie_ins_possible=True,
        section_building_contour=[(0, 0), (0, 10), (12, 10), (12, 0)],
        restricted_zones_confirmed=True, loads_verified=True,
    )


def _one_crane_catalog() -> CatalogBundle:
    optimizer = CraneConfiguration(
        "REFERENCE-CRANE-20", "Liebherr 130 EC-B 6", 1, 20, 6000, 44.4,
        ((0, 6000), (20, 6000)), "verified passport",
    )
    verified = CraneConfigurationV3(
        "REFERENCE-CRANE-20", "Liebherr", "130 EC-B 6", 1, 20, 44.4,
        (CapacityPoint(0, 6000), CapacityPoint(20, 6000)),
        (5, 10, 15, 20), (5,), PASSPORT, tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (NORMATIVE,))


def _joint_project() -> ProjectInput:
    return ProjectInput(
        "REFERENCE-JOINT-001", "RF", 2026, "", "", 0, 10,
        SiteInput(
            [(0, 0), (140, 0), (140, 80), (0, 80)],
            [(20, 30), (120, 30), (120, 50), (20, 50)],
            unloading_zone=[(68, 18), (72, 18), (72, 22), (68, 22)],
            max_crane_to_building_m=10,
        ),
        [_load("A", 500, 3), _load("B", 700, 2), _load("C", 900, 1)],
        [
            WorkPoint(30, 35, 10, 0, "W1", critical_load_indices=[0, 1]),
            WorkPoint(110, 45, 10, 0, "W2", critical_load_indices=[0, 2]),
            WorkPoint(70, 30, 10, 2, "W3", critical_load_indices=[2]),
        ],
        protective_screen_possible=True,
        source_plan_pdf="reference-plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="reference-section.pdf", section_m_per_pixel=0.1,
        floors=3, tie_ins_possible=False,
        section_building_contour=[(0, 0), (0, 10), (100, 10), (100, 0)],
        restricted_zones_confirmed=True, loads_verified=True,
        route_angle_step_deg=90, route_radius_step_m=10,
    )


def _joint_catalog() -> CatalogBundle:
    configs = []
    verified = []
    for identity, free_height in (("JOINT-LOW", 30), ("JOINT-HIGH", 40)):
        configs.append(CraneConfiguration(
            identity, "Liebherr 130 EC-B 6", 1, 50, 6000, free_height,
            ((0, 6000), (50, 6000)), "verified passport",
        ))
        verified.append(CraneConfigurationV3(
            identity, "Liebherr", "130 EC-B 6", 1, 50, free_height,
            (CapacityPoint(0, 6000), CapacityPoint(50, 6000)),
            tuple(range(5, 51, 5)), (5,), PASSPORT,
            tower_width_m=1.8, jib_structural_height_m=2.1,
        ))
    return CatalogBundle(tuple(configs), tuple(verified), "d" * 64, (NORMATIVE,))


def _ack(run, candidate_id: str) -> WarningAcknowledgement | None:
    codes = run.warning_codes[candidate_id]
    return WarningAcknowledgement("Portable smoke", "Verified offline smoke", codes) if codes else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_headless_smoke(output: Path) -> dict:
    """Run genuine bounded Stage 1 searches and persist reproducible evidence."""
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)

    project = _one_crane_project()
    catalog = _one_crane_catalog()
    settings = CalculationSettings(grid_step_m=6, local_step_m=6, time_limit_s=30, seed=17)
    first = run_stage1(project, catalog, settings)
    second = run_stage1(project, catalog, settings)
    if not first.variants or first.search is None or first.search.status is not SearchStatus.COMPLETE:
        raise RuntimeError("real one-crane search did not complete")
    if [item.candidate_id for item in first.variants] != [item.candidate_id for item in second.variants]:
        raise RuntimeError("real search candidate IDs are not deterministic")
    if [ranked_variant_fingerprint(item) for item in first.variants] != [ranked_variant_fingerprint(item) for item in second.variants]:
        raise RuntimeError("real search fingerprints are not deterministic")
    selected = next((item for item in first.variants if len(item.candidate.placements) == 1), None)
    if selected is None:
        raise RuntimeError("one-crane variant missing")
    checks = first.protocols[selected.candidate_id]
    if not checks or any(not item.passed for item in checks):
        raise RuntimeError("one-crane independent protocol failed")
    one_report = output / "one-crane.pdf"
    project_dir = output / "accepted-project"
    package = accept_stage1_variant(
        first, selected.candidate_id, one_report, project_dir, _ack(first, selected.candidate_id),
    )
    gate = stage2_gate(project_dir, project, settings, catalog.digest, first.algorithm_version)
    if not gate.unlocked or gate.status != "CURRENT":
        raise RuntimeError(f"accepted package gate is {gate.status}")

    joint_project = _joint_project()
    joint_catalog = _joint_catalog()
    joint_settings = CalculationSettings(grid_step_m=20, local_step_m=20, time_limit_s=30, seed=17)
    joint = run_stage1(joint_project, joint_catalog, joint_settings)
    if joint.search is None or joint.search.status is not SearchStatus.COMPLETE or not joint.variants:
        raise RuntimeError("real two-crane search did not complete")
    joint_selected = next((item for item in joint.variants if len(item.candidate.placements) == 2), None)
    if joint_selected is None:
        raise RuntimeError("two-crane variant missing")
    joint_checks = joint.protocols[joint_selected.candidate_id]
    if not joint_checks or any(not item.passed for item in joint_checks):
        raise RuntimeError("two-crane independent protocol failed")
    joint_report = output / "reports" / "two-crane.pdf"
    preview_stage1_variant(
        joint, joint_selected.candidate_id, joint_report,
        project_dir=output, current_project=joint_project, current_settings=joint_settings,
    )

    impossible_project = deepcopy(project)
    for load in impossible_project.loads:
        load.load_kg = 100_000
    impossible = run_stage1(impossible_project, catalog, settings)
    deadline = run_stage1(
        project, catalog,
        CalculationSettings(grid_step_m=6, local_step_m=6, time_limit_s=1e-12, seed=17),
    )
    if impossible.search is None or impossible.search.status is not SearchStatus.NO_FEASIBLE or not impossible.diagnostics:
        raise RuntimeError("real impossible-case diagnostics missing")
    if deadline.search is None or deadline.search.status is not SearchStatus.TIME_LIMITED:
        raise RuntimeError("real bounded deadline was not reported")

    package_path = project_dir / "calculation" / "accepted-package.json"
    result = {
        "status": "PASS",
        "one_crane": {
            "search_status": first.search.status.value,
            "checked": first.search.checked,
            "feasible": len(first.search.candidates),
            "variant_count": len(first.variants),
            "operation_count": len(selected.candidate.operation_assignment_slots),
            "protocol_failures": sum(not item.passed for item in checks),
            "report_pages": len(PdfReader(str(one_report)).pages),
            "report_path": str(one_report),
            "selected_id": package.selected_id,
            "stage2_gate": gate.status,
        },
        "two_crane": {
            "search_status": joint.search.status.value,
            "checked": joint.search.checked,
            "feasible": len(joint.search.candidates),
            "variant_count": len(joint.variants),
            "crane_count": len(joint_selected.candidate.placements),
            "protocol_failures": sum(not item.passed for item in joint_checks),
            "report_pages": len(PdfReader(str(joint_report)).pages),
            "report_path": str(joint_report),
        },
        "impossible": {
            "search_status": impossible.search.status.value,
            "checked": impossible.search.checked,
            "diagnostic_count": len(impossible.diagnostics),
            "diagnostic_codes": sorted({item.code for item in impossible.diagnostics}),
        },
        "deadline": {
            "search_status": deadline.search.status.value,
            "checked": deadline.search.checked,
            "feasible": len(deadline.search.candidates),
            "elapsed_s": deadline.search.elapsed_s,
        },
        "aggregate_counts": {
            "checked": first.search.checked + joint.search.checked + impossible.search.checked + deadline.search.checked,
            "feasible": len(first.search.candidates) + len(joint.search.candidates),
            "variants": len(first.variants) + len(joint.variants),
            "protocol_checks": len(checks) + len(joint_checks),
            "reports": 2,
            "pages": 5,
        },
        "sha256": {
            "one_crane_pdf": _sha256(one_report),
            "two_crane_pdf": _sha256(joint_report),
            "accepted_package": _sha256(package_path),
        },
    }
    (output / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8",
    )
    return result


def run_gui_smoke(output: Path) -> dict:
    """Start a real mapped Tk application, record it, and close automatically."""
    from .app import APP_TITLE, APP_VERSION, CranePlanApp

    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    marker = output / "gui-startup.json"
    state: dict[str, object] = {"status": "STARTING"}
    app = CranePlanApp()

    def probe(attempt: int = 0) -> None:
        app.update_idletasks()
        if app.winfo_exists() and app.winfo_viewable():
            state.update({
                "status": "MAPPED",
                "app_version": APP_VERSION,
                "title": app.title(),
                "expected_title": APP_TITLE,
                "python": sys.executable,
                "python_version": platform.python_version(),
                "module": str(Path(__file__).resolve()),
                "tk_version": str(app.tk.call("info", "patchlevel")),
            })
            marker.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
            app.after(100, app.destroy)
        elif attempt >= 40:
            state.update({"status": "FAILED", "reason": "window was not mapped"})
            marker.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
            app.destroy()
        else:
            app.after(50, lambda: probe(attempt + 1))

    app.after_idle(probe)
    app.mainloop()
    if state.get("status") != "MAPPED":
        raise RuntimeError(str(state.get("reason", "GUI startup failed")))
    state["status"] = "COMPLETED"
    marker.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return {"status": "PASS", "marker": str(marker), "sha256": _sha256(marker)}
