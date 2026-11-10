from __future__ import annotations

from dataclasses import replace

from pypdf import PdfReader

from crane_plan.calculation_models import RankedVariant, VariantMetrics
from crane_plan.engine.verification import VerificationCheck
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import (
    JointCranePlan,
    LiftRoute,
    Load,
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
        [WorkPoint(32.0, 12.0, 58.0, 0, "ТПГ-1")],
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
    route = _route(f"OP-W1-L1-K{slot}", x)
    accepted = 64.4 if slot == 1 else 69.4
    sections = 4 if slot == 1 else 5
    return Placement(
        f"LIEBHERR-130-ECB-6-{slot}", "Liebherr 130 EC-B 6", x, 12.0,
        [0], 50.0, 58.0 + 3.1 * (slot - 1), 50.0,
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
        routes.append(_route("OP-W1-L1-K2", placements[1].x))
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


def _text(path):
    reader = PdfReader(str(path))
    return reader, [page.extract_text() or "" for page in reader.pages]


def test_one_crane_report_has_exactly_plan_and_section_pages(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    output = generate_stage1_report(tmp_path / "one.pdf", _project(), _variant(two=False, time_limited=True), _protocol())
    reader, pages = _text(output)

    assert len(reader.pages) == 2
    assert "СТРОЙГЕНПЛАН" in pages[0]
    assert "ВЫСОТНАЯ ПРИВЯЗКА" in pages[1]
    assert "variant-one" in "\n".join(pages)
    assert "TIME_LIMITED" in "\n".join(pages)
    assert "CranePlan Stage 1" in "\n".join(pages)
    assert "LIEBHERR-130-ECB-6-1" in "\n".join(pages)


def test_plan_contains_routes_sozr_labels_and_matching_restriction_table(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    output = generate_stage1_report(tmp_path / "plan.pdf", _project(), _variant(two=False), _protocol())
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

    output = generate_stage1_report(tmp_path / "two.pdf", _project(), _variant(two=True), _protocol())
    reader, pages = _text(output)
    all_text = "\n".join(pages)

    assert len(reader.pages) == 3
    assert "К1" in pages[1] and "К2" in pages[1]
    assert "чистый зазор 1.0 м" in pages[1]
    assert "ГРАФИК СОВМЕСТНОЙ РАБОТЫ" in pages[2]
    assert "Высотное разделение" in pages[2]
    assert "Одновременное нахождение двух перемещаемых грузов" in all_text
    assert "Подтверждённые стадии" in pages[2]
    assert "ЭТАП 1" in pages[2] and "ЭТАП 4" in pages[2]


def test_report_rejects_unreleased_or_failed_variant_without_writing(tmp_path):
    from crane_plan.stage1_report import generate_stage1_report

    target = tmp_path / "blocked.pdf"
    variant = _variant(two=False)
    blocked = replace(variant, candidate=replace(variant.candidate, stage1_release_verified=False))

    try:
        generate_stage1_report(target, _project(), blocked, _protocol())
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
        generate_stage1_report(failed_target, _project(), _variant(two=False), failed_protocol)
    except ValueError as exc:
        assert "протокол" in str(exc).lower() or "провер" in str(exc).lower()
    else:
        raise AssertionError("failed verification protocol was rendered")
    assert not failed_target.exists()

    route_target = tmp_path / "missing-routes.pdf"
    variant = _variant(two=False)
    without_routes = replace(variant, candidate=replace(variant.candidate, routes=[]))
    try:
        generate_stage1_report(route_target, _project(), without_routes, _protocol())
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
    output = generate_stage1_report(tmp_path / "stages.pdf", _project(), variant, _protocol())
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
    output = generate_stage1_report(tmp_path / "digests.pdf", _project(), _variant(two=True), protocol)
    _, pages = _text(output)
    text = "\n".join(pages)

    assert "a" * 64 in text
    assert "b" * 64 in text
