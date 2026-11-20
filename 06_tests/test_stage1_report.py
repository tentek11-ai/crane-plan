from __future__ import annotations

from dataclasses import replace

import pytest
from pypdf import PdfReader

from crane_plan.calculation_models import (
    CalculationSettings,
    RankedVariant,
    SearchOutcome,
    SearchStatus,
    VariantMetrics,
)
from crane_plan.engine.verification import VerificationCheck
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import (
    CalculationInputMode,
    JointCranePlan,
    LiftRoute,
    Load,
    LogisticsZone,
    LogisticsZoneKind,
    LogisticsZoneOrigin,
    LogisticsZoneState,
    Placement,
    ProjectInput,
    RouteAlternative,
    RouteWaypoint,
    SOZRContour,
    SOZRPlan,
    SOZRPoint,
    SOZRRestrictionClass,
    ScenarioResult,
    SiteInput,
    UnloadingMode,
    UnloadingZoneSelection,
    WorkPoint,
)


def _project() -> ProjectInput:
    return ProjectInput(
        "Жилой дом", "Москва", 2026, "", "", -3.0, 61.0,
        SiteInput(
            boundary=[(-50.0, -40.0), (90.0, -40.0), (90.0, 80.0), (-50.0, 80.0)],
            building=[(0.0, 0.0), (42.0, 0.0), (42.0, 24.0), (0.0, 24.0)],
            unloading_zone=[(-35.0, -15.0), (-20.0, -15.0), (-20.0, -3.0), (-35.0, -3.0)],
            storage_zones=[[(-18.0, 35.0), (-5.0, 35.0), (-5.0, 48.0), (-18.0, 48.0)]],
        ),
        [Load("Щит опалубки", 1800.0, 200.0, 3.0, 1.0, 2.5, lifts=24)],
        [
            WorkPoint(32.0, 12.0, 58.0, 0, "ТПГ-1"),
            WorkPoint(12.0, 12.0, 58.0, 0, "ТПГ-2"),
        ],
        floors=20,
        section_building_contour=[(0.0, 0.0), (20.0, 0.0), (20.0, 64.0), (0.0, 64.0)],
    )


def _route(operation: str, crane_x: float) -> LiftRoute:
    return LiftRoute(
        operation,
        (
            RouteWaypoint(-28.0, -9.0, 65.0, "START"),
            RouteWaypoint(crane_x, 12.0, 65.0, "SLEW"),
            RouteWaypoint(32.0, 12.0, 65.0, "END"),
        ),
        65.0,
        (RouteAlternative("verified", True, 3.0, 68.0),),
        "a" * 64,
    )


def _sozr(crane_id: str, x: float, y: float, route: LiftRoute) -> SOZRPlan:
    contour = SOZRContour(
        "ZONE-1",
        ((18.0, -8.0), (31.0, -8.0), (31.0, 1.0), (18.0, 1.0)),
        SOZRRestrictionClass.PERMANENT,
        12.0,
        "Пронос груза запрещён",
    )
    points = (
        SOZRPoint(f"{crane_id}-1", 18.0, -8.0, 214.0, 30.0, SOZRRestrictionClass.PERMANENT, "ZONE-1", 12.0, "Стоп"),
        SOZRPoint(f"{crane_id}-2", 31.0, 1.0, 286.0, 28.0, SOZRRestrictionClass.PERMANENT, "ZONE-1", 12.0, "Стоп"),
    )
    return SOZRPlan(crane_id, 50.0, (contour,), (), points, (route,), "SOZR-1.0", x, y)


def _placement(slot: int, *, two: bool) -> Placement:
    x = -12.0 if slot == 1 else 54.0
    work_number = slot if two else 1
    route = _route(f"OP-W{work_number}-L1-K{slot}", x)
    accepted = 64.4 if slot == 1 else 69.4
    sections = 4 if slot == 1 else 5
    return Placement(
        f"LIEBHERR-130-ECB-6-{slot}", "Liebherr 130 EC-B 6", x, 12.0,
        [slot - 1] if two else [0, 1], 50.0, 58.0 + 3.1 * (slot - 1), 50.0,
        jib_level_m=60.0 + 3.1 * (slot - 1),
        allowed_sector_start_deg=20.0,
        allowed_sector_end_deg=320.0,
        max_free_standing_height_m=44.4,
        accepted_crane_height_m=accepted,
        tie_in_levels_m=[38.4],
        tie_in_stage_sections=[sections],
        total_additional_sections=sections,
        required_tie_length_m=12.0,
        tie_geometry_ok=True,
        tie_nearest_floors=[12],
        sozr_plan=_sozr(f"K{slot}", x, 12.0, route),
    )


def _variant(*, two: bool, time_limited: bool = False) -> RankedVariant:
    placements = [_placement(1, two=two)]
    routes = [_route("OP-W1-L1-K1", placements[0].x)]
    joint = None
    if two:
        placements.append(_placement(2, two=two))
        routes.append(_route("OP-W2-L1-K2", placements[1].x))
        joint = JointCranePlan(
            66.0, 5.0, 5.0, 3.1, 2, 2, True, 120.0,
            overlap_polygon=[(10.0, 2.0), (30.0, 2.0), (30.0, 22.0), (10.0, 22.0)],
            rules=["Один груз в общей зоне"],
            jib_structural_height_m=2.1,
            tower_protection_radius_m=0.9,
            combined_tower_envelope_m=1.8,
            schedule_stages=["К1 работает", "Передача", "К2 работает", "Возврат"],
            minimum_vertical_clearance_m=1.0,
        )
    else:
        routes.append(_route("OP-W2-L1-K1", placements[0].x))
    candidate = ScenarioResult(
        "PASS_WITH_CONDITIONS" if two else "PASS",
        placements,
        ["TIME_LIMITED"] if time_limited else [],
        [],
        joint_plan=joint,
        total_active_lifts=24,
        accounted_lifts=24,
        crane_work_hours=[8.0] * len(placements),
        routes=routes,
        capacity_reserve_ratio=0.25,
        stage1_release_verified=True,
    )
    metrics = VariantMetrics(
        "balanced", (0.35, 0.35, 0.30),
        {"duration_days": 1.0, "cost_or_complexity": float(len(placements)), "technical_reserve": 0.25},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        {"duration": 0.0, "cost_or_complexity": 0.0, "technical_route": 0.0},
        0.0, False, "organizational_complexity", "Стоимость не рассчитана",
    )
    return RankedVariant("variant-two" if two else "variant-one", candidate, metrics, 1, "Отобран")


def _protocol() -> tuple[VerificationCheck, ...]:
    return (
        VerificationCheck("LOAD_CAPACITY", True, 2000.0, 4000.0, "kg", "OP-W1-L1-K1", "K1", ()),
        VerificationCheck("ROUTE_CLEARANCE", True, 3.0, 3.0, "m", "OP-W1-L1-K1", "K1", ()),
    )


def _metadata(status: SearchStatus = SearchStatus.COMPLETE):
    from crane_plan.stage1_report import Stage1ReportMetadata

    return Stage1ReportMetadata(
        search_status=status,
        catalog_digest="c" * 64,
        catalog_version="catalog-v3-test",
        algorithm_version="stage1-test-9.9",
    )


def _text(path):
    reader = PdfReader(str(path))
    return reader, [page.extract_text() or "" for page in reader.pages]


def test_one_crane_report_has_exactly_plan_and_section_pages(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    output = generate_stage1_report(
        tmp_path / "one.pdf", _project(), _variant(two=False), _protocol(),
        metadata=_metadata(SearchStatus.TIME_LIMITED),
    )
    reader, pages = _text(output)

    assert len(reader.pages) == 2
    assert "СТРОЙГЕНПЛАН" in pages[0]
    assert "ВЫСОТНАЯ ПРИВЯЗКА" in pages[1]
    assert "variant-one" in "\n".join(pages)
    assert "TIME_LIMITED" in "\n".join(pages)
    assert "CranePlan Stage 1" in "\n".join(pages)
    assert "LIEBHERR-130-ECB-6-1" in "\n".join(pages)


def test_stage1_report_marks_logistics_as_provisional_and_non_blocking(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=False)
    suggestion = LogisticsZone(
        "UNLOAD-K1",
        LogisticsZoneKind.UNLOADING,
        [(-18, -12), (-8, -12), (-8, -5), (-18, -5)],
        (1,),
        variant.candidate_id,
        LogisticsZoneOrigin.GENERATED,
        "A20",
        state=LogisticsZoneState.PREVIEW,
    )
    variant = replace(
        variant,
        candidate=replace(variant.candidate, suggested_logistics_zones=[suggestion]),
    )

    output = generate_stage1_report(
        tmp_path / "logistics.pdf", _project(), variant, _protocol(), metadata=_metadata(),
    )
    _, pages = _text(output)
    text = "\n".join(pages)

    assert "UNLOAD-K1 — ПРЕДВАРИТЕЛЬНО" in pages[0]
    assert "ЛОГИСТИЧЕСКИЕ ЗОНЫ НЕ УЧАСТВОВАЛИ В ВЫБОРЕ КРАНА" in text


def test_minimal_report_needs_no_fake_operations_and_warns_on_every_sheet(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report
    from crane_plan.unloading_zones import generate_unloading_proposals, snap_entrance_to_boundary

    project = _project()
    project.calculation_input_mode = CalculationInputMode.STANDARD_AREA
    project.loads = []
    project.work_points = []
    project.restricted_zones_confirmed = False
    project.site.unloading_mode = UnloadingMode.AUTOMATIC
    entrance = snap_entrance_to_boundary((-30.0, -40.0), project.site.boundary, "ENT-1")
    proposal = generate_unloading_proposals(project.site, entrance).proposals[0]
    project.site.entrances = [entrance]
    project.site.unloading_proposals = [proposal]
    project.site.unloading_selection = UnloadingZoneSelection([proposal.id], True)
    project.site.unloading_zone = list(proposal.working_polygon)
    variant = _variant(two=False)
    variant = replace(
        variant,
        candidate=replace(
            variant.candidate,
            routes=[],
            total_active_lifts=0,
            accounted_lifts=0,
            crane_work_hours=[],
        ),
    )
    protocol = (
        VerificationCheck(
            "CONTINUOUS_SERVICE_REGION", True, "connected", "whole building", "",
            None, None, (), review_required=True,
        ),
    )

    output = generate_stage1_report(
        tmp_path / "minimal.pdf", project, variant, protocol, metadata=_metadata(),
    )
    reader, pages = _text(output)

    assert len(reader.pages) == 2
    assert all("ЗАПРЕТНЫЕ И ОПАСНЫЕ ЗОНЫ НЕ ПОДТВЕРЖДЕНЫ" in text for text in pages)
    assert "В1" in pages[0]
    assert proposal.id in pages[0]


def test_plan_contains_routes_sozr_labels_and_matching_restriction_table(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    output = generate_stage1_report(tmp_path / "plan.pdf", _project(), _variant(two=False), _protocol(), metadata=_metadata())
    _, pages = _text(output)
    plan = pages[0]

    assert "Маршрут OP-W1-L1-K1" in plan
    assert "K1-1" in plan and "K1-2" in plan
    assert "ТОЧКИ ОГРАНИЧЕНИЯ СОЗР" in plan
    assert plan.count("K1-1") >= 2
    assert plan.count("K1-2") >= 2
    assert "Пройдено 2 из 2" in plan


def test_two_crane_report_has_section_separation_and_joint_schedule(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    output = generate_stage1_report(tmp_path / "two.pdf", _project(), _variant(two=True), _protocol(), metadata=_metadata())
    reader, pages = _text(output)
    all_text = "\n".join(pages)

    assert len(reader.pages) == 3
    assert "К1" in pages[1] and "К2" in pages[1]
    assert "чистый зазор 1.0 м" in pages[1]
    assert "ГРАФИК СОВМЕСТНОЙ РАБОТЫ" in pages[2]
    assert "Высотное разделение" in pages[2]
    assert "Один груз в общей зоне" in all_text
    assert "Подтверждённые стадии" in pages[2]
    assert "ЭТАП 1" in pages[2] and "ЭТАП 4" in pages[2]


def test_report_rejects_unreleased_or_failed_variant_without_writing(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    target = tmp_path / "blocked.pdf"
    variant = _variant(two=False)
    blocked = replace(variant, candidate=replace(variant.candidate, stage1_release_verified=False))

    try:
        generate_stage1_report(target, _project(), blocked, _protocol(), metadata=_metadata())
    except ValueError as exc:
        assert "провер" in str(exc).lower() or "выпуск" in str(exc).lower()
    else:
        raise AssertionError("unreleased variant was rendered")
    assert not target.exists()


def test_report_rejects_failed_protocol_or_missing_verified_routes(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    failed_target = tmp_path / "failed-check.pdf"
    failed_protocol = (replace(_protocol()[0], passed=False), *_protocol()[1:])
    try:
        generate_stage1_report(failed_target, _project(), _variant(two=False), failed_protocol, metadata=_metadata())
    except ValueError as exc:
        assert "протокол" in str(exc).lower() or "провер" in str(exc).lower()
    else:
        raise AssertionError("failed verification protocol was rendered")
    assert not failed_target.exists()

    route_target = tmp_path / "missing-routes.pdf"
    variant = _variant(two=False)
    without_routes = replace(variant, candidate=replace(variant.candidate, routes=[]))
    try:
        generate_stage1_report(route_target, _project(), without_routes, _protocol(), metadata=_metadata())
    except ValueError as exc:
        assert "маршрут" in str(exc).lower()
    else:
        raise AssertionError("variant without verified routes was rendered")
    assert not route_target.exists()


def test_joint_schedule_table_uses_verified_stage_labels(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    stages = ("К1: подъём", "Общая зона свободна", "К2: подъём", "Возврат допуска")
    joint = replace(variant.candidate.joint_plan, schedule_stages=list(stages))
    variant = replace(variant, candidate=replace(variant.candidate, joint_plan=joint))
    output = generate_stage1_report(tmp_path / "stages.pdf", _project(), variant, _protocol(), metadata=_metadata())
    _, pages = _text(output)

    schedule = pages[2]
    for index, stage in enumerate(stages, 1):
        assert f"Этап {index}: {stage}" in schedule


def test_metadata_preserves_every_full_passport_digest(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    first = SourceLocator(SourceKind.PASSPORT, "130-ECB-6", "p. 1", sha256="a" * 64)
    second = SourceLocator(SourceKind.PASSPORT, "150-ECB-8", "p. 2", sha256="b" * 64)
    protocol = (
        replace(_protocol()[0], sources=(first, second)),
        _protocol()[1],
    )
    output = generate_stage1_report(tmp_path / "digests.pdf", _project(), _variant(two=True), protocol, metadata=_metadata())
    _, pages = _text(output)
    text = "\n".join(pages)

    assert "a" * 64 in text
    assert "b" * 64 in text


def test_real_time_limited_outcome_survives_ranking_into_typed_report_metadata(tmp_path):
    from crane_plan.stage1_report import Stage1ReportMetadata, generate_stage1_report
    from crane_plan.variant_ranking import rank_balanced

    outcome = SearchOutcome(SearchStatus.TIME_LIMITED, (_variant(two=False).candidate,), 17, 12.5)
    ranked = rank_balanced(_project(), outcome.candidates, CalculationSettings())
    metadata = Stage1ReportMetadata.from_search_outcome(
        outcome,
        catalog_digest="d" * 64,
        catalog_version="catalog-real-3.4",
        algorithm_version="engine-real-7.2",
    )
    output = generate_stage1_report(
        tmp_path / "outcome.pdf", _project(), ranked[0], _protocol(), metadata=metadata,
    )
    _, pages = _text(output)
    text = "\n".join(pages)

    assert "TIME_LIMITED" in text
    assert "catalog-real-3.4" in text
    assert "d" * 64 in text
    assert "engine-real-7.2" in text


def test_every_sheet_uses_selected_variant_identity_and_minimal_calculation_footer(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = replace(_variant(two=True), candidate_id="SELECTED-VARIANT-Z", rank=3)
    output = generate_stage1_report(
        tmp_path / "identity.pdf", _project(), variant, _protocol(), metadata=_metadata(),
    )
    _, pages = _text(output)

    for sheet, text in enumerate(pages, 1):
        assert "SELECTED-VARIANT-Z" in text
        assert "Ранг 3" in text or "ранг 3" in text
        assert f"Лист {sheet} из 3" in text
        assert "Организация" not in text
        assert "Разраб." not in text
        assert "Пров." not in text
        assert "Утв." not in text
        assert "ППРк" not in text


def test_joint_page_is_derived_from_selected_variant_not_default_script(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    first = replace(
        variant.candidate.placements[0], crane_id="CFG-ALPHA", model="MODEL ALPHA",
        accepted_crane_height_m=74.4, jib_length_m=45.0,
        allowed_sector_start_deg=11.0, allowed_sector_end_deg=123.0,
    )
    second = replace(
        variant.candidate.placements[1], crane_id="CFG-BETA", model="MODEL BETA",
        accepted_crane_height_m=79.4, jib_length_m=55.0,
        allowed_sector_start_deg=201.0, allowed_sector_end_deg=319.0,
    )
    routes = [replace(variant.candidate.routes[0], operation_id="OP-W1-L1-ROUTE-ALPHA"),
              replace(variant.candidate.routes[1], operation_id="OP-W2-L1-ROUTE-BETA")]
    first = replace(
        first,
        assigned_work_points=[1],
        sozr_plan=replace(first.sozr_plan, critical_routes=(routes[1],)),
    )
    second = replace(
        second,
        assigned_work_points=[0],
        sozr_plan=replace(second.sozr_plan, critical_routes=(routes[0],)),
    )
    joint = replace(
        variant.candidate.joint_plan,
        rules=["RULE-SPECIAL-17", "RULE-SPECIAL-29"],
        schedule_stages=["STAGE-A", "STAGE-B", "STAGE-C", "STAGE-D"],
        tower_protection_radius_m=1.35,
        combined_tower_envelope_m=2.70,
    )
    candidate = replace(
        variant.candidate,
        placements=[first, second], routes=routes, joint_plan=joint,
        operation_assignment_slots={"OP-W1-L1-ROUTE-ALPHA": 2, "OP-W2-L1-ROUTE-BETA": 1},
    )
    variant = replace(variant, candidate=candidate)
    output = generate_stage1_report(
        tmp_path / "derived.pdf", _project(), variant, _protocol(), metadata=_metadata(),
    )
    _, pages = _text(output)
    schedule = pages[2]

    for token in (
        "CFG-ALPHA", "MODEL ALPHA", "74.4", "45.0", "11", "123",
        "CFG-BETA", "MODEL BETA", "79.4", "55.0", "201", "319",
        "OP-W1-L1-ROUTE-ALPHA -> К2", "OP-W2-L1-ROUTE-BETA -> К1", "RULE-SPECIAL-17", "RULE-SPECIAL-29",
        "STAGE-A", "STAGE-D", "1.35", "2.70",
    ):
        assert token in schedule
    assert "ОЖИДАНИЕ вне общей зоны" not in schedule
    assert "Сектор К1 открыт" not in schedule


def test_stage1_table_and_metadata_fonts_meet_print_minimum():
    from crane_plan.stage1_report import METADATA_FONT_SIZE, SOZR_TABLE_FONT_SIZE

    assert METADATA_FONT_SIZE >= 7.0
    assert SOZR_TABLE_FONT_SIZE >= 7.0


def test_joint_page_preserves_all_assignments_and_routes_without_truncation(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    project = replace(
        _project(),
        work_points=[WorkPoint(float(index), 12.0, 58.0, 0, f"ТПГ-{index}") for index in range(1, 13)],
    )
    template = variant.candidate.routes[0]
    operation_ids = [f"OP-W{index}-L1-VERIFIED" for index in range(1, 13)]
    routes = [replace(template, operation_id=operation_id) for operation_id in operation_ids]
    assignments = {operation_id: 1 + index % 2 for index, operation_id in enumerate(operation_ids)}
    candidate = replace(variant.candidate, routes=routes, operation_assignment_slots=assignments)
    variant = replace(variant, candidate=candidate)

    output = generate_stage1_report(
        tmp_path / "many-routes.pdf", project, variant, _protocol(), metadata=_metadata(),
    )
    _, pages = _text(output)
    schedule = pages[2]
    for operation_id in operation_ids:
        assert operation_id in schedule
        assert f"{operation_id} -> К{assignments[operation_id]}" in schedule


def test_metadata_fits_three_full_digests_and_fails_closed_when_geometry_is_impossible(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    sources = tuple(
        SourceLocator(SourceKind.PASSPORT, f"PASSPORT-{index}", f"p. {index}", sha256=f"{index:x}" * 64)
        for index in range(1, 4)
    )
    protocol = (replace(_protocol()[0], sources=sources), _protocol()[1])
    output = generate_stage1_report(
        tmp_path / "three-digests.pdf", _project(), _variant(two=True), protocol, metadata=_metadata(),
    )
    _, pages = _text(output)
    text = "\n".join(pages)
    for source in sources:
        assert source.sha256 in text

    excessive = tuple(
        SourceLocator(SourceKind.PASSPORT, f"PASSPORT-{index}", f"p. {index}", sha256=f"{index % 16:x}" * 64)
        for index in range(1, 21)
    )
    blocked = tmp_path / "too-many-digests.pdf"
    try:
        generate_stage1_report(
            blocked, _project(), _variant(two=True),
            (replace(_protocol()[0], sources=excessive), _protocol()[1]),
            metadata=_metadata(),
        )
    except ValueError as exc:
        assert "метадан" in str(exc).lower() or "помещ" in str(exc).lower()
    else:
        raise AssertionError("oversized metadata was silently rendered")
    assert not blocked.exists()


def test_non_fixed_two_crane_routes_resolve_owners_without_missing_text(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    project = _project()
    variant = _variant(two=True)
    first = replace(variant.candidate.placements[0], assigned_work_points=[0])
    second = replace(variant.candidate.placements[1], assigned_work_points=[1])
    routes = [
        replace(variant.candidate.routes[0], operation_id="OP-W1-L1"),
        replace(variant.candidate.routes[1], operation_id="OP-W2-L1"),
    ]
    candidate = replace(
        variant.candidate,
        placements=[first, second], routes=routes, operation_assignment_slots={},
    )
    variant = replace(variant, candidate=candidate)

    output = generate_stage1_report(
        tmp_path / "non-fixed.pdf", project, variant, _protocol(), metadata=_metadata(),
    )
    _, pages = _text(output)
    schedule = pages[2]
    assert "OP-W1-L1 -> К1" in schedule
    assert "OP-W2-L1 -> К2" in schedule
    assert "назначение не задано" not in schedule
    assert "маршрут отсутствует" not in schedule


def test_release_rejects_ambiguous_owner_or_assignment_without_route(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    ambiguous_route = replace(variant.candidate.routes[0], operation_id="OP-W1-L1")
    ambiguous = replace(
        variant,
        candidate=replace(
            variant.candidate,
            routes=[ambiguous_route, variant.candidate.routes[1]], operation_assignment_slots={},
            placements=[
                replace(variant.candidate.placements[0], assigned_work_points=[0]),
                replace(variant.candidate.placements[1], assigned_work_points=[0]),
            ],
        ),
    )
    ambiguous_target = tmp_path / "ambiguous.pdf"
    try:
        generate_stage1_report(
            ambiguous_target, _project(), ambiguous, _protocol(), metadata=_metadata(),
        )
    except ValueError as exc:
        assert "владел" in str(exc).lower() or "назнач" in str(exc).lower()
    else:
        raise AssertionError("ambiguous route owner was released")
    assert not ambiguous_target.exists()

    missing_active = replace(
        variant,
        candidate=replace(
            variant.candidate,
            routes=[replace(variant.candidate.routes[0], operation_id="OP-W1-L1")],
            operation_assignment_slots={},
            placements=[
                replace(variant.candidate.placements[0], assigned_work_points=[0]),
                replace(variant.candidate.placements[1], assigned_work_points=[1]),
            ],
        ),
    )
    missing_active_target = tmp_path / "missing-active-route.pdf"
    try:
        generate_stage1_report(
            missing_active_target, _project(), missing_active, _protocol(), metadata=_metadata(),
        )
    except ValueError as exc:
        assert "OP-W2-L1" in str(exc) and "маршрут" in str(exc).lower()
    else:
        raise AssertionError("active operation without a verified route was released")
    assert not missing_active_target.exists()

    missing = replace(
        variant,
        candidate=replace(
            variant.candidate,
            routes=[variant.candidate.routes[0]],
            operation_assignment_slots={"MISSING-OPERATION": 1},
        ),
    )
    missing_target = tmp_path / "missing-route.pdf"
    try:
        generate_stage1_report(
            missing_target, _project(), missing, _protocol(), metadata=_metadata(),
        )
    except ValueError as exc:
        assert "маршрут" in str(exc).lower()
    else:
        raise AssertionError("assignment without a verified route was released")
    assert not missing_target.exists()


def test_release_rejects_unused_same_base_assignment_alias(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    candidate = replace(
        variant.candidate,
        operation_assignment_slots={"OP-W1-L1-UNUSED": 2},
    )
    target = tmp_path / "unused-same-base-alias.pdf"

    with pytest.raises(ValueError, match="назнач|маршрут|соответ"):
        generate_stage1_report(
            target,
            _project(),
            replace(variant, candidate=candidate),
            _protocol(),
            metadata=_metadata(),
        )

    assert not target.exists()


def test_release_rejects_suffix_workpoint_owner_conflict(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    placements = [
        replace(variant.candidate.placements[0], assigned_work_points=[1]),
        replace(variant.candidate.placements[1], assigned_work_points=[0]),
    ]
    target = tmp_path / "suffix-workpoint-conflict.pdf"

    with pytest.raises(ValueError, match="владел|противореч|назнач"):
        generate_stage1_report(
            target,
            _project(),
            replace(variant, candidate=replace(variant.candidate, placements=placements)),
            _protocol(),
            metadata=_metadata(),
        )

    assert not target.exists()


def test_release_rejects_sozr_explicit_owner_conflict(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    first_route = replace(variant.candidate.routes[0], operation_id="OP-W1-L1")
    placements = list(variant.candidate.placements)
    placements[0] = replace(
        placements[0],
        sozr_plan=replace(placements[0].sozr_plan, critical_routes=()),
    )
    placements[1] = replace(
        placements[1],
        sozr_plan=replace(placements[1].sozr_plan, critical_routes=(first_route,)),
    )
    candidate = replace(
        variant.candidate,
        placements=placements,
        routes=[first_route, variant.candidate.routes[1]],
        operation_assignment_slots={"OP-W1-L1": 1},
    )
    target = tmp_path / "sozr-explicit-conflict.pdf"

    with pytest.raises(ValueError, match="владел|противореч|назнач"):
        generate_stage1_report(
            target,
            _project(),
            replace(variant, candidate=candidate),
            _protocol(),
            metadata=_metadata(),
        )

    assert not target.exists()


def test_release_accepts_owner_evidence_that_agrees(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    variant = _variant(two=True)
    assignments = {
        route.operation_id: slot
        for slot, route in enumerate(variant.candidate.routes, 1)
    }
    candidate = replace(variant.candidate, operation_assignment_slots=assignments)

    output = generate_stage1_report(
        tmp_path / "owner-evidence-agrees.pdf",
        _project(),
        replace(variant, candidate=candidate),
        _protocol(),
        metadata=_metadata(),
    )
    _, pages = _text(output)

    assert "OP-W1-L1-K1 -> К1" in pages[2]
    assert "OP-W2-L1-K2 -> К2" in pages[2]
