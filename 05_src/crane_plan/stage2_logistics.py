"""Explicit, hash-bound confirmation of editable Stage 2 logistics."""

from __future__ import annotations

from .engine.protocol import sha256_hex
from .models import LogisticsZoneState, ProjectInput, ScenarioResult
from .pprk_models import Stage2LogisticsConfirmation
from .pprk_release_validation import stage2_logistics_issues


def stage2_routes_required(scenario: ScenarioResult) -> bool:
    """Whether the accepted scenario contains any Stage 2 route work."""
    return bool(scenario.operation_assignment_slots or scenario.routes)


def _zone_payload(project: ProjectInput) -> list[dict[str, object]]:
    return [
        {
            "id": zone.id,
            "kind": zone.kind.value,
            "polygon": [[float(x), float(y)] for x, y in zone.polygon],
            "assigned_crane_slots": sorted(zone.assigned_crane_slots),
            "state": zone.state.value,
            "warnings": sorted(zone.warnings),
        }
        for zone in sorted(project.site.logistics_zones, key=lambda item: item.id)
    ]


def _route_payload(scenario: ScenarioResult) -> dict[str, object]:
    routes = [
        {
            "operation_id": route.operation_id,
            "waypoints": [
                [point.x, point.y, point.hook_height_m, point.movement]
                for point in route.waypoints
            ],
            "transport_hook_height_m": route.transport_hook_height_m,
            "input_sha256": route.input_sha256,
        }
        for route in sorted(scenario.routes, key=lambda item: item.operation_id)
    ]
    assignments = sorted(
        (str(operation_id), int(slot))
        for operation_id, slot in scenario.operation_assignment_slots.items()
    )
    return {"assignments": assignments, "routes": routes}


def _identity(
    project: ProjectInput,
    scenario: ScenarioResult,
    *,
    variant_id: str,
    stage1_sha256: str,
) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    route_payload = _route_payload(scenario)
    operation_ids = tuple(operation_id for operation_id, _slot in route_payload["assignments"])
    crane_ids = tuple(str(placement.crane_id) for placement in scenario.placements)
    return (
        sha256_hex(_zone_payload(project)),
        sha256_hex(route_payload),
        crane_ids,
        operation_ids,
    )


def build_stage2_logistics_confirmation(
    project: ProjectInput,
    scenario: ScenarioResult,
    *,
    variant_id: str,
    stage1_sha256: str,
    confirmed_by: str,
    confirmed_at: str,
) -> Stage2LogisticsConfirmation:
    if not variant_id.strip() or not stage1_sha256.strip():
        raise ValueError("Сначала примите актуальный расчёт этапа 1")
    if not confirmed_by.strip() or not confirmed_at.strip():
        raise ValueError("Укажите пользователя и время подтверждения маршрутов")
    zones = tuple(project.site.logistics_zones)
    if not zones or any(
        zone.state is not LogisticsZoneState.VALID or zone.warnings
        for zone in zones
    ):
        raise ValueError("Подтвердите геометрию всех логистических зон")
    issues = stage2_logistics_issues(project, scenario)
    if issues:
        raise ValueError("\n".join(message for _code, _field, message in issues))

    assignments = scenario.operation_assignment_slots
    route_ids = {route.operation_id for route in scenario.routes}
    if not assignments:
        raise ValueError("В протоколе отсутствуют назначения операций кранам")
    missing_routes = sorted(set(assignments) - route_ids)
    if missing_routes:
        raise ValueError(
            "Не подтверждены маршруты операций: " + ", ".join(missing_routes)
        )
    if any(slot < 1 or slot > len(scenario.placements) for slot in assignments.values()):
        raise ValueError("Назначение операции ссылается на отсутствующий кран")

    zone_sha256, route_sha256, crane_ids, operation_ids = _identity(
        project, scenario, variant_id=variant_id, stage1_sha256=stage1_sha256,
    )
    return Stage2LogisticsConfirmation(
        variant_id,
        stage1_sha256,
        zone_sha256,
        crane_ids,
        operation_ids,
        route_sha256,
        confirmed_by.strip(),
        confirmed_at.strip(),
    )


def stage2_confirmation_state(
    project: ProjectInput,
    scenario: ScenarioResult,
    *,
    variant_id: str,
    stage1_sha256: str,
) -> str:
    confirmation = project.pprk_release.stage2_logistics_confirmation
    if confirmation is None:
        return "MISSING"
    zone_sha256, route_sha256, crane_ids, operation_ids = _identity(
        project, scenario, variant_id=variant_id, stage1_sha256=stage1_sha256,
    )
    current = (
        confirmation.stage1_variant_id == variant_id
        and confirmation.stage1_sha256 == stage1_sha256
        and confirmation.zone_geometry_sha256 == zone_sha256
        and confirmation.crane_ids == crane_ids
        and confirmation.operation_ids == operation_ids
        and confirmation.route_sha256 == route_sha256
    )
    return "CURRENT" if current else "STALE"
