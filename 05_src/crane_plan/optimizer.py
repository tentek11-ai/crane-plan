"""Детерминированный поиск до трёх вариантов установки одного/двух кранов."""

from __future__ import annotations

from itertools import combinations
from math import ceil

from .catalog import allowed_capacity_kg
from .geometry import candidate_grid, distance, distance_to_polygon, point_in_polygon
from .models import CraneConfiguration, Placement, Point, ProjectInput, ScenarioResult
from .normative import NormativeInputError, danger_zone_offset_from_outer_edge, required_hook_height


def _valid_base(point: Point, project: ProjectInput) -> bool:
    site = project.site
    if not point_in_polygon(point, site.boundary):
        return False
    if point_in_polygon(point, site.building):
        return False
    if any(point_in_polygon(point, zone) for zone in site.restricted_zones):
        return False
    d = distance_to_polygon(point, site.building)
    return site.min_crane_to_building_m <= d <= site.max_crane_to_building_m


def _coverage(point: Point, config: CraneConfiguration, project: ProjectInput) -> tuple[list[int], float, float, list[str]]:
    covered: list[int] = []
    max_radius = 0.0
    max_height = 0.0
    warnings: list[str] = []
    for index, wp in enumerate(project.work_points):
        radius = distance(point, wp.point)
        if radius > config.jib_length_m:
            continue
        point_hook_height = 0.0
        point_ok = True
        point_danger_warning = False
        for load in project.loads:
            hook_height = required_hook_height(wp.level_m, load.height_m, 1.5, True)
            if allowed_capacity_kg(config, radius) + 1e-6 < load.total_kg:
                point_ok = False
                break
            if hook_height > config.max_free_standing_hook_height_m:
                point_ok = False
                warnings.append(f"{wp.name}: для груза «{load.name}» требуется пристёжка или иная высотная конфигурация")
                break
            try:
                danger = danger_zone_offset_from_outer_edge(wp.level_m, load.largest_dimension_m)
            except NormativeInputError:
                point_ok = False
                break
            if distance_to_polygon(wp.point, project.site.boundary) < danger:
                if not project.protective_screen_possible:
                    point_ok = False
                    break
                point_danger_warning = True
            point_hook_height = max(point_hook_height, hook_height)
        if not point_ok:
            continue
        if point_danger_warning:
            warnings.append(f"{wp.name}: опасная зона выходит за площадку; требуется проект защитного ограждения")
        if point_hook_height > config.max_free_standing_hook_height_m:
            warnings.append(f"{wp.name}: требуется пристёжка или иная высотная конфигурация")
            continue
        covered.append(index)
        max_radius = max(max_radius, radius)
        max_height = max(max_height, point_hook_height)
    return covered, max_radius, max_height, warnings


def _sample_building_contour(polygon: list[Point], spacing_m: float = 5.0) -> list[Point]:
    """Разбить весь контур здания на контрольные точки с заданным шагом."""
    if len(polygon) < 2:
        return list(polygon)
    samples: list[Point] = []
    for start, end in zip(polygon, polygon[1:] + polygon[:1]):
        edge_length = distance(start, end)
        parts = max(1, ceil(edge_length / spacing_m))
        for index in range(parts):
            ratio = index / parts
            samples.append((start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio))
    return samples


def _contour_coverage(point: Point, config: CraneConfiguration, contour: list[Point]) -> set[int]:
    return {index for index, target in enumerate(contour) if distance(point, target) <= config.jib_length_m + 1e-6}


def _candidate_placements(project: ProjectInput, configs: list[CraneConfiguration], step_m: float) -> list[tuple[Placement, list[str], set[int]]]:
    result: list[tuple[Placement, list[str], set[int]]] = []
    contour = _sample_building_contour(project.site.building)
    for point in candidate_grid(project.site.boundary, step_m):
        if not _valid_base(point, project):
            continue
        for config in configs:
            covered, max_radius, max_height, warnings = _coverage(point, config, project)
            contour_covered = _contour_coverage(point, config, contour)
            if covered or contour_covered:
                if contour_covered:
                    max_radius = max(max_radius, max(distance(point, contour[index]) for index in contour_covered))
                result.append((Placement(config.id, config.model, point[0], point[1], covered, max_radius, max_height), warnings, contour_covered))
    return result


def _duration(project: ProjectInput, placements: list[Placement]) -> float:
    total_lifts = sum(load.lifts for load in project.loads)
    average_cycle_minutes = 12.0
    parallel = max(1, len(placements))
    hours = total_lifts * average_cycle_minutes / 60.0 / parallel
    return hours / (project.hours_per_day * project.utilization)


def diagnose_no_solution(project: ProjectInput, configs: list[CraneConfiguration], step_m: float = 2.0) -> list[str]:
    """Объяснить пользователю, почему поиск не дал допустимого размещения."""
    reasons: list[str] = []
    if not configs:
        return ["Локальный каталог кранов пуст: добавьте проверенные конфигурации и грузовые характеристики."]
    grid = list(candidate_grid(project.site.boundary, step_m))
    valid_bases = [point for point in grid if _valid_base(point, project)]
    if not valid_bases:
        return [
            "Внутри площадки не найдено ни одной допустимой точки установки крана.",
            f"Проверьте расстояние от здания ({project.site.min_crane_to_building_m:g}-{project.site.max_crane_to_building_m:g} м), границу площадки и запретные зоны.",
        ]
    max_jib = max(config.jib_length_m for config in configs)
    max_hook = max(config.max_free_standing_hook_height_m for config in configs)
    for point_index, wp in enumerate(project.work_points, 1):
        name = wp.name or f"Точка подачи груза {point_index}"
        min_radius = min(distance(base, wp.point) for base in valid_bases)
        if min_radius > max_jib:
            reasons.append(f"{name}: минимальный достижимый вылет {min_radius:.1f} м больше максимальной стрелы в каталоге {max_jib:.1f} м.")
            continue
        for load in project.loads:
            hook_height = required_hook_height(wp.level_m, load.height_m, 1.5, True)
            if hook_height > max_hook:
                reasons.append(f"{name}: для груза «{load.name}» нужна высота крюка {hook_height:.1f} м, а максимум свободностоящих конфигураций {max_hook:.1f} м. Нужна пристёжка или другая башенная конфигурация.")
                continue
            best_capacity = 0.0
            best_radius = None
            for base in valid_bases:
                radius = distance(base, wp.point)
                for config in configs:
                    if radius <= config.jib_length_m and hook_height <= config.max_free_standing_hook_height_m:
                        capacity = allowed_capacity_kg(config, radius)
                        if capacity > best_capacity:
                            best_capacity, best_radius = capacity, radius
            if best_capacity + 1e-6 < load.total_kg:
                radius_text = f" при вылете {best_radius:.1f} м" if best_radius is not None else ""
                reasons.append(f"{name}: груз «{load.name}» требует {load.total_kg:.0f} кг, доступно не более {best_capacity:.0f} кг{radius_text}. Уменьшите вылет, массу/оснастку или выберите более грузоподъёмную конфигурацию.")
            try:
                danger = danger_zone_offset_from_outer_edge(wp.level_m, load.largest_dimension_m)
                available = distance_to_polygon(wp.point, project.site.boundary)
                if available < danger and not project.protective_screen_possible:
                    reasons.append(f"{name}: для груза «{load.name}» опасная зона требует {danger:.1f} м до границы, доступно {available:.1f} м. Уточните границу либо подтвердите возможность защитного ограждения.")
            except NormativeInputError as exc:
                reasons.append(f"{name}: нельзя определить опасную зону для груза «{load.name}»: {exc}")
    if not reasons:
        reasons.append("Отдельные точки подачи достижимы, но одним или двумя кранами нельзя одновременно покрыть все точки подачи и весь контур здания при текущих границах, запретах и расстояниях установки.")
        reasons.append("Попробуйте расширить допустимую зону установки, скорректировать запретные зоны или добавить другую проверенную конфигурацию крана.")
    return list(dict.fromkeys(reasons))


def optimize(project: ProjectInput, configs: list[CraneConfiguration], max_variants: int = 3, step_m: float = 2.0) -> list[ScenarioResult]:
    if not project.work_points:
        return [ScenarioResult("BLOCKED", [], ["Не заданы точки подачи грузов на здание"], [])]
    candidates = _candidate_placements(project, configs, step_m)
    all_points = set(range(len(project.work_points)))
    contour = _sample_building_contour(project.site.building)
    all_contour = set(range(len(contour)))
    scenarios: list[ScenarioResult] = []

    for placement, warnings, contour_covered in candidates:
        if set(placement.assigned_work_points) == all_points and contour_covered == all_contour:
            scenarios.append(ScenarioResult("PASS_WITH_CONDITIONS" if warnings else "PASS", [placement], [], sorted(set(warnings)), _duration(project, [placement])))

    if len(scenarios) < max_variants or project.priority == "speed":
        best_candidates = sorted(candidates, key=lambda item: (-(len(item[0].assigned_work_points) + len(item[2])), item[0].crane_id))[:240]
        for (a, wa, ca), (b, wb, cb) in combinations(best_candidates, 2):
            if distance((a.x, a.y), (b.x, b.y)) < 5.0:
                continue
            if set(a.assigned_work_points) | set(b.assigned_work_points) != all_points:
                continue
            if ca | cb != all_contour:
                continue
            warnings = sorted(set(wa + wb + ["Совместная работа требует ППР, разных уровней стрел и системы ограничений"]))
            scenarios.append(ScenarioResult("PASS_WITH_CONDITIONS", [a, b], [], warnings, _duration(project, [a, b])))

    crane_penalty = 1000.0 if project.priority == "cost" else 20.0
    model_priority = {config.id: config.priority for config in configs}
    for scenario in scenarios:
        scenario.score = (len(scenario.placements) * crane_penalty + (scenario.calendar_days or 0)
                          + sum(p.max_radius_m for p in scenario.placements) / 100.0
                          + sum(model_priority[p.crane_id] for p in scenario.placements) / 100.0)
    scenarios.sort(key=lambda s: s.score if s.score is not None else float("inf"))

    unique: list[ScenarioResult] = []
    seen = set()
    for scenario in scenarios:
        key = tuple((p.crane_id, round(p.x, 1), round(p.y, 1)) for p in scenario.placements)
        if key not in seen:
            seen.add(key)
            unique.append(scenario)
        if len(unique) >= max_variants:
            break
    reserve = next((config for config in configs if config.model.startswith("130 EC-B 8")), None)
    if reserve:
        for scenario in unique:
            if len(scenario.placements) == 1 and scenario.placements[0].model == "130 EC-B 6":
                placement = scenario.placements[0]
                covered, _, _, _ = _coverage((placement.x, placement.y), reserve, project)
                contour_covered = _contour_coverage((placement.x, placement.y), reserve, contour)
                if set(covered) == all_points and contour_covered == all_contour:
                    scenario.warnings.append("130 EC-B 8 также подходит в этой позиции и может быть принят как резервная 8-тонная модель")
    if not unique:
        return [ScenarioResult("BLOCKED", [], diagnose_no_solution(project, configs, step_m), [])]
    return unique
