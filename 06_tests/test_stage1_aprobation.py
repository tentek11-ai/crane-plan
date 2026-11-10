from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from pypdf import PdfReader

from crane_plan.calculation_models import (
    CalculationSettings,
    CatalogBundle,
    SearchOutcome,
    SearchStatus,
    Stage1Issue,
)
from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.engine.verification import VerificationCheck, VerificationReport, VerificationStatus
from crane_plan.models import (
    CraneConfiguration,
    JointCranePlan,
    LiftRoute,
    Load,
    Placement,
    ProjectInput,
    RouteAlternative,
    RouteWaypoint,
    ScenarioResult,
    SiteInput,
    WorkPoint,
)


FIXTURE = Path(__file__).parent / "fixtures" / "aprobation" / "truzhennikov_anonymized.json"
PASSPORT = SourceLocator(SourceKind.PASSPORT, "liebherr-130-ec-b-6", "load chart", sha256="a" * 64)
NORMATIVE = SourceLocator(SourceKind.NORMATIVE, "stage1-reference", "engineering rule", sha256="b" * 64)


def _data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _project() -> ProjectInput:
    source = _data()["project"]
    loads = []
    for item in source["loads"]:
        length, width, height = item["dimensions_m"]
        loads.append(Load(
            item["name"], item["load_kg"], item["rigging_kg"], length, width, height,
            lifts=item["lifts"], rigging_height_m=item["rigging_height_m"],
            rigging_type="four-leg sling", rigging_branch_count=4,
            sling_identification="ANON-SLING", rigging_capacity_kg=6000.0,
            rigging_evidence="anonymized passport evidence", rigging_verified=True,
        ))
    points = [
        WorkPoint(
            item["point_m"][0], item["point_m"][1], item["level_m"],
            item["critical_load_indices"][0], item["id"],
            critical_load_indices=item["critical_load_indices"],
        )
        for item in source["work_points"]
    ]
    return ProjectInput(
        source["name"], source["city"], source["year"], "", "",
        source["pit_bottom_m"], source["parapet_m"],
        SiteInput(
            boundary=[tuple(item) for item in source["site_boundary"]],
            building=[tuple(item) for item in source["building_contour"]],
            unloading_zone=[tuple(item) for item in source["unloading_zone"]],
            min_crane_to_building_m=1.0,
            max_crane_to_building_m=30.0,
        ),
        loads,
        points,
        hours_per_day=source["hours_per_day"], utilization=source["utilization"],
        protective_screen_possible=True,
        source_plan_pdf="anonymized-plan.pdf", plan_m_per_pixel=source["plan_m_per_pixel"],
        source_section_pdf="anonymized-section.pdf", section_m_per_pixel=source["section_m_per_pixel"],
        floors=source["floors"], tie_ins_possible=source["tie_ins_possible"],
        tie_length_m=source["tie_length_m"], tie_angle_deg=source["tie_angle_deg"],
        section_building_contour=[tuple(item) for item in source["section_building_contour"]],
        restricted_zones_confirmed=True, loads_verified=True,
    )


def _catalog() -> CatalogBundle:
    optimizer = CraneConfiguration(
        "CFG-130-50", "Liebherr 130 EC-B 6", 1, 50.0, 6000.0, 44.4,
        ((10.0, 6000.0), (30.0, 4000.0), (50.0, 2500.0)), "verified passport",
    )
    verified = CraneConfigurationV3(
        "CFG-130-50", "Liebherr", "130 EC-B 6", 1, 50.0, 44.4,
        (CapacityPoint(10.0, 6000.0), CapacityPoint(30.0, 4000.0), CapacityPoint(50.0, 2500.0)),
        (40.0, 45.0, 50.0), (5.0,), PASSPORT,
        tower_width_m=1.8, jib_structural_height_m=2.1,
    )
    return CatalogBundle((optimizer,), (verified,), "c" * 64, (NORMATIVE,))


def _operation_ids(project: ProjectInput) -> tuple[str, ...]:
    return tuple(
        f"OP-W{point_index + 1}-L{load_index + 1}"
        for point_index, point in enumerate(project.work_points)
        for load_index in point.assigned_load_indices()
        if project.loads[load_index].active
    )


def _route(project: ProjectInput, operation_id: str, slot: int) -> LiftRoute:
    point_index = int(operation_id.split("-")[1][1:]) - 1
    point = project.work_points[point_index]
    return LiftRoute(
        f"{operation_id}-K{slot}",
        (
            RouteWaypoint(11.5, 14.0, 67.0, "START"),
            RouteWaypoint(point.x, point.y, 67.0, "END"),
        ),
        67.0,
        (RouteAlternative("verified", True, 3.0, 70.0),),
        "d" * 64,
    )


def _placement(slot: int, assigned_points: list[int]) -> Placement:
    x = 48.0 if slot == 1 else 78.0
    accepted = 64.4 if slot == 1 else 69.4
    sections = 4 if slot == 1 else 5
    return Placement(
        f"CFG-130-50-K{slot}", "Liebherr 130 EC-B 6", x, 10.0,
        assigned_points, 50.0, 65.5, jib_length_m=50.0,
        jib_level_m=accepted, max_free_standing_height_m=44.4,
        accepted_crane_height_m=accepted, tie_in_levels_m=[38.4],
        tie_in_stage_sections=[sections], total_additional_sections=sections,
        required_tie_length_m=12.0, tie_geometry_ok=True, tie_nearest_floors=[13],
    )


def _candidate(project: ProjectInput, *, two: bool = False) -> ScenarioResult:
    operation_ids = _operation_ids(project)
    if two:
        placements = [_placement(1, [0, 2]), _placement(2, [1])]
        slot_by_point = {0: 1, 1: 2, 2: 1}
        joint = JointCranePlan(
            30.0, 4.0, 4.0, 5.0, 2, 1, True, 160.0,
            overlap_polygon=[(40.0, 10.0), (65.0, 10.0), (65.0, 45.0), (40.0, 45.0)],
            rules=["Only one crane carries a load in the overlap"],
            jib_structural_height_m=2.1, tower_protection_radius_m=0.9,
            combined_tower_envelope_m=1.8,
            schedule_stages=["K1 works", "handover", "K2 works", "return"],
            minimum_vertical_clearance_m=1.0,
        )
    else:
        placements = [_placement(1, [0, 1, 2])]
        slot_by_point = {0: 1, 1: 1, 2: 1}
        joint = None
    routes = []
    assignments = {}
    for operation_id in operation_ids:
        point_index = int(operation_id.split("-")[1][1:]) - 1
        slot = slot_by_point[point_index]
        route = _route(project, operation_id, slot)
        routes.append(route)
        assignments[route.operation_id] = slot
    total_lifts = sum(
        project.loads[load_index].lifts
        for point in project.work_points for load_index in point.assigned_load_indices()
    )
    return ScenarioResult(
        "PASS", placements, [], [], calendar_days=18.0 if not two else 12.0,
        joint_plan=joint, total_active_lifts=total_lifts, accounted_lifts=total_lifts,
        crane_work_hours=[240.0] * len(placements), routes=routes,
        operation_assignment_slots=assignments, capacity_reserve_ratio=0.18,
        stage1_release_verified=True,
    )


def _checks() -> tuple[VerificationCheck, ...]:
    return (
        VerificationCheck(
            "CAPACITY", True, 2950.0, 4000.0, "kg", "OP-W1-L1-K1", "K1", (PASSPORT,),
        ),
    )


def _patch_search(monkeypatch, project: ProjectInput, *, status: SearchStatus = SearchStatus.COMPLETE):
    import crane_plan.stage1_workflow as workflow

    candidates = (_candidate(project), _candidate(project, two=True))
    outcome = SearchOutcome(status, candidates, 42, 1.25)
    monkeypatch.setattr(workflow, "search_candidates", lambda *args, **kwargs: outcome)
    verification = SimpleNamespace(
        release_allowed=True,
        engine_result=SimpleNamespace(
            verification=VerificationReport(VerificationStatus.VALID, _checks())
        ),
    )
    monkeypatch.setattr(workflow, "verify_candidate", lambda *args, **kwargs: verification)
    return outcome


def test_fixture_is_anonymized_and_expands_all_critical_operations():
    from crane_plan.stage1_search import expand_stage1_operations

    raw = FIXTURE.read_text(encoding="utf-8").lower()
    data = _data()
    project = _project()
    operations = expand_stage1_operations(project)

    assert data["expected"]["active_operation_count"] == 5
    assert len(operations) == 5
    assert [item.request_id for item in operations] == [
        "W1-L1-unloading", "W1-L2-unloading", "W2-L1-unloading",
        "W2-L3-unloading", "W3-L3-unloading",
    ]
    for forbidden in ("@", "труженников", "мигин", "tentek"):
        assert forbidden not in raw


def test_fixture_workflow_is_deterministic_and_keeps_one_and_two_crane_variants(monkeypatch):
    from crane_plan.calculation_package import ranked_variant_fingerprint
    from crane_plan.stage1_workflow import run_stage1

    project = _project()
    _patch_search(monkeypatch, project)
    settings = CalculationSettings(seed=17, priority="balanced")

    first = run_stage1(project, _catalog(), settings)
    second = run_stage1(project, _catalog(), settings)

    assert [item.candidate_id for item in first.variants] == [item.candidate_id for item in second.variants]
    assert [ranked_variant_fingerprint(item) for item in first.variants] == [
        ranked_variant_fingerprint(item) for item in second.variants
    ]
    assert {len(item.candidate.placements) for item in first.variants} == {1, 2}
    assert all(not any(not check.passed for check in first.protocols[item.candidate_id]) for item in first.variants)


def test_fixture_acceptance_writes_current_package_and_exact_sheet_count(monkeypatch, tmp_path):
    from crane_plan.stage1_workflow import accept_stage1_variant, run_stage1, stage2_gate

    project = _project()
    _patch_search(monkeypatch, project)
    settings = CalculationSettings(seed=17)
    run = run_stage1(project, _catalog(), settings)
    selected = next(item for item in run.variants if len(item.candidate.placements) == 1)
    report = tmp_path / "reports" / "stage1.pdf"

    package = accept_stage1_variant(run, selected.candidate_id, report, tmp_path / "project")

    assert len(PdfReader(str(report)).pages) == 2
    assert len(package.sheets) == 2
    gate = stage2_gate(tmp_path / "project", project, settings, _catalog().digest, run.algorithm_version)
    assert gate.unlocked and gate.status == "CURRENT"


def test_fixture_two_crane_preview_has_plan_section_and_joint_schedule(monkeypatch, tmp_path):
    from crane_plan.stage1_workflow import preview_stage1_variant, run_stage1

    project = _project()
    _patch_search(monkeypatch, project, status=SearchStatus.TIME_LIMITED)
    settings = CalculationSettings(seed=17)
    run = run_stage1(project, _catalog(), settings)
    selected = next(item for item in run.variants if len(item.candidate.placements) == 2)
    output = tmp_path / "project" / "reports" / "two-crane.pdf"

    preview_stage1_variant(
        run, selected.candidate_id, output,
        project_dir=tmp_path / "project", current_project=project, current_settings=settings,
    )

    reader = PdfReader(str(output))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert len(reader.pages) == 3
    assert "TIME_LIMITED" in text


def test_fixture_no_result_preserves_all_diagnostics_and_caps_summary(monkeypatch):
    import crane_plan.stage1_workflow as workflow
    from crane_plan.stage1_workflow import run_stage1

    diagnostics = tuple(
        Stage1Issue(code, message, f"candidate[{index}]")
        for index, (code, message) in enumerate((
            ("SEARCH_REACH", "required 52 m, available 50 m"),
            ("SEARCH_CAPACITY", "required 2950 kg, available 2500 kg"),
            ("SEARCH_HEIGHT", "required 67 m, available 64.4 m"),
            ("SEARCH_ROUTE", "minimum clearance 1.5 m, required 3 m"),
            ("SEARCH_GEOMETRY", "crane axis outside admissible contour"),
            ("SEARCH_ASSIGNMENT", "no complete operation assignment"),
        ))
    )
    monkeypatch.setattr(
        workflow, "search_candidates",
        lambda *args, **kwargs: SearchOutcome(SearchStatus.NO_FEASIBLE, (), 99, 3.5, diagnostics),
    )

    run = run_stage1(_project(), _catalog(), CalculationSettings(seed=17))

    assert run.diagnostics == diagnostics
    assert len(run.issue_summary) == 5
    assert "99" in run.no_result_reason
    assert all(item.message in [issue.message for issue in run.diagnostics] for item in diagnostics)
