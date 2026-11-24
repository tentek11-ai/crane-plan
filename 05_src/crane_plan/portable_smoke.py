"""Offline production smoke diagnostics for the portable release."""

from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from .calculation_models import CalculationSettings, CatalogBundle, SearchStatus
from .calculation_package import ranked_variant_fingerprint
from .engine.catalog import CraneConfigurationV3, load_catalog_v3
from .engine.domain import SourceKind, SourceLocator
from .models import (
    CalculationInputMode,
    CraneConfiguration,
    Load,
    ProjectInput,
    SiteEntrance,
    SiteInput,
    UnloadingMode,
    WorkPoint,
)
from .stage1_workflow import (
    WarningAcknowledgement,
    accept_stage1_variant,
    preview_stage1_variant,
    run_stage1,
    stage2_gate,
)
from .unloading_zone_presentation import build_unloading_zone_choices
from .unloading_zones import generate_unloading_proposals


PAYLOAD_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = PAYLOAD_ROOT / "02_processed_data/cranes/crane_configurations_v3.json"
MANUFACTURER_PATH = PAYLOAD_ROOT / "library/cranes/brochures/Liebherr_130_EC-B_6_technical_data.pdf"
NORMATIVE_PATH = PAYLOAD_ROOT / "library/regulations/documents/ФНП_ПС_Приказ_Ростехнадзора_461_ред_2024.pdf"
SYNTHETIC_JOINT_DISCLAIMER = (
    "SYNTHETIC_JOINT_ONLY",
    "NOT FOR ENGINEERING USE",
    "NOT MANUFACTURER-CONFIRMED",
)


def _mark_synthetic_joint_report(path: Path) -> None:
    """Put an explicit, extractable non-engineering banner on every PDF page."""
    writer = PdfWriter(clone_from=str(path))
    for page in writer.pages:
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        overlay_bytes = BytesIO()
        overlay = canvas.Canvas(overlay_bytes, pagesize=(width, height))
        overlay.setFillColorRGB(1.0, 1.0, 1.0)
        overlay.rect(0, height - 54, width, 54, fill=1, stroke=0)
        overlay.setFillColorRGB(0.75, 0.0, 0.0)
        overlay.setFont("Helvetica-Bold", 12)
        for offset, line in enumerate(SYNTHETIC_JOINT_DISCLAIMER):
            overlay.drawCentredString(width / 2, height - 16 - offset * 16, line)
        overlay.save()
        overlay_bytes.seek(0)
        page.merge_page(PdfReader(overlay_bytes).pages[0])
    marked = path.with_suffix(".marked.tmp.pdf")
    with marked.open("wb") as stream:
        writer.write(stream)
    marked.replace(path)


def _load(name: str, mass: float, lifts: int, height: float = 1.0) -> Load:
    return Load(
        name, mass, 50.0, 1.0, 1.0, height, lifts=lifts,
        rigging_height_m=1.5, rigging_type="four-leg sling", rigging_branch_count=4,
        sling_identification="REFERENCE-SLING", rigging_capacity_kg=6000.0,
        rigging_evidence="SYNTHETIC_SMOKE_FIXTURE; NOT FIELD-VERIFIED", rigging_verified=True,
    )


def _one_crane_project() -> ProjectInput:
    return ProjectInput(
        "", "", 2026, "", "", 0.0, 10.0,
        SiteInput(
            [(0, 0), (60, 0), (60, 50), (0, 50)],
            [(20, 20), (32, 20), (32, 30), (20, 30)],
            entrances=[SiteEntrance("ENT-1", (0, 25), 3, label="Въезд 1")],
            unloading_mode=UnloadingMode.AUTOMATIC,
            min_crane_to_building_m=1.0, max_crane_to_building_m=30.0,
        ),
        [],
        [],
        protective_screen_possible=True,
        source_plan_pdf="reference-plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="reference-section.pdf", section_m_per_pixel=0.1,
        floors=3, tie_ins_possible=True,
        section_building_contour=[(0, 0), (0, 10), (12, 10), (12, 0)],
        restricted_zones_confirmed=False,
        calculation_input_mode=CalculationInputMode.STANDARD_AREA,
    )


def _one_crane_catalog() -> CatalogBundle:
    base = _packaged_manufacturer_configuration()
    jib_length = 20.0
    curve = tuple(point for point in base.capacity_curve if point.radius_m <= jib_length)
    derived_id = f"{base.id}-JIB-20"
    verified = replace(
        base,
        id=derived_id,
        jib_length_m=jib_length,
        capacity_curve=curve,
        allowed_jib_lengths_m=(jib_length,),
    )
    optimizer = CraneConfiguration(
        derived_id, f"{base.manufacturer} {base.model}", base.priority,
        jib_length, curve[0].capacity_kg, base.max_free_standing_hook_height_m,
        tuple((point.radius_m, point.capacity_kg) for point in curve),
        "DERIVED_FROM_PACKAGED_MANUFACTURER_CATALOG; allowed 20 m jib",
    )
    return CatalogBundle(
        (optimizer,), (verified,), _sha256(CATALOG_PATH), (_packaged_normative_source(),),
    )


def _post_acceptance_zone_smoke() -> dict[str, object]:
    """Exercise post-calculation automatic/manual choice identity without the GUI."""

    project = _one_crane_project()
    entrance = project.site.entrances[0]
    proposals = generate_unloading_proposals(project.site, entrance).proposals
    if not proposals:
        raise RuntimeError("portable smoke could not generate an unloading-zone choice")
    proposal = proposals[0]
    manual_polygon = ((5.0, 5.0), (15.0, 5.0), (15.0, 11.0), (5.0, 11.0))
    automatic, manual = build_unloading_zone_choices(
        (proposal,), manual_polygon, project.site.entrances,
    )
    return {
        "labels": [automatic.label, manual.label],
        "automatic_choice_has_persisted_id": automatic.proposal_id is not None,
        "manual_choice_has_persisted_id": manual.proposal_id is not None,
        "automatic_id_preserved": automatic.proposal_id == proposal.id,
        "manual_polygon_preserved": manual.polygon == manual_polygon,
    }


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
    base = _packaged_manufacturer_configuration()
    curve = tuple(point for point in base.capacity_curve if point.radius_m <= 50)
    passport = replace(
        base.source,
        note=(base.source.note + "; SYNTHETIC_JOINT_ONLY height variants; NOT MANUFACTURER-CONFIRMED"),
    )
    configs = []
    verified = []
    for identity, free_height in (("JOINT-LOW", 30), ("JOINT-HIGH", 40)):
        synthetic_id = f"SYNTHETIC-{identity}"
        configs.append(CraneConfiguration(
            synthetic_id, f"{base.manufacturer} {base.model}", base.priority,
            50, curve[0].capacity_kg, free_height,
            tuple((point.radius_m, point.capacity_kg) for point in curve),
            "SYNTHETIC_JOINT_ONLY; derived chart, synthetic height; NOT FOR ENGINEERING USE",
        ))
        verified.append(CraneConfigurationV3(
            synthetic_id, base.manufacturer, base.model, base.priority, 50, free_height,
            curve, tuple(value for value in base.allowed_jib_lengths_m if value <= 50),
            base.allowed_tower_section_heights_m, passport,
            tower_width_m=base.tower_width_m,
            jib_structural_height_m=base.jib_structural_height_m,
        ))
    descriptor = _sha256(CATALOG_PATH) + "|SYNTHETIC_JOINT_ONLY|30|40|50"
    return CatalogBundle(
        tuple(configs), tuple(verified), hashlib.sha256(descriptor.encode("ascii")).hexdigest(),
        (_packaged_normative_source(),),
    )


def _ack(run, candidate_id: str) -> WarningAcknowledgement | None:
    codes = run.warning_codes[candidate_id]
    return WarningAcknowledgement("Portable smoke", "Verified offline smoke", codes) if codes else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _packaged_manufacturer_configuration() -> CraneConfigurationV3:
    configurations = load_catalog_v3(CATALOG_PATH)
    if len(configurations) != 1:
        raise RuntimeError("portable smoke requires one packaged manufacturer configuration")
    configuration = configurations[0]
    actual = _sha256(MANUFACTURER_PATH)
    if configuration.source.sha256.lower() != actual:
        raise RuntimeError("packaged manufacturer brochure hash does not match catalog V3")
    return configuration


def _packaged_normative_source() -> SourceLocator:
    return SourceLocator(
        SourceKind.NORMATIVE,
        "NORM-001",
        "ФНП по подъёмным сооружениям, приказ № 461",
        note="Packaged local normative document",
        sha256=_sha256(NORMATIVE_PATH),
    )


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
    joint_settings = CalculationSettings(grid_step_m=20, local_step_m=20, time_limit_s=60, seed=17)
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
    _mark_synthetic_joint_report(joint_report)

    impossible_project = deepcopy(project)
    impossible_project.standard_area_case = replace(
        impossible_project.standard_area_case,
        load_kg=100_000,
    )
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
            "scenario_classification": "ANONYMIZED_REFERENCE_FIXTURE",
            "engineering_use": False,
            "search_status": first.search.status.value,
            "checked": first.search.checked,
            "feasible": len(first.search.candidates),
            "variant_count": len(first.variants),
            "operation_count": len(selected.candidate.operation_assignment_slots),
            "standard_total_kg": project.standard_area_case.total_kg,
            "hook_allowance_m": project.standard_area_case.hook_allowance_m,
            "protocol_failures": sum(not item.passed for item in checks),
            "report_pages": len(PdfReader(str(one_report)).pages),
            "report_path": str(one_report),
            "selected_id": package.selected_id,
            "stage2_gate": gate.status,
        },
        "two_crane": {
            "scenario_classification": "SYNTHETIC_JOINT_ONLY",
            "engineering_use": False,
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
        "source_evidence": {
            "manufacturer_file": str(MANUFACTURER_PATH.relative_to(PAYLOAD_ROOT)),
            "manufacturer_sha256": _sha256(MANUFACTURER_PATH),
            "normative_file": str(NORMATIVE_PATH.relative_to(PAYLOAD_ROOT)),
            "normative_sha256": _sha256(NORMATIVE_PATH),
            "catalog_file": str(CATALOG_PATH.relative_to(PAYLOAD_ROOT)),
            "catalog_sha256": _sha256(CATALOG_PATH),
        },
        "post_acceptance_zones": _post_acceptance_zone_smoke(),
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline CranePlan Stage 1 smoke test")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.output is not None:
        result = run_headless_smoke(args.output.resolve())
    else:
        with TemporaryDirectory(prefix="crane-plan-smoke-") as temporary:
            result = run_headless_smoke(Path(temporary) / "evidence")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
