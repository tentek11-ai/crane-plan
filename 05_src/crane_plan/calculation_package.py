"""Canonical, tamper-evident boundary between Stage 1 and Stage 2."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from dataclasses import asdict, is_dataclass, replace
from enum import Enum
from pathlib import Path
from pathlib import PurePosixPath
from typing import Iterable, Mapping
from uuid import uuid4

from .calculation_models import (
    CalculationPackage,
    CalculationSettings,
    RankedVariant,
    SheetArtifact,
)
from .models import ProjectInput, RestrictedZone


PACKAGE_SCHEMA_VERSION = 1


def _require_mapping(value, label: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    return value


def _require_sequence(value, label: str) -> list | tuple:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{label} must be an array")
    return value


def _require_fields(value: Mapping, fields: Iterable[str], label: str) -> None:
    missing = [field for field in fields if field not in value]
    if missing:
        raise ValueError(f"{label}: missing fields {', '.join(missing)}")


def _require_bool(value, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{label} must be a boolean")
    return value


def _require_int(value, label: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{label} must be at most {maximum}")
    return value


def _require_number(
    value,
    label: str,
    *,
    minimum: float | None = None,
    positive: bool = False,
) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    number = float(value)
    if positive and number <= 0:
        raise ValueError(f"{label} must be positive")
    if minimum is not None and number < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return number


def _require_point(value, label: str) -> None:
    point = _require_sequence(value, label)
    if len(point) != 2:
        raise ValueError(f"{label} must contain exactly two coordinates")
    _require_number(point[0], f"{label}[0]")
    _require_number(point[1], f"{label}[1]")


def _require_polygon(value, label: str, *, allow_empty: bool = False) -> None:
    polygon = _require_sequence(value, label)
    if not polygon and allow_empty:
        return
    if len(polygon) < 3:
        raise ValueError(f"{label} must contain at least three points")
    for index, point in enumerate(polygon):
        _require_point(point, f"{label}[{index}]")


def _validate_snapshot(snapshot) -> None:
    snapshot = _require_mapping(snapshot, "snapshot")
    schema = snapshot.get("snapshot_schema")
    _require_fields(
        snapshot,
        ("snapshot_schema", "catalog_digest", "settings", "vertical", "site", "loads",
         "work_points", "operation", "tie_inputs", "calibration"),
        "snapshot",
    )
    if schema not in (1, 2, 3) or not isinstance(snapshot["catalog_digest"], str) or not snapshot["catalog_digest"].strip():
        raise ValueError("snapshot schema/catalog_digest is invalid")
    if schema >= 2:
        _require_fields(
            snapshot,
            ("calculation_input_mode", "standard_area_case", "source_files"),
            "snapshot",
        )
        if snapshot["calculation_input_mode"] not in {"STANDARD_AREA", "EXPLICIT_OPERATIONS"}:
            raise ValueError("snapshot.calculation_input_mode is invalid")
        standard = _require_mapping(snapshot["standard_area_case"], "snapshot.standard_area_case")
        _require_fields(
            standard,
            ("enabled", "load_kg", "rigging_kg", "total_kg", "hook_allowance_m", "version"),
            "snapshot.standard_area_case",
        )
        _require_bool(standard["enabled"], "snapshot.standard_area_case.enabled")
        for key in ("load_kg", "rigging_kg", "total_kg", "hook_allowance_m"):
            _require_number(standard[key], f"snapshot.standard_area_case.{key}", minimum=0.0)
        if not isinstance(standard["version"], str) or not standard["version"].strip():
            raise ValueError("snapshot.standard_area_case.version is invalid")
        source_files = _require_mapping(snapshot["source_files"], "snapshot.source_files")
        _require_fields(source_files, ("plan_sha256", "section_sha256"), "snapshot.source_files")
        for key in ("plan_sha256", "section_sha256"):
            value = source_files[key]
            if not isinstance(value, str) or (value and not _valid_sha(value)):
                raise ValueError(f"snapshot.source_files.{key} is invalid")
    settings = _require_mapping(snapshot["settings"], "snapshot.settings")
    _require_fields(settings, ("grid_step_m", "local_step_m", "jib_step_m", "time_limit_s", "seed", "priority", "fixed_assignments"), "snapshot.settings")
    for key in ("grid_step_m", "local_step_m", "jib_step_m", "time_limit_s"):
        _require_number(settings[key], f"snapshot.settings.{key}", positive=True)
    _require_int(settings["seed"], "snapshot.settings.seed")
    if settings["priority"] not in {"balanced", "speed", "cost"}:
        raise ValueError("snapshot.settings.priority is invalid")
    if settings.get("catalog_mode", "commercial") not in {"commercial", "research"}:
        raise ValueError("snapshot.settings.catalog_mode is invalid")
    assignments = _require_sequence(settings["fixed_assignments"], "snapshot.settings.fixed_assignments")
    for index, assignment in enumerate(assignments):
        assignment = _require_sequence(assignment, f"snapshot.settings.fixed_assignments[{index}]")
        if len(assignment) != 3:
            raise ValueError(f"snapshot.settings.fixed_assignments[{index}] must contain three integers")
        _require_int(assignment[0], f"snapshot.settings.fixed_assignments[{index}][0]", minimum=0)
        _require_int(assignment[1], f"snapshot.settings.fixed_assignments[{index}][1]", minimum=0)
        _require_int(assignment[2], f"snapshot.settings.fixed_assignments[{index}][2]", minimum=1, maximum=2)
    vertical = _require_mapping(snapshot["vertical"], "snapshot.vertical")
    _require_fields(vertical, ("pit_bottom_m", "parapet_m", "floors", "section_building_contour"), "snapshot.vertical")
    _require_number(vertical["pit_bottom_m"], "snapshot.vertical.pit_bottom_m")
    _require_number(vertical["parapet_m"], "snapshot.vertical.parapet_m")
    _require_int(vertical["floors"], "snapshot.vertical.floors", minimum=1)
    _require_polygon(vertical["section_building_contour"], "snapshot.vertical.section_building_contour", allow_empty=True)
    site = _require_mapping(snapshot["site"], "snapshot.site")
    _require_fields(
        site,
        ("boundary", "building", "restricted_zones",
         "min_crane_to_building_m", "max_crane_to_building_m"),
        "snapshot.site",
    )
    if schema <= 2:
        _require_fields(site, ("unloading_zone", "storage_zones"), "snapshot.site")
    if schema == 2:
        _require_fields(
            site,
            ("unloading_mode", "entrances", "selected_unloading_proposals"),
            "snapshot.site",
        )
        if site["unloading_mode"] not in {"MANUAL", "AUTOMATIC"}:
            raise ValueError("snapshot.site.unloading_mode is invalid")
        _require_sequence(site["entrances"], "snapshot.site.entrances")
        _require_sequence(site["selected_unloading_proposals"], "snapshot.site.selected_unloading_proposals")
    for key in ("boundary", "building", "restricted_zones"):
        _require_sequence(site[key], f"snapshot.site.{key}")
    _require_polygon(site["boundary"], "snapshot.site.boundary")
    _require_polygon(site["building"], "snapshot.site.building")
    if schema <= 2:
        _require_polygon(site["unloading_zone"], "snapshot.site.unloading_zone", allow_empty=True)
        for index, storage in enumerate(site["storage_zones"]):
            _require_polygon(storage, f"snapshot.site.storage_zones[{index}]")
    minimum_distance = _require_number(site["min_crane_to_building_m"], "snapshot.site.min_crane_to_building_m", minimum=0.0)
    maximum_distance = _require_number(site["max_crane_to_building_m"], "snapshot.site.max_crane_to_building_m", positive=True)
    if maximum_distance < minimum_distance:
        raise ValueError("snapshot.site maximum crane distance is below minimum")
    for index, zone in enumerate(site["restricted_zones"]):
        zone = _require_mapping(zone, f"snapshot.site.restricted_zones[{index}]")
        _require_fields(zone, ("id", "kind", "polygon", "height_m", "horizontal_clearance_m", "verified", "source_refs"), f"snapshot.site.restricted_zones[{index}]")
        if not isinstance(zone["id"], str) or not zone["id"].strip():
            raise ValueError(f"snapshot.site.restricted_zones[{index}].id is invalid")
        if zone["kind"] not in {"FULL_EXCLUSION", "LOAD_PROHIBITED", "HEIGHT_OBSTACLE"}:
            raise ValueError(f"snapshot.site.restricted_zones[{index}].kind is invalid")
        _require_polygon(zone["polygon"], f"snapshot.site.restricted_zones[{index}].polygon")
        _require_number(zone["height_m"], f"snapshot.site.restricted_zones[{index}].height_m", minimum=0.0)
        _require_number(zone["horizontal_clearance_m"], f"snapshot.site.restricted_zones[{index}].horizontal_clearance_m", minimum=0.0)
        _require_bool(zone["verified"], f"snapshot.site.restricted_zones[{index}].verified")
        _require_sequence(zone["source_refs"], f"snapshot.site.restricted_zones[{index}].source_refs")
        if any(not isinstance(source, str) for source in zone["source_refs"]):
            raise ValueError(f"snapshot.site.restricted_zones[{index}].source_refs must contain strings")
    loads = _require_sequence(snapshot["loads"], "snapshot.loads")
    work_points = _require_sequence(snapshot["work_points"], "snapshot.work_points")
    for index, load in enumerate(loads):
        load = _require_mapping(load, f"snapshot.loads[{index}]")
        _require_fields(load, ("name", "load_kg", "rigging_kg", "length_m", "width_m", "height_m", "lifts", "active"), f"snapshot.loads[{index}]")
        if not isinstance(load["name"], str):
            raise ValueError(f"snapshot.loads[{index}].name must be a string")
        _require_number(load["load_kg"], f"snapshot.loads[{index}].load_kg", minimum=0.0)
        _require_number(load["rigging_kg"], f"snapshot.loads[{index}].rigging_kg", minimum=0.0)
        for key in ("length_m", "width_m", "height_m"):
            _require_number(load[key], f"snapshot.loads[{index}].{key}", positive=True)
        _require_int(load["lifts"], f"snapshot.loads[{index}].lifts", minimum=0)
        _require_bool(load["active"], f"snapshot.loads[{index}].active")
        if load["active"] and (load["load_kg"] <= 0 or load["lifts"] <= 0):
            raise ValueError(f"snapshot.loads[{index}] active load requires positive mass and lifts")
        if "rigging_verified" in load:
            _require_bool(load["rigging_verified"], f"snapshot.loads[{index}].rigging_verified")
    for index, point in enumerate(work_points):
        point = _require_mapping(point, f"snapshot.work_points[{index}]")
        _require_fields(point, ("x", "y", "level_m", "load_index", "critical_load_indices"), f"snapshot.work_points[{index}]")
        for key in ("x", "y", "level_m"):
            _require_number(point[key], f"snapshot.work_points[{index}].{key}")
        load_index = _require_int(point["load_index"], f"snapshot.work_points[{index}].load_index", minimum=0)
        critical = _require_sequence(point["critical_load_indices"], f"snapshot.work_points[{index}].critical_load_indices")
        assigned = critical or [load_index]
        for load_position in assigned:
            _require_int(load_position, f"snapshot.work_points[{index}].critical_load_indices", minimum=0)
            if load_position >= len(loads):
                raise ValueError(f"snapshot.work_points[{index}] references an unknown load")
    operation = _require_mapping(snapshot["operation"], "snapshot.operation")
    _require_fields(operation, ("hours_per_day", "utilization", "vertical_clearance_m"), "snapshot.operation")
    _require_number(operation["hours_per_day"], "snapshot.operation.hours_per_day", positive=True)
    utilization = _require_number(operation["utilization"], "snapshot.operation.utilization", positive=True)
    if utilization > 1.0:
        raise ValueError("snapshot.operation.utilization must not exceed 1")
    if schema <= 2:
        _require_fields(operation, ("route_angle_step_deg", "route_radius_step_m"), "snapshot.operation")
    for key in (("route_angle_step_deg", "route_radius_step_m", "vertical_clearance_m") if schema <= 2 else ("vertical_clearance_m",)):
        _require_number(operation[key], f"snapshot.operation.{key}", positive=True)
    for key in ("protective_screen_possible", "commercial_offer_present", "restricted_zones_confirmed", "loads_verified"):
        if key in operation:
            _require_bool(operation[key], f"snapshot.operation.{key}")
    if "commercial_offer_daily_cost" in operation:
        _require_number(operation["commercial_offer_daily_cost"], "snapshot.operation.commercial_offer_daily_cost", minimum=0.0)
    ties = _require_mapping(snapshot["tie_inputs"], "snapshot.tie_inputs")
    _require_fields(ties, ("tie_ins_possible", "tie_length_m", "tie_angle_deg", "floors", "section_building_contour"), "snapshot.tie_inputs")
    _require_bool(ties["tie_ins_possible"], "snapshot.tie_inputs.tie_ins_possible")
    _require_number(ties["tie_length_m"], "snapshot.tie_inputs.tie_length_m", positive=True)
    tie_angle = _require_number(ties["tie_angle_deg"], "snapshot.tie_inputs.tie_angle_deg", positive=True)
    if tie_angle > 180.0:
        raise ValueError("snapshot.tie_inputs.tie_angle_deg must not exceed 180")
    _require_int(ties["floors"], "snapshot.tie_inputs.floors", minimum=1)
    _require_polygon(ties["section_building_contour"], "snapshot.tie_inputs.section_building_contour", allow_empty=True)
    calibration = _require_mapping(snapshot["calibration"], "snapshot.calibration")
    _require_fields(calibration, ("plan_m_per_pixel", "plan_crop_box", "section_m_per_pixel", "section_crop_box"), "snapshot.calibration")
    _require_sequence(calibration["plan_crop_box"], "snapshot.calibration.plan_crop_box")
    _require_sequence(calibration["section_crop_box"], "snapshot.calibration.section_crop_box")
    for key, value in calibration.items():
        if key.endswith("crop_box"):
            box = _require_sequence(value, f"snapshot.calibration.{key}")
            if len(box) != 4:
                raise ValueError(f"snapshot.calibration.{key} must contain four values")
            for index, coordinate in enumerate(box):
                _require_number(coordinate, f"snapshot.calibration.{key}[{index}]")
        else:
            _require_number(value, f"snapshot.calibration.{key}", minimum=0.0 if key.endswith("m_per_pixel") else None)
    _canonical_bytes(snapshot)


def _require_optional_number(value, label: str, *, minimum: float | None = None) -> None:
    if value is not None:
        _require_number(value, label, minimum=minimum)


def _validate_route_failure(failure, label: str) -> None:
    failure = _require_mapping(failure, label)
    _require_fields(failure, ("code", "message", "zone_id", "required_m", "actual_m"), label)
    if failure["code"] not in {
        "SOURCE_BLOCKED", "DESTINATION_BLOCKED", "HEIGHT_EXCEEDED", "CAPACITY_EXCEEDED",
        "INNER_BYPASS_BLOCKED", "OUTER_BYPASS_BLOCKED", "SITE_BOUNDARY",
        "SECOND_CRANE_CONFLICT", "NO_PATH", "EXACT_RECHECK_FAILED",
    }:
        raise ValueError(f"{label}.code is invalid")
    for key in ("message", "zone_id"):
        if not isinstance(failure[key], str):
            raise ValueError(f"{label}.{key} must be a string")
    _require_optional_number(failure["required_m"], f"{label}.required_m")
    _require_optional_number(failure["actual_m"], f"{label}.actual_m")


def _validate_route(route, label: str) -> None:
    route = _require_mapping(route, label)
    _require_fields(route, ("operation_id", "waypoints", "transport_hook_height_m", "alternatives", "input_sha256"), label)
    if not isinstance(route["operation_id"], str) or not route["operation_id"].strip() or not _valid_sha(route["input_sha256"]):
        raise ValueError(f"{label} identity is invalid")
    _require_number(route["transport_hook_height_m"], f"{label}.transport_hook_height_m", minimum=0.0)
    waypoints = _require_sequence(route["waypoints"], f"{label}.waypoints")
    if len(waypoints) < 2:
        raise ValueError(f"{label}.waypoints requires at least two points")
    for index, waypoint in enumerate(waypoints):
        waypoint = _require_mapping(waypoint, f"{label}.waypoints[{index}]")
        _require_fields(waypoint, ("x", "y", "hook_height_m", "movement"), f"{label}.waypoints[{index}]")
        for key in ("x", "y"):
            _require_number(waypoint[key], f"{label}.waypoints[{index}].{key}")
        _require_number(waypoint["hook_height_m"], f"{label}.waypoints[{index}].hook_height_m", minimum=0.0)
        if not isinstance(waypoint["movement"], str) or not waypoint["movement"].strip():
            raise ValueError(f"{label}.waypoints[{index}].movement is invalid")
    alternatives = _require_sequence(route["alternatives"], f"{label}.alternatives")
    for index, alternative in enumerate(alternatives):
        alternative = _require_mapping(alternative, f"{label}.alternatives[{index}]")
        _require_fields(alternative, ("kind", "accepted", "min_clearance_m", "path_length_m", "failures"), f"{label}.alternatives[{index}]")
        if not isinstance(alternative["kind"], str) or not alternative["kind"].strip():
            raise ValueError(f"{label}.alternatives[{index}].kind is invalid")
        _require_bool(alternative["accepted"], f"{label}.alternatives[{index}].accepted")
        _require_number(alternative["min_clearance_m"], f"{label}.alternatives[{index}].min_clearance_m")
        _require_number(alternative["path_length_m"], f"{label}.alternatives[{index}].path_length_m", minimum=0.0)
        failures = _require_sequence(alternative["failures"], f"{label}.alternatives[{index}].failures")
        for failure_index, failure in enumerate(failures):
            _validate_route_failure(failure, f"{label}.alternatives[{index}].failures[{failure_index}]")


def _validate_sozr_plan(plan, label: str) -> None:
    plan = _require_mapping(plan, label)
    _require_fields(plan, ("crane_id", "technical_radius_m", "permanent_contours", "conditional_contours", "points", "critical_routes", "algorithm_version", "crane_x", "crane_y", "admissible_contours"), label)
    if not isinstance(plan["crane_id"], str) or not plan["crane_id"].strip() or not isinstance(plan["algorithm_version"], str) or not plan["algorithm_version"].strip():
        raise ValueError(f"{label} identity is invalid")
    _require_number(plan["technical_radius_m"], f"{label}.technical_radius_m", positive=True)
    _require_number(plan["crane_x"], f"{label}.crane_x")
    _require_number(plan["crane_y"], f"{label}.crane_y")
    for group_name in ("permanent_contours", "conditional_contours"):
        contours = _require_sequence(plan[group_name], f"{label}.{group_name}")
        for index, contour in enumerate(contours):
            contour = _require_mapping(contour, f"{label}.{group_name}[{index}]")
            _require_fields(contour, ("zone_id", "points", "restriction_class", "zone_height_m", "condition"), f"{label}.{group_name}[{index}]")
            if not isinstance(contour["zone_id"], str) or contour["restriction_class"] not in {"PERMANENT", "CONDITIONAL"} or not isinstance(contour["condition"], str):
                raise ValueError(f"{label}.{group_name}[{index}] values are invalid")
            _require_polygon(contour["points"], f"{label}.{group_name}[{index}].points")
            _require_number(contour["zone_height_m"], f"{label}.{group_name}[{index}].zone_height_m", minimum=0.0)
    points = _require_sequence(plan["points"], f"{label}.points")
    for index, point in enumerate(points):
        point = _require_mapping(point, f"{label}.points[{index}]")
        _require_fields(point, ("label", "x", "y", "bearing_deg", "radius_m", "restriction_class", "zone_id", "zone_height_m", "condition"), f"{label}.points[{index}]")
        if not isinstance(point["label"], str) or not isinstance(point["zone_id"], str) or not isinstance(point["condition"], str) or point["restriction_class"] not in {"PERMANENT", "CONDITIONAL"}:
            raise ValueError(f"{label}.points[{index}] values are invalid")
        for key in ("x", "y"):
            _require_number(point[key], f"{label}.points[{index}].{key}")
        bearing = _require_number(point["bearing_deg"], f"{label}.points[{index}].bearing_deg", minimum=0.0)
        if bearing > 360.0:
            raise ValueError(f"{label}.points[{index}].bearing_deg exceeds 360")
        _require_number(point["radius_m"], f"{label}.points[{index}].radius_m", minimum=0.0)
        _require_number(point["zone_height_m"], f"{label}.points[{index}].zone_height_m", minimum=0.0)
    routes = _require_sequence(plan["critical_routes"], f"{label}.critical_routes")
    for index, route in enumerate(routes):
        _validate_route(route, f"{label}.critical_routes[{index}]")
    contours = _require_sequence(plan["admissible_contours"], f"{label}.admissible_contours")
    for index, contour in enumerate(contours):
        _require_polygon(contour, f"{label}.admissible_contours[{index}]")


def _validate_joint_plan(plan, label: str, crane_count: int) -> None:
    plan = _require_mapping(plan, label)
    _require_fields(plan, ("axis_distance_m", "working_horizontal_clearance_m", "parking_horizontal_clearance_m", "vertical_separation_m", "higher_crane_index", "priority_crane_index", "overlap_exists", "overlap_area_m2", "overlap_polygon", "rules", "jib_structural_height_m", "tower_protection_radius_m", "combined_tower_envelope_m", "schedule_stages", "minimum_vertical_clearance_m"), label)
    for key in ("axis_distance_m", "working_horizontal_clearance_m", "parking_horizontal_clearance_m", "vertical_separation_m", "overlap_area_m2", "jib_structural_height_m", "tower_protection_radius_m", "combined_tower_envelope_m", "minimum_vertical_clearance_m"):
        _require_number(plan[key], f"{label}.{key}", minimum=0.0)
    # JointCranePlan uses the user-facing one-based crane numbers throughout
    # the optimizer and report renderer (K1/K2), so the persisted contract must
    # validate the same domain rather than silently treating them as indexes.
    _require_int(plan["higher_crane_index"], f"{label}.higher_crane_index", minimum=1, maximum=crane_count)
    _require_int(plan["priority_crane_index"], f"{label}.priority_crane_index", minimum=1, maximum=crane_count)
    _require_bool(plan["overlap_exists"], f"{label}.overlap_exists")
    _require_polygon(plan["overlap_polygon"], f"{label}.overlap_polygon", allow_empty=True)
    for key in ("rules", "schedule_stages"):
        values = _require_sequence(plan[key], f"{label}.{key}")
        if any(not isinstance(value, str) for value in values):
            raise ValueError(f"{label}.{key} must contain strings")


def _validate_ranked_variants(ranked_variants) -> None:
    ranked_variants = _require_sequence(ranked_variants, "ranked_variants")
    if not ranked_variants:
        raise ValueError("ranked_variants must not be empty")
    for index, item in enumerate(ranked_variants):
        item = _require_mapping(item, f"ranked_variants[{index}]")
        _require_fields(item, ("candidate_id", "candidate", "metrics", "rank", "selection_explanation"), f"ranked_variants[{index}]")
        if not isinstance(item["candidate_id"], str) or not item["candidate_id"].strip():
            raise ValueError(f"ranked_variants[{index}].candidate_id is invalid")
        candidate = _require_mapping(item["candidate"], f"ranked_variants[{index}].candidate")
        _require_fields(candidate, (
            "status", "placements", "reasons", "warnings", "calendar_days", "score", "joint_plan",
            "estimated_cost", "total_active_lifts", "accounted_lifts", "crane_work_hours",
            "selection_audit", "routes", "route_failures", "operation_assignment_slots",
            "capacity_reserve_ratio", "stage1_release_verified",
        ), f"ranked_variants[{index}].candidate")
        _require_sequence(candidate["placements"], f"ranked_variants[{index}].candidate.placements")
        _require_sequence(candidate["reasons"], f"ranked_variants[{index}].candidate.reasons")
        _require_sequence(candidate["warnings"], f"ranked_variants[{index}].candidate.warnings")
        _require_mapping(candidate["operation_assignment_slots"], f"ranked_variants[{index}].candidate.operation_assignment_slots")
        if not candidate["placements"]:
            raise ValueError(f"ranked_variants[{index}].candidate.placements must not be empty")
        if candidate["status"] not in {"PASS", "PASS_WITH_CONDITIONS"}:
            raise ValueError(f"ranked_variants[{index}].candidate.status is invalid")
        _require_bool(candidate["stage1_release_verified"], f"ranked_variants[{index}].candidate.stage1_release_verified")
        if not candidate["stage1_release_verified"]:
            raise ValueError(f"ranked_variants[{index}].candidate is not independently released")
        if any(not isinstance(reason, str) for reason in candidate["reasons"]):
            raise ValueError(f"ranked_variants[{index}].candidate.reasons must contain strings")
        if any(not isinstance(warning, str) for warning in candidate["warnings"]):
            raise ValueError(f"ranked_variants[{index}].candidate.warnings must contain strings")
        _require_optional_number(candidate["calendar_days"], f"ranked_variants[{index}].candidate.calendar_days", minimum=0.0)
        _require_optional_number(candidate["score"], f"ranked_variants[{index}].candidate.score")
        _require_optional_number(candidate["estimated_cost"], f"ranked_variants[{index}].candidate.estimated_cost", minimum=0.0)
        total_lifts = _require_int(candidate["total_active_lifts"], f"ranked_variants[{index}].candidate.total_active_lifts", minimum=0)
        accounted_lifts = _require_int(candidate["accounted_lifts"], f"ranked_variants[{index}].candidate.accounted_lifts", minimum=0)
        if accounted_lifts != total_lifts:
            raise ValueError(f"ranked_variants[{index}].candidate lift counters are incomplete")
        work_hours = _require_sequence(candidate["crane_work_hours"], f"ranked_variants[{index}].candidate.crane_work_hours")
        if len(work_hours) != len(candidate["placements"]):
            raise ValueError(f"ranked_variants[{index}].candidate.crane_work_hours count is inconsistent")
        for crane_index, hours in enumerate(work_hours):
            _require_number(hours, f"ranked_variants[{index}].candidate.crane_work_hours[{crane_index}]", minimum=0.0)
        audit = _require_sequence(candidate["selection_audit"], f"ranked_variants[{index}].candidate.selection_audit")
        if any(not isinstance(entry, str) for entry in audit):
            raise ValueError(f"ranked_variants[{index}].candidate.selection_audit must contain strings")
        routes = _require_sequence(candidate["routes"], f"ranked_variants[{index}].candidate.routes")
        for route_index, route in enumerate(routes):
            _validate_route(route, f"ranked_variants[{index}].candidate.routes[{route_index}]")
        route_failures = _require_sequence(candidate["route_failures"], f"ranked_variants[{index}].candidate.route_failures")
        if route_failures:
            raise ValueError(f"ranked_variants[{index}].candidate cannot contain route failures")
        _require_optional_number(candidate["capacity_reserve_ratio"], f"ranked_variants[{index}].candidate.capacity_reserve_ratio", minimum=0.0)
        if candidate["joint_plan"] is not None:
            _validate_joint_plan(candidate["joint_plan"], f"ranked_variants[{index}].candidate.joint_plan", len(candidate["placements"]))
        assignment_slots = candidate["operation_assignment_slots"]
        for operation_id, slot in assignment_slots.items():
            if not isinstance(operation_id, str) or not operation_id.strip():
                raise ValueError(f"ranked_variants[{index}].candidate operation ID is invalid")
            _require_int(slot, f"ranked_variants[{index}].candidate.operation_assignment_slots[{operation_id}]", minimum=1, maximum=len(candidate["placements"]))
        for placement_index, placement in enumerate(candidate["placements"]):
            placement = _require_mapping(placement, f"ranked_variants[{index}].candidate.placements[{placement_index}]")
            _require_fields(placement, ("crane_id", "model", "x", "y", "jib_length_m", "accepted_crane_height_m", "tie_in_levels_m", "tie_in_stage_sections"), f"ranked_variants[{index}].candidate.placements[{placement_index}]")
            _require_sequence(placement["tie_in_levels_m"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_levels_m")
            _require_sequence(placement["tie_in_stage_sections"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_stage_sections")
            if not isinstance(placement["crane_id"], str) or not placement["crane_id"].strip() or not isinstance(placement["model"], str) or not placement["model"].strip():
                raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] crane identity is invalid")
            for key in ("x", "y"):
                _require_number(placement[key], f"ranked_variants[{index}].candidate.placements[{placement_index}].{key}")
            _require_number(placement["jib_length_m"], f"ranked_variants[{index}].candidate.placements[{placement_index}].jib_length_m", positive=True)
            accepted_height = _require_number(placement["accepted_crane_height_m"], f"ranked_variants[{index}].candidate.placements[{placement_index}].accepted_crane_height_m", positive=True)
            free_height = _require_number(placement.get("max_free_standing_height_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].max_free_standing_height_m", positive=True)
            _require_number(placement.get("max_radius_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].max_radius_m", positive=True)
            _require_number(placement.get("required_hook_height_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].required_hook_height_m", positive=True)
            for field_name in ("assigned_work_points", "assigned_contour_points", "assigned_logistics_zones"):
                values = _require_sequence(placement.get(field_name), f"ranked_variants[{index}].candidate.placements[{placement_index}].{field_name}")
                for value_index, value in enumerate(values):
                    _require_int(value, f"ranked_variants[{index}].candidate.placements[{placement_index}].{field_name}[{value_index}]", minimum=0)
            _require_optional_number(placement.get("jib_level_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].jib_level_m", minimum=0.0)
            for field_name in ("allowed_sector_start_deg", "allowed_sector_end_deg", "tower_exclusion_start_deg", "tower_exclusion_end_deg"):
                value = placement.get(field_name)
                _require_optional_number(value, f"ranked_variants[{index}].candidate.placements[{placement_index}].{field_name}", minimum=0.0)
                maximum = 720.0 if field_name.endswith("end_deg") else 360.0
                if value is not None and value > maximum:
                    raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}].{field_name} exceeds {maximum:g}")
            for prefix in ("allowed_sector", "tower_exclusion"):
                start = placement.get(f"{prefix}_start_deg")
                end = placement.get(f"{prefix}_end_deg")
                if end is not None and end > 360.0 and start is None:
                    raise ValueError(
                        f"ranked_variants[{index}].candidate.placements[{placement_index}].{prefix} end above 360 requires a start"
                    )
                if start is not None and end is not None and end >= start and end - start > 360.0:
                    raise ValueError(
                        f"ranked_variants[{index}].candidate.placements[{placement_index}].{prefix} exceeds one full turn"
                    )
            levels = placement["tie_in_levels_m"]
            sections = placement["tie_in_stage_sections"]
            if len(levels) != len(sections):
                raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] tie stage lengths differ")
            previous_level = -math.inf
            for tie_index, level in enumerate(levels):
                numeric_level = _require_number(level, f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_levels_m[{tie_index}]", minimum=0.0)
                if numeric_level <= previous_level:
                    raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] tie levels must increase")
                previous_level = numeric_level
            for tie_index, section_count in enumerate(sections):
                _require_int(section_count, f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_in_stage_sections[{tie_index}]", minimum=1, maximum=5)
            total_sections = placement.get("total_additional_sections", 0)
            _require_int(total_sections, f"ranked_variants[{index}].candidate.placements[{placement_index}].total_additional_sections", minimum=0)
            if total_sections != sum(sections):
                raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] tie section total is inconsistent")
            expected_height = free_height + 5.0 * total_sections
            height_consistent = (
                0.0 < accepted_height <= free_height + 1e-6
                if not levels and not sections
                else abs(accepted_height - expected_height) <= 1e-6
            )
            if not height_consistent:
                raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}].accepted_crane_height_m is inconsistent with tie sections")
            if levels:
                if not (0.0 < levels[0] <= free_height - 6.0 + 1e-6):
                    raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] first tie level is invalid")
                for tie_index in range(1, len(levels)):
                    expected_level = levels[tie_index - 1] + 25.0
                    if abs(levels[tie_index] - expected_level) > 1e-6:
                        raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] subsequent tie level is invalid")
                    reached_limit = free_height + 5.0 * sum(sections[:tie_index]) - 6.0
                    if levels[tie_index] > reached_limit + 1e-6:
                        raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] tie stage is unreachable")
            elif total_sections:
                raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] sections require tie levels")
            _require_number(placement.get("required_tie_length_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].required_tie_length_m", minimum=0.0)
            if "tie_geometry_ok" in placement:
                _require_bool(placement["tie_geometry_ok"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_geometry_ok")
            if "tie_nearest_floors" in placement:
                nearest_floors = _require_sequence(placement["tie_nearest_floors"], f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_nearest_floors")
                if nearest_floors and len(nearest_floors) != len(levels):
                    raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}] tie floor count is inconsistent")
                for floor_index, floor in enumerate(nearest_floors):
                    _require_int(floor, f"ranked_variants[{index}].candidate.placements[{placement_index}].tie_nearest_floors[{floor_index}]", minimum=1)
            radial_limits = _require_sequence(placement.get("radial_limits_m"), f"ranked_variants[{index}].candidate.placements[{placement_index}].radial_limits_m")
            for limit_index, limit in enumerate(radial_limits):
                limit = _require_sequence(limit, f"ranked_variants[{index}].candidate.placements[{placement_index}].radial_limits_m[{limit_index}]")
                if len(limit) != 2:
                    raise ValueError(f"ranked_variants[{index}].candidate.placements[{placement_index}].radial_limits_m[{limit_index}] requires two values")
                _require_number(limit[0], f"ranked_variants[{index}].candidate.placements[{placement_index}].radial_limits_m[{limit_index}][0]", minimum=0.0)
                _require_number(limit[1], f"ranked_variants[{index}].candidate.placements[{placement_index}].radial_limits_m[{limit_index}][1]", minimum=0.0)
            if placement.get("sozr_plan") is not None:
                _validate_sozr_plan(placement["sozr_plan"], f"ranked_variants[{index}].candidate.placements[{placement_index}].sozr_plan")
        metrics = _require_mapping(item["metrics"], f"ranked_variants[{index}].metrics")
        _require_fields(metrics, ("priority", "weights", "raw", "normalized", "weighted", "total_score", "commercial_cost_available", "cost_basis", "cost_note"), f"ranked_variants[{index}].metrics")
        _require_sequence(metrics["weights"], f"ranked_variants[{index}].metrics.weights")
        weights = metrics["weights"]
        if len(weights) != 3:
            raise ValueError(f"ranked_variants[{index}].metrics.weights must contain three values")
        for weight_index, weight in enumerate(weights):
            _require_number(weight, f"ranked_variants[{index}].metrics.weights[{weight_index}]", minimum=0.0)
        if abs(sum(weights) - 1.0) > 1e-9:
            raise ValueError(f"ranked_variants[{index}].metrics.weights must sum to one")
        for key in ("raw", "normalized", "weighted"):
            metric_values = _require_mapping(metrics[key], f"ranked_variants[{index}].metrics.{key}")
            for metric_name, metric_value in metric_values.items():
                if not isinstance(metric_name, str):
                    raise ValueError(f"ranked_variants[{index}].metrics.{key} keys must be strings")
                _require_number(metric_value, f"ranked_variants[{index}].metrics.{key}.{metric_name}")
        total_score = _require_number(metrics["total_score"], f"ranked_variants[{index}].metrics.total_score")
        if abs(total_score - sum(metrics["weighted"].values())) > 1e-9:
            raise ValueError(f"ranked_variants[{index}].metrics.total_score is inconsistent")
        _require_bool(metrics["commercial_cost_available"], f"ranked_variants[{index}].metrics.commercial_cost_available")
        if metrics["priority"] not in {"balanced", "speed", "cost"} or metrics["cost_basis"] not in {"commercial_cost", "organizational_complexity"} or not isinstance(metrics["cost_note"], str):
            raise ValueError(f"ranked_variants[{index}].metrics enum/status values are invalid")
        _require_int(item["rank"], f"ranked_variants[{index}].rank", minimum=1)
        if not isinstance(item["selection_explanation"], str):
            raise ValueError(f"ranked_variants[{index}].selection_explanation must be a string")
    _canonical_bytes(ranked_variants)


def _validate_checks(checks) -> None:
    text_value_codes = {
        "CONFIGURATION_SUPPORTED", "TIE_PLAN_VERIFIED", "TIE_SCHEDULE_COMPLETE", "TIE_STAGE_SECTIONS",
        "BASE_INSIDE_SITE", "BASE_OUTSIDE_BUILDING", "RESTRICTED_ZONE_CLEAR",
        "BASE_CLEARANCE", "PROTECTIVE_MEASURE_UNSUPPORTED", "NORMATIVE_INPUT_ERROR",
        "ROUTE_EXACT_CLEAR", "ROUTE_CLEAR", "DANGER_ZONE_INSIDE_SITE", "DANGER_ZONE_PROTECTED",
        "DANGER_ZONE_CONFLICT", "DANGER_ROUTE_INSIDE_SITE", "DANGER_ROUTE_PROTECTED",
        "SECOND_CRANE_CONFLICT", "PAIR_ASSIGNED_OPERATION_REQUIRED",
        "PAIR_ROUTE_EVIDENCE_REQUIRED", "CONTINUOUS_SERVICE_REGION",
    }
    checks = _require_sequence(checks, "checks")
    for index, check in enumerate(checks):
        check = _require_mapping(check, f"checks[{index}]")
        if not isinstance(check.get("code"), str) or not check["code"].strip():
            raise ValueError(f"checks[{index}].code is invalid")
        if "status" not in check and "passed" not in check:
            raise ValueError(f"checks[{index}] requires status or passed")
        if "passed" in check:
            _require_bool(check["passed"], f"checks[{index}].passed")
        if "status" in check and check["status"] not in {
            "PASS", "FAIL", "WARNING", "BLOCKED", "VALID", "VALID_WITH_CONDITIONS",
            "EXPERT_REVIEW_REQUIRED", "INVALID",
        }:
            raise ValueError(f"checks[{index}].status is invalid")
        for key in ("measured", "measured_value", "limit"):
            if key in check and check[key] is not None:
                value = check[key]
                if isinstance(value, str):
                    text_allowed = (
                        check["code"] in text_value_codes
                        or check["code"].startswith("STAGE2_LOGISTICS_REQUIRED:")
                    )
                    if not text_allowed or not value.strip():
                        raise ValueError(f"checks[{index}].{key} must be a finite number or allowed structured text")
                else:
                    _require_number(value, f"checks[{index}].{key}")
        for key in ("units", "operation_id", "crane_id"):
            if key in check and check[key] is not None and not isinstance(check[key], str):
                raise ValueError(f"checks[{index}].{key} must be a string or null")
        for key in ("conditional", "review_required"):
            if key in check:
                _require_bool(check[key], f"checks[{index}].{key}")
        if "sources" in check:
            sources = _require_sequence(check["sources"], f"checks[{index}].sources")
            for source_index, source in enumerate(sources):
                source = _require_mapping(source, f"checks[{index}].sources[{source_index}]")
                _require_fields(source, ("kind", "document_id", "locator", "sha256"), f"checks[{index}].sources[{source_index}]")
                if any(not isinstance(source[key], str) or not source[key].strip() for key in ("kind", "document_id", "locator")) or not _valid_sha(source["sha256"]):
                    raise ValueError(f"checks[{index}].sources[{source_index}] is invalid")
    _canonical_bytes(checks)


def _valid_sha(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _validate_sheets(sheets, *, portable_paths: bool = False) -> None:
    sheets = _require_sequence(sheets, "sheets")
    if not sheets:
        raise ValueError("sheets must not be empty")
    roles: list[str] = []
    for index, sheet in enumerate(sheets):
        if not isinstance(sheet, SheetArtifact):
            raise ValueError(f"sheets[{index}] is invalid")
        if not sheet.logical_role.strip() or not sheet.path or not _valid_sha(sheet.sha256) or not isinstance(sheet.size_bytes, int) or sheet.size_bytes < 0:
            raise ValueError(f"sheets[{index}] is invalid")
        if Path(sheet.path).suffix.lower() != ".pdf":
            raise ValueError(f"sheets[{index}] must be a PDF artifact")
        if portable_paths:
            portable = PurePosixPath(sheet.path)
            if portable.is_absolute() or len(portable.parts) != 2 or portable.parts[0] != "artifacts":
                raise ValueError(f"sheets[{index}].path is not a normalized artifact path")
            if portable.parts[1] != f"{sheet.sha256}.pdf":
                raise ValueError(f"sheets[{index}].path digest name does not match")
        roles.append(sheet.logical_role)
    if len(set(roles)) != len(roles):
        raise ValueError("sheet roles must be unique")


def _validate_package_structure(package: CalculationPackage, *, portable_paths: bool = False) -> None:
    if not isinstance(package, CalculationPackage):
        raise ValueError("calculation package type is invalid")
    _validate_snapshot(package.input_snapshot)
    _validate_ranked_variants(package.ranked_variants)
    _validate_checks(package.checks)
    _validate_sheets(package.sheets, portable_paths=portable_paths)
    if not isinstance(package.selected_id, str) or not package.selected_id.strip():
        raise ValueError("selected_id is invalid")
    if not isinstance(package.algorithm_version, str) or not package.algorithm_version.strip():
        raise ValueError("algorithm_version is invalid")
    if not isinstance(package.catalog_digest, str) or not package.catalog_digest.strip():
        raise ValueError("catalog_digest is invalid")
    for label, value in (("input_sha256", package.input_sha256), ("canonical_sha256", package.canonical_sha256), ("sheet_manifest_sha256", package.sheet_manifest_sha256)):
        if not _valid_sha(value):
            raise ValueError(f"{label} is invalid")
    envelope = _require_mapping(package.envelope, "envelope")
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in envelope.items()):
        raise ValueError("envelope values must be strings")


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Canonical calculation values must be finite")
        if value == 0.0:
            return 0.0
        return float(format(value, ".15g"))
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise ValueError(f"Unsupported canonical value: {type(value).__name__}")


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        _plain(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _zone_snapshot(zone: RestrictedZone) -> dict[str, object]:
    return {
        "id": zone.id,
        "kind": zone.kind.value,
        "polygon": zone.polygon,
        "height_m": zone.height_m,
        "horizontal_clearance_m": zone.horizontal_clearance_m,
        "verified": zone.verified,
        "source_refs": zone.source_refs,
    }


def _settings_snapshot(settings: CalculationSettings) -> dict[str, object]:
    numeric = {
        key: _require_number(getattr(settings, key), f"settings.{key}", positive=True)
        for key in ("grid_step_m", "local_step_m", "jib_step_m", "time_limit_s")
    }
    seed = _require_int(settings.seed, "settings.seed")
    if settings.priority not in {"balanced", "speed", "cost"}:
        raise ValueError("settings.priority is invalid")
    if settings.catalog_mode not in {"commercial", "research"}:
        raise ValueError("settings.catalog_mode is invalid")
    assignments = []
    for index, assignment in enumerate(_require_sequence(settings.fixed_assignments, "settings.fixed_assignments")):
        row = _require_sequence(assignment, f"settings.fixed_assignments[{index}]")
        if len(row) != 3:
            raise ValueError(f"settings.fixed_assignments[{index}] must contain three integers")
        assignments.append([
            _require_int(row[0], f"settings.fixed_assignments[{index}][0]", minimum=0),
            _require_int(row[1], f"settings.fixed_assignments[{index}][1]", minimum=0),
            _require_int(row[2], f"settings.fixed_assignments[{index}][2]", minimum=1, maximum=2),
        ])
    return {
        **numeric,
        "seed": seed,
        "priority": settings.priority,
        "catalog_mode": settings.catalog_mode,
        "fixed_assignments": assignments,
    }


def canonical_stage1_input_snapshot(
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
) -> dict[str, object]:
    """Return only inputs that can alter the Stage 1 engineering result."""
    if not str(catalog_digest).strip():
        raise ValueError("catalog_digest is required")
    site = project.site
    def source_sha(path: str) -> str:
        source = Path(path) if path else None
        return _sha256_file(source) if source is not None and source.is_file() else ""

    snapshot = {
        "snapshot_schema": 3,
        "catalog_digest": str(catalog_digest),
        "calculation_input_mode": project.calculation_input_mode.value,
        "standard_area_case": {
            "enabled": project.standard_area_case.enabled,
            "load_kg": project.standard_area_case.load_kg,
            "rigging_kg": project.standard_area_case.rigging_kg,
            "total_kg": project.standard_area_case.total_kg,
            "hook_allowance_m": project.standard_area_case.hook_allowance_m,
            "clearance_m": project.standard_area_case.clearance_m,
            "element_height_m": project.standard_area_case.element_height_m,
            "rigging_height_m": project.standard_area_case.rigging_height_m,
            "version": project.standard_area_case.version,
        },
        "source_files": {
            "plan_sha256": source_sha(project.source_plan_pdf),
            "section_sha256": source_sha(project.source_section_pdf),
        },
        "settings": _settings_snapshot(settings),
        "vertical": {
            "pit_bottom_m": project.pit_bottom_m,
            "parapet_m": project.parapet_m,
            "floors": project.floors,
            "section_building_contour": project.section_building_contour,
        },
        "site": {
            "boundary": site.boundary,
            "building": site.building,
            "restricted_zones": [_zone_snapshot(zone) for zone in site.restricted_zones],
            "min_crane_to_building_m": site.min_crane_to_building_m,
            "max_crane_to_building_m": site.max_crane_to_building_m,
        },
        "loads": [asdict(load) for load in project.loads],
        "work_points": [asdict(point) for point in project.work_points],
        "operation": {
            "hours_per_day": project.hours_per_day,
            "utilization": project.utilization,
            "protective_screen_possible": project.protective_screen_possible,
            "commercial_offer_present": project.commercial_offer_present,
            "commercial_offer_daily_cost": project.commercial_offer_daily_cost,
            "restricted_zones_confirmed": project.restricted_zones_confirmed,
            "loads_verified": project.loads_verified,
            "vertical_clearance_m": project.vertical_clearance_m,
        },
        "tie_inputs": {
            "tie_ins_possible": project.tie_ins_possible,
            "tie_length_m": project.tie_length_m,
            "tie_angle_deg": project.tie_angle_deg,
            "floors": project.floors,
            "section_building_contour": project.section_building_contour,
        },
        "calibration": {
            "plan_origin_x_px": project.plan_origin_x_px,
            "plan_origin_y_px": project.plan_origin_y_px,
            "plan_m_per_pixel": project.plan_m_per_pixel,
            "plan_crop_box": project.plan_crop_box,
            "section_origin_x_px": project.section_origin_x_px,
            "section_origin_y_px": project.section_origin_y_px,
            "section_axis_dx": project.section_axis_dx,
            "section_axis_dy": project.section_axis_dy,
            "section_m_per_pixel": project.section_m_per_pixel,
            "section_crop_box": project.section_crop_box,
        },
    }
    normalized = _plain(snapshot)
    _validate_snapshot(normalized)
    return normalized


def canonical_input_snapshot(
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
) -> dict[str, object]:
    """Compatibility name for the canonical Stage 1 engineering snapshot."""
    return canonical_stage1_input_snapshot(project, settings, catalog_digest)


def stage1_engineering_sha256(
    project: ProjectInput,
    catalog_digest: str = "",
) -> str:
    """Hash project engineering inputs while excluding settings and logistics."""
    sentinel = catalog_digest or "PROJECT-ENGINEERING-SNAPSHOT"
    snapshot = canonical_stage1_input_snapshot(project, CalculationSettings(), sentinel)
    snapshot.pop("settings", None)
    if not catalog_digest:
        snapshot.pop("catalog_digest", None)
    return _sha256_bytes(_canonical_bytes(snapshot))


def _ranked_snapshot(item: RankedVariant) -> dict[str, object]:
    if not isinstance(item, RankedVariant):
        raise ValueError("ranked variant must be RankedVariant")
    candidate = _plain(item.candidate)
    # Logistics proposals are a transient Stage 2 convenience.  They must not
    # alter the identity or the tamper-evident package of the technical crane
    # placement selected at Stage 1.
    candidate.pop("suggested_logistics_zones", None)
    return _plain({
        "candidate_id": item.candidate_id,
        "candidate": candidate,
        "metrics": item.metrics,
        "rank": item.rank,
        "selection_explanation": item.selection_explanation,
    })


def canonical_ranked_variant_snapshot(item: RankedVariant) -> bytes:
    """Return immutable canonical evidence for every acceptance-relevant field."""
    return _canonical_bytes(_ranked_snapshot(item))


def ranked_variant_fingerprint(item: RankedVariant) -> str:
    """Return the SHA-256 identity of a complete ranked Stage 1 variant."""
    return _sha256_bytes(canonical_ranked_variant_snapshot(item))


def _sheet_items(sheet_files) -> list[tuple[str, Path]]:
    if isinstance(sheet_files, Mapping):
        result = [(str(role), Path(path)) for role, path in sheet_files.items()]
    else:
        result = [(Path(path).stem, Path(path)) for path in sheet_files]
    result.sort(key=lambda item: item[0])
    if len({role for role, _ in result}) != len(result):
        raise ValueError("Sheet logical roles must be unique")
    return result


def _calculation_block(
    snapshot: dict[str, object],
    ranked_variants: Iterable[dict[str, object]],
    selected_id: str,
    checks: Iterable[dict[str, object]],
    algorithm_version: str,
) -> dict[str, object]:
    return {
        "input_snapshot": snapshot,
        "ranked_variants": list(ranked_variants),
        "selected_id": selected_id,
        "checks": list(checks),
        "algorithm_version": algorithm_version,
    }


def _manifest(sheets: Iterable[SheetArtifact]) -> list[dict[str, object]]:
    return [
        {"logical_role": sheet.logical_role, "sha256": sheet.sha256, "size_bytes": sheet.size_bytes}
        for sheet in sorted(sheets, key=lambda item: item.logical_role)
    ]


def build_calculation_package(
    snapshot: dict[str, object],
    ranked: Iterable[RankedVariant],
    selected_id: str,
    checks,
    sheet_files,
    algorithm_version: str,
) -> CalculationPackage:
    if not str(algorithm_version).strip():
        raise ValueError("algorithm_version is required")
    normalized_snapshot = _plain(snapshot)
    _validate_snapshot(normalized_snapshot)
    catalog_digest = str(normalized_snapshot.get("catalog_digest", ""))
    if not catalog_digest:
        raise ValueError("snapshot catalog_digest is required")
    ranked_snapshots = tuple(_ranked_snapshot(item) for item in ranked)
    _validate_ranked_variants(ranked_snapshots)
    ids = [str(item.get("candidate_id", "")) for item in ranked_snapshots]
    if not selected_id or ids.count(selected_id) != 1:
        raise ValueError("selected_id must identify exactly one ranked variant")
    normalized_checks = tuple(_plain(item) for item in checks)
    _validate_checks(normalized_checks)
    sheets: list[SheetArtifact] = []
    for role, path in _sheet_items(sheet_files):
        if not role.strip() or not path.is_file():
            raise ValueError(f"Stage 1 sheet is missing: {role}")
        sheets.append(SheetArtifact(role, str(path.resolve()), _sha256_file(path), path.stat().st_size))
    input_sha = _sha256_bytes(_canonical_bytes(normalized_snapshot))
    block = _calculation_block(
        normalized_snapshot, ranked_snapshots, selected_id, normalized_checks, str(algorithm_version)
    )
    canonical_sha = _sha256_bytes(_canonical_bytes(block))
    manifest_sha = _sha256_bytes(_canonical_bytes(_manifest(sheets)))
    package = CalculationPackage(
        PACKAGE_SCHEMA_VERSION,
        normalized_snapshot,
        input_sha,
        ranked_snapshots,
        selected_id,
        normalized_checks,
        str(algorithm_version),
        catalog_digest,
        canonical_sha,
        tuple(sheets),
        manifest_sha,
        {},
    )
    _validate_package_structure(package)
    return package


def _package_dict(package: CalculationPackage) -> dict[str, object]:
    return {
        "schema_version": package.schema_version,
        "canonical": {
            "input_snapshot": package.input_snapshot,
            "input_sha256": package.input_sha256,
            "ranked_variants": list(package.ranked_variants),
            "selected_id": package.selected_id,
            "checks": list(package.checks),
            "algorithm_version": package.algorithm_version,
            "catalog_digest": package.catalog_digest,
            "canonical_sha256": package.canonical_sha256,
        },
        "sheets": [asdict(sheet) for sheet in package.sheets],
        "sheet_manifest_sha256": package.sheet_manifest_sha256,
        "envelope": package.envelope,
    }


def _sheet_path(
    sheet: SheetArtifact,
    base_dir: Path | None = None,
    *,
    strict_portable: bool = False,
) -> Path:
    path = Path(sheet.path)
    if strict_portable:
        if base_dir is None:
            raise ValueError("portable artifact base directory is required")
        portable = PurePosixPath(sheet.path)
        if portable.is_absolute() or len(portable.parts) != 2 or portable.parts[0] != "artifacts" or portable.parts[1] != f"{sheet.sha256}.pdf":
            raise ValueError("sheet path is not a normalized content-addressed artifact")
        artifact_root = base_dir / "artifacts"
        path = artifact_root / portable.parts[1]
        if artifact_root.is_symlink() or path.is_symlink():
            raise ValueError("symlinked sheet artifacts are not allowed")
        resolved_root = artifact_root.resolve()
        resolved_path = path.resolve()
        if resolved_path.parent != resolved_root:
            raise ValueError("sheet artifact escapes its store")
        return resolved_path
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    return path


def _integrity_errors(
    package: CalculationPackage,
    *,
    verify_files: bool = True,
    base_dir: Path | None = None,
    portable_paths: bool = False,
) -> list[str]:
    errors: list[str] = []
    try:
        _validate_package_structure(package, portable_paths=portable_paths)
        if package.schema_version != PACKAGE_SCHEMA_VERSION:
            errors.append("unsupported schema")
        if package.catalog_digest != str(package.input_snapshot.get("catalog_digest", "")):
            errors.append("catalog digest mismatch")
        if package.input_sha256 != _sha256_bytes(_canonical_bytes(package.input_snapshot)):
            errors.append("input digest mismatch")
        block = _calculation_block(
            package.input_snapshot, package.ranked_variants, package.selected_id,
            package.checks, package.algorithm_version,
        )
        if package.canonical_sha256 != _sha256_bytes(_canonical_bytes(block)):
            errors.append("canonical digest mismatch")
        ids = [str(item["candidate_id"]) for item in package.ranked_variants]
        if len(set(ids)) != len(ids):
            errors.append("duplicate ranked variant IDs")
        if ids.count(package.selected_id) != 1:
            errors.append("selected variant mismatch")
        roles = [sheet.logical_role for sheet in package.sheets]
        if not roles or len(set(roles)) != len(roles):
            errors.append("sheet role mismatch")
        if package.sheet_manifest_sha256 != _sha256_bytes(_canonical_bytes(_manifest(package.sheets))):
            errors.append("sheet manifest mismatch")
        if verify_files:
            for sheet in package.sheets:
                path = _sheet_path(sheet, base_dir, strict_portable=portable_paths)
                if not path.is_file():
                    errors.append(f"missing sheet {sheet.logical_role}")
                elif path.stat().st_size != sheet.size_bytes or _sha256_file(path) != sheet.sha256:
                    errors.append(f"sheet digest mismatch {sheet.logical_role}")
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        errors.append("malformed canonical content")
    return errors


def package_status(
    package: CalculationPackage,
    project: ProjectInput,
    settings: CalculationSettings,
    catalog_digest: str,
    algorithm_version: str,
) -> str:
    if _integrity_errors(package):
        return "CORRUPT"
    current = canonical_input_snapshot(project, settings, catalog_digest)
    if (
        package.algorithm_version != algorithm_version
        or package.catalog_digest != catalog_digest
        or package.input_sha256 != _sha256_bytes(_canonical_bytes(current))
    ):
        return "STALE"
    return "CURRENT"


def _archive_path(target: Path) -> Path:
    for index in range(1, 10000):
        candidate = target.with_name(f"{target.stem}.archive.{index:03d}{target.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("Calculation package archive limit exceeded")


def _portable_package(target: Path, package: CalculationPackage) -> CalculationPackage:
    artifact_dir = target.parent / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    portable: list[SheetArtifact] = []
    for sheet in package.sheets:
        source = _sheet_path(sheet)
        suffix = source.suffix.lower() or ".bin"
        destination = artifact_dir / f"{sheet.sha256}{suffix}"
        if destination.exists():
            if destination.stat().st_size != sheet.size_bytes or _sha256_file(destination) != sheet.sha256:
                raise ValueError(f"Immutable sheet artifact is corrupt: {sheet.logical_role}")
        else:
            temporary = artifact_dir / f".{destination.name}.{uuid4().hex}.tmp"
            try:
                shutil.copy2(source, temporary)
                if temporary.stat().st_size != sheet.size_bytes or _sha256_file(temporary) != sheet.sha256:
                    raise ValueError(f"Sheet changed while packaging: {sheet.logical_role}")
                temporary.replace(destination)
            finally:
                if temporary.exists():
                    temporary.unlink()
        relative = destination.relative_to(target.parent).as_posix()
        portable.append(replace(sheet, path=relative))
    result = replace(package, sheets=tuple(portable))
    if _integrity_errors(result, base_dir=target.parent, portable_paths=True):
        raise ValueError("Cannot persist calculation package artifacts")
    return result


def save_calculation_package(path: Path, package: CalculationPackage) -> None:
    target = Path(path)
    if _integrity_errors(package):
        raise ValueError("Cannot save a corrupt calculation package")
    target.parent.mkdir(parents=True, exist_ok=True)
    portable_package = _portable_package(target, package)
    serialized = json.dumps(
        _plain(_package_dict(portable_package)), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False,
    )
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(serialized, encoding="utf-8")
        if target.exists():
            shutil.copy2(target, _archive_path(target))
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_calculation_package(path: Path) -> CalculationPackage:
    source = Path(path)
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid calculation package JSON") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != PACKAGE_SCHEMA_VERSION:
        raise ValueError("Unsupported calculation package schema")
    try:
        canonical = _require_mapping(raw["canonical"], "canonical")
        sheets = tuple(SheetArtifact(**item) for item in raw["sheets"])
        package = CalculationPackage(
            int(raw["schema_version"]),
            canonical["input_snapshot"],
            str(canonical["input_sha256"]),
            tuple(canonical["ranked_variants"]),
            str(canonical["selected_id"]),
            tuple(canonical["checks"]),
            str(canonical["algorithm_version"]),
            str(canonical["catalog_digest"]),
            str(canonical["canonical_sha256"]),
            sheets,
            str(raw["sheet_manifest_sha256"]),
            dict(raw.get("envelope", {})),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Malformed calculation package") from exc
    if _integrity_errors(package, base_dir=source.parent, portable_paths=True):
        raise ValueError("Corrupt calculation package")
    resolved_sheets = tuple(
        replace(sheet, path=str(_sheet_path(sheet, source.parent, strict_portable=True)))
        for sheet in package.sheets
    )
    return replace(package, sheets=resolved_sheets)
