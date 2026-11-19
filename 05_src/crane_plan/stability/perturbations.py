"""Pure adverse transformations used by stability analysis."""

from __future__ import annotations

from copy import deepcopy
from math import cos, hypot, isfinite, radians, sin

from ..geometry import EPS, offset_polygon, polygon_area, polygon_self_intersects
from ..models import Point, ProjectInput, ScenarioResult
from .domain import (
    GuaranteeLevel,
    PerturbedCase,
    StabilityParameter,
    StabilityTolerance,
)


_DIRECTIONS = tuple(range(0, 360, 45))


def _delta(value: float, unit: str, base: float, alpha: float) -> float:
    return base * value * alpha / 100.0 if unit.strip() == "%" else value * alpha


def _inset_polygon(polygon: list[Point], amount: float) -> list[Point]:
    """Parallel inward offset with conservative failure for ambiguous geometry."""
    if amount < 0 or len(polygon) < 3:
        raise ValueError("Недопустимый внутренний отступ")
    signed = sum(
        a[0] * b[1] - b[0] * a[1]
        for a, b in zip(polygon, polygon[1:] + polygon[:1])
    ) / 2.0
    direction = 1.0 if signed > 0 else -1.0
    result: list[Point] = []
    for index, current in enumerate(polygon):
        previous, following = polygon[index - 1], polygon[(index + 1) % len(polygon)]
        edge1 = (current[0] - previous[0], current[1] - previous[1])
        edge2 = (following[0] - current[0], following[1] - current[1])
        length1, length2 = hypot(*edge1), hypot(*edge2)
        if length1 <= EPS or length2 <= EPS:
            raise ValueError("Вырожденное ребро границы")
        outward1 = (direction * edge1[1] / length1, -direction * edge1[0] / length1)
        outward2 = (direction * edge2[1] / length2, -direction * edge2[0] / length2)
        bisector = (outward1[0] + outward2[0], outward1[1] + outward2[1])
        bisector_length = hypot(*bisector)
        if bisector_length <= EPS:
            result.append((
                current[0] - outward1[0] * amount,
                current[1] - outward1[1] * amount,
            ))
            continue
        unit = (bisector[0] / bisector_length, bisector[1] / bisector_length)
        denominator = unit[0] * outward1[0] + unit[1] * outward1[1]
        if denominator <= EPS:
            raise ValueError("Неоднозначное смещение границы")
        travel = amount / denominator
        result.append((current[0] - unit[0] * travel, current[1] - unit[1] * travel))
    if polygon_area(result) <= EPS or polygon_self_intersects(result):
        raise ValueError("Смещение создало недопустимый контур")
    return result


def _scale_point(point: Point, factor: float) -> Point:
    # World (0, 0) is the fixed origin selected during plan calibration.
    return point[0] * factor, point[1] * factor


def _scale_project(project: ProjectInput, factor: float) -> None:
    project.site.boundary = [_scale_point(point, factor) for point in project.site.boundary]
    project.site.building = [_scale_point(point, factor) for point in project.site.building]
    for zone in project.site.restricted_zones:
        zone.polygon = [_scale_point(point, factor) for point in zone.polygon]
    for work_point in project.work_points:
        work_point.x, work_point.y = _scale_point(work_point.point, factor)


def _scale_scenario(scenario: ScenarioResult, factor: float) -> None:
    for placement in scenario.placements:
        placement.x, placement.y = _scale_point((placement.x, placement.y), factor)
    if scenario.joint_plan is not None:
        scenario.joint_plan.axis_distance_m *= factor
        scenario.joint_plan.overlap_polygon = [
            _scale_point(point, factor) for point in scenario.joint_plan.overlap_polygon
        ]


def _case(project: ProjectInput, scenario: ScenarioResult, parameter: StabilityParameter,
          alpha: float, direction_id: str, guarantee: GuaranteeLevel,
          issue_code: str | None = None) -> PerturbedCase:
    if len(scenario.placements) == 2:
        guarantee = GuaranteeLevel.SCENARIO_EVALUATED
    return PerturbedCase(project, scenario, parameter, alpha, direction_id, guarantee, issue_code)


def _axis_cases(project: ProjectInput, scenario: ScenarioResult,
                tolerance: StabilityTolerance, alpha: float, *, pair: bool):
    cases = []
    distance = tolerance.value * alpha
    for angle in _DIRECTIONS:
        changed_project, changed_scenario = deepcopy(project), deepcopy(scenario)
        dx, dy = distance * cos(radians(angle)), distance * sin(radians(angle))
        placements = changed_scenario.placements[1:] if pair else changed_scenario.placements
        for placement in placements:
            placement.x += dx
            placement.y += dy
        prefix = "REL" if pair else "D"
        cases.append(_case(
            changed_project, changed_scenario, tolerance.parameter, alpha,
            f"{prefix}{angle:03d}", GuaranteeLevel.SCENARIO_EVALUATED,
        ))
    return cases


def build_perturbed_cases(
    project: ProjectInput,
    scenario: ScenarioResult,
    tolerances: tuple[StabilityTolerance, ...],
    alpha: float,
) -> tuple[PerturbedCase, ...]:
    """Build adverse deep-copy cases without modifying technical evidence."""
    alpha = float(alpha)
    if not isfinite(alpha) or alpha < 0:
        raise ValueError("Alpha должна быть конечной и неотрицательной")
    result: list[PerturbedCase] = []
    ordered = sorted(
        (item for item in tolerances if item.enabled),
        key=lambda item: list(StabilityParameter).index(item.parameter),
    )
    for tolerance in ordered:
        parameter = tolerance.parameter
        if parameter is StabilityParameter.AXIS_POSITION:
            result.extend(_axis_cases(project, scenario, tolerance, alpha, pair=False))
            continue
        if parameter is StabilityParameter.PAIR_RELATIVE_POSITION:
            if len(scenario.placements) != 2:
                result.append(_case(
                    deepcopy(project), deepcopy(scenario), parameter, alpha, "PAIR-NOT-AVAILABLE",
                    GuaranteeLevel.NOT_AVAILABLE, "PAIR_REQUIRES_TWO_CRANES",
                ))
            else:
                result.extend(_axis_cases(project, scenario, tolerance, alpha, pair=True))
            continue
        if parameter is StabilityParameter.PLAN_SCALE:
            for label, sign in (("SCALE-UP", 1.0), ("SCALE-DOWN", -1.0)):
                changed_project, changed_scenario = deepcopy(project), deepcopy(scenario)
                factor = 1.0 + sign * tolerance.value * alpha / 100.0
                issue = None
                if factor <= 0:
                    issue = "PERTURBATION_GEOMETRY_INVALID"
                else:
                    _scale_project(changed_project, factor)
                    _scale_scenario(changed_scenario, factor)
                result.append(_case(
                    changed_project, changed_scenario, parameter, alpha, label,
                    GuaranteeLevel.SCENARIO_EVALUATED if issue is None else GuaranteeLevel.NOT_AVAILABLE,
                    issue,
                ))
            continue
        changed_project, changed_scenario = deepcopy(project), deepcopy(scenario)
        issue = None
        direction_id = "MONOTONE"
        guarantee = GuaranteeLevel.CONSERVATIVE_INTERVAL
        try:
            if parameter is StabilityParameter.LOAD_MASS:
                for load in changed_project.loads:
                    load.load_kg += _delta(tolerance.value, tolerance.unit, load.load_kg, alpha)
                case = changed_project.standard_area_case
                case.load_kg += _delta(tolerance.value, tolerance.unit, case.load_kg, alpha)
            elif parameter is StabilityParameter.RIGGING_MASS:
                for load in changed_project.loads:
                    load.rigging_kg += _delta(tolerance.value, tolerance.unit, load.rigging_kg, alpha)
                case = changed_project.standard_area_case
                case.rigging_kg += _delta(tolerance.value, tolerance.unit, case.rigging_kg, alpha)
            elif parameter is StabilityParameter.VERTICAL_INPUTS:
                amount = tolerance.value * alpha
                changed_project.parapet_m += amount
                for point in changed_project.work_points:
                    point.level_m += amount
                for placement in changed_scenario.placements:
                    placement.required_hook_height_m += amount
            elif parameter is StabilityParameter.SITE_BOUNDARY:
                changed_project.site.boundary = _inset_polygon(
                    changed_project.site.boundary, tolerance.value * alpha,
                )
            elif parameter is StabilityParameter.BUILDING_CONTOUR:
                changed_project.site.building = offset_polygon(
                    changed_project.site.building, tolerance.value * alpha,
                )
            elif parameter is StabilityParameter.RESTRICTED_ZONES:
                for zone in changed_project.site.restricted_zones:
                    zone.polygon = offset_polygon(zone.polygon, tolerance.value * alpha)
            elif parameter is StabilityParameter.PAIR_VERTICAL_SEPARATION:
                if changed_scenario.joint_plan is None or len(changed_scenario.placements) != 2:
                    raise LookupError("PAIR_REQUIRES_TWO_CRANES")
                amount = tolerance.value * alpha
                changed_scenario.joint_plan.vertical_separation_m -= amount
                higher_slot = changed_scenario.joint_plan.higher_crane_index
                if not 1 <= higher_slot <= len(changed_scenario.placements):
                    raise LookupError("PAIR_HIGHER_CRANE_INVALID")
                higher = changed_scenario.placements[higher_slot - 1]
                if higher.jib_level_m is not None:
                    higher.jib_level_m -= amount
                if higher.accepted_crane_height_m:
                    higher.accepted_crane_height_m -= amount
                direction_id = "PAIR-VERTICAL"
                guarantee = GuaranteeLevel.SCENARIO_EVALUATED
            else:
                raise ValueError(f"Неподдерживаемый параметр {parameter.value}")
        except LookupError as exc:
            issue = str(exc)
            guarantee = GuaranteeLevel.NOT_AVAILABLE
        except (ValueError, ArithmeticError):
            issue = "PERTURBATION_GEOMETRY_INVALID"
            guarantee = GuaranteeLevel.NOT_AVAILABLE
        result.append(_case(
            changed_project, changed_scenario, parameter, alpha,
            direction_id, guarantee, issue,
        ))
    return tuple(result)

