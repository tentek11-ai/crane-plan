"""Создание, сохранение и восстановление переносимых папок проектов."""

from __future__ import annotations

import json
import math
import re
import shutil
import os
import types
import typing
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from uuid import uuid4

from .calculation_models import CalculationPackage
from .calculation_package import load_calculation_package, save_calculation_package
from .stability.serialization import StabilityProtocol, read_stability_protocol
from .models import (
    CalculationInputMode,
    Load,
    ProjectInput,
    RestrictedZone,
    RestrictedZoneKind,
    SiteInput,
    ScenarioResult,
    StandardAreaLoadCase,
    WarningAcceptance,
    WorkflowStage,
    WorkPoint,
)
from .logistics_zones import canonicalize_legacy_logistics, sync_legacy_logistics
from .pprk_models import PPRKReleaseConfig
from .engine.service import ENGINE_VERSION
from .release_identity import APP_VERSION, RELEASE_ID


def safe_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*]+', "_", value).strip(" .")
    return value or "Без названия"


def _restore_typed(value, expected_type):
    if expected_type is typing.Any or expected_type is None:
        return value
    origin = typing.get_origin(expected_type)
    arguments = typing.get_args(expected_type)
    if origin in (typing.Union, types.UnionType):
        if value is None and type(None) in arguments:
            return None
        for candidate in arguments:
            if candidate is type(None):
                continue
            try:
                return _restore_typed(value, candidate)
            except (TypeError, ValueError):
                continue
        return value
    if origin is list:
        item_type = arguments[0] if arguments else typing.Any
        return [_restore_typed(item, item_type) for item in value]
    if origin is tuple:
        if len(arguments) == 2 and arguments[1] is Ellipsis:
            return tuple(_restore_typed(item, arguments[0]) for item in value)
        return tuple(
            _restore_typed(item, item_type)
            for item, item_type in zip(value, arguments)
        )
    if origin is dict:
        key_type, item_type = arguments or (typing.Any, typing.Any)
        return {
            _restore_typed(key, key_type): _restore_typed(item, item_type)
            for key, item in value.items()
        }
    if origin is typing.Literal:
        return value
    if isinstance(expected_type, type) and issubclass(expected_type, Enum):
        return expected_type(value)
    if isinstance(expected_type, type) and is_dataclass(expected_type):
        hints = typing.get_type_hints(expected_type)
        return expected_type(**{
            field.name: _restore_typed(value[field.name], hints.get(field.name, typing.Any))
            for field in fields(expected_type)
            if field.name in value
        })
    if expected_type in (str, int, float, bool):
        return expected_type(value)
    return value


def scenario_result_from_dict(value: dict[str, object]) -> ScenarioResult:
    """Rehydrate the immutable accepted candidate stored in a calculation package."""
    if not isinstance(value, dict):
        raise ValueError("Снимок расчётного варианта повреждён")
    return _restore_typed(value, ScenarioResult)


def project_folder_name(project: ProjectInput) -> str:
    return safe_name(f"{project.year} — {project.city} — {project.name}")


def create_project_folder(root: str | Path, project: ProjectInput) -> Path:
    folder = Path(root) / project_folder_name(project)
    for child in ("sources", "revisions", "reports"):
        (folder / child).mkdir(parents=True, exist_ok=True)
    return folder


def save_project(
    folder: str | Path,
    project: ProjectInput,
    scenarios: list[dict] | None = None,
    *,
    selected_scenario_index: int | None = None,
    scenario_verifications: list[dict] | None = None,
) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not project.site.logistics_zones and (
        project.site.unloading_zone or project.site.storage_zones
    ):
        project.site.logistics_zones = canonicalize_legacy_logistics(project.site)
    sync_legacy_logistics(project.site)
    payload = project.to_dict()
    payload["schema_version"] = 6
    payload["app_version"] = project.app_version or APP_VERSION
    payload["engine_version"] = project.engine_version or ENGINE_VERSION
    payload["release_id"] = project.release_id or RELEASE_ID
    payload["saved_at"] = datetime.now().isoformat(timespec="seconds")
    payload["scenarios"] = scenarios or []
    payload["selected_scenario_index"] = selected_scenario_index
    payload["scenario_verifications"] = scenario_verifications or []
    target = folder / "project.json"
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(serialized, encoding="utf-8")
    os.replace(temporary, target)
    revision = folder / "revisions" / f"project_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid4().hex[:8]}.json"
    revision.parent.mkdir(parents=True, exist_ok=True)
    revision.write_text(serialized, encoding="utf-8")
    return target


def copy_source_pdf(source: str | Path, folder: str | Path, role: str) -> Path:
    source = Path(source)
    target = Path(folder) / "sources" / f"{safe_name(role)}_{safe_name(source.name)}"
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)
    return target


def save_project_calculation_package(folder: str | Path, package: CalculationPackage) -> Path:
    """Persist the accepted Stage 1 package outside editable project.json."""
    target = Path(folder) / "calculation" / "accepted-package.json"
    save_calculation_package(target, package)
    return target


def load_project_calculation_package(folder: str | Path) -> CalculationPackage:
    return load_calculation_package(Path(folder) / "calculation" / "accepted-package.json")


def load_project_stability_protocol(folder: str | Path) -> StabilityProtocol | None:
    """Discover the optional sidecar without adding it to project.json."""
    target = Path(folder) / "reports" / "stability_analysis.json"
    return read_stability_protocol(target) if target.is_file() else None


def load_project(path: str | Path) -> ProjectInput:
    source = Path(path)
    if source.is_dir():
        source = source / "project.json"
    if not source.is_file():
        raise ValueError("Файл project.json не найден")
    if source.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("project.json превышает допустимый размер 20 МБ")
    data = json.loads(source.read_text(encoding="utf-8"))
    source_schema_version = data.get("schema_version")
    if source_schema_version not in (None, 1, 2, 3, 4, 5, 6):
        raise ValueError(f"Неподдерживаемая версия проекта: {data.get('schema_version')}")
    for key in ("site", "loads", "work_points"):
        if key not in data:
            raise ValueError(f"Повреждённый проект: отсутствует раздел {key}")
    site_data = data["site"]
    restricted_zones: list[RestrictedZone] = []
    for index, item in enumerate(site_data.get("restricted_zones", []), start=1):
        if isinstance(item, dict):
            restricted_zones.append(
                RestrictedZone(
                    id=str(item.get("id") or f"zone-{index}"),
                    name=str(item.get("name") or f"Опасная зона {index}"),
                    kind=RestrictedZoneKind(item.get("kind", RestrictedZoneKind.FULL_EXCLUSION)),
                    polygon=[tuple(point) for point in item.get("polygon", [])],
                    height_m=float(item.get("height_m", 0.0)),
                    horizontal_clearance_m=float(item.get("horizontal_clearance_m", 0.0)),
                    note=str(item.get("note", "")),
                    verified=bool(item.get("verified", True)),
                    source_refs=[str(value) for value in item.get("source_refs", [])],
                )
            )
        else:
            restricted_zones.append(
                RestrictedZone(
                    id=f"legacy-zone-{index}",
                    name=f"Опасная зона {index}",
                    kind=RestrictedZoneKind.FULL_EXCLUSION,
                    polygon=[tuple(point) for point in item],
                    height_m=0.0,
                    verified=False,
                )
            )
    site = SiteInput(
        boundary=[tuple(p) for p in site_data["boundary"]],
        building=[tuple(p) for p in site_data["building"]],
        restricted_zones=restricted_zones,
        unloading_zone=[tuple(p) for p in site_data.get("unloading_zone", [])],
        storage_zones=[[tuple(p) for p in zone] for zone in site_data.get("storage_zones", [])],
        min_crane_to_building_m=site_data.get("min_crane_to_building_m", 1.0),
        max_crane_to_building_m=site_data.get("max_crane_to_building_m", 25.0),
        entrances=site_data.get("entrances", []),
        unloading_mode=site_data.get("unloading_mode", "MANUAL"),
        unloading_proposals=site_data.get("unloading_proposals", []),
        unloading_selection=site_data.get("unloading_selection", {}),
        logistics_zones=site_data.get("logistics_zones", []),
    )
    if "logistics_zones" not in site_data:
        site.logistics_zones = canonicalize_legacy_logistics(site)
    else:
        # In schema 6 the canonical list is authoritative, including an
        # intentionally empty list. Remove any stale compatibility polygons.
        sync_legacy_logistics(site)
    fields = {key: value for key, value in data.items() if key in ProjectInput.__dataclass_fields__}
    fields["site"] = site
    fields["loads"] = [Load(**item) for item in data["loads"]]
    fields["work_points"] = []
    for item in data["work_points"]:
        point_fields = dict(item)
        point_fields.setdefault("critical_load_indices", [])
        fields["work_points"].append(WorkPoint(**point_fields))
    fields["schema_version"] = 6
    if source_schema_version in (None, 1, 2, 3, 4):
        fields["workflow_stage"] = WorkflowStage.ARRANGEMENT
        has_explicit_operations = bool(fields["work_points"])
        fields["calculation_input_mode"] = (
            CalculationInputMode.EXPLICIT_OPERATIONS
            if has_explicit_operations
            else CalculationInputMode.STANDARD_AREA
        )
        fields["standard_area_case"] = StandardAreaLoadCase(
            enabled=not has_explicit_operations,
        )
        fields["accepted_stage1_sha256"] = ""
    else:
        fields["workflow_stage"] = WorkflowStage(
            data.get("workflow_stage", WorkflowStage.ARRANGEMENT)
        )
        fields["calculation_input_mode"] = CalculationInputMode(
            data.get("calculation_input_mode", CalculationInputMode.STANDARD_AREA)
        )
        fields["standard_area_case"] = StandardAreaLoadCase(
            **data.get("standard_area_case", {})
        )
    fields["pprk_release"] = PPRKReleaseConfig.from_dict(data.get("pprk_release", {}))
    fields["warning_acceptances"] = [
        WarningAcceptance(**item) for item in data.get("warning_acceptances", [])
    ]
    for key in ("plan_crop_box", "section_crop_box"):
        if key in fields:
            fields[key] = tuple(fields[key])
    if "section_building_contour" in fields:
        fields["section_building_contour"] = [tuple(point) for point in fields["section_building_contour"]]
    project = ProjectInput(**fields)
    # Old project files can contain previously calculated placements. Keep
    # only their finite coordinates as transient optimizer hints; they are
    # independently rechecked and are never serialized as project inputs.
    hints: list[tuple[float, float]] = []
    for scenario in data.get("scenarios", ()):
        if not isinstance(scenario, dict):
            continue
        for placement in scenario.get("placements", ()):
            if not isinstance(placement, dict):
                continue
            x, y = placement.get("x"), placement.get("y")
            if (
                isinstance(x, (int, float)) and not isinstance(x, bool)
                and isinstance(y, (int, float)) and not isinstance(y, bool)
                and math.isfinite(x) and math.isfinite(y)
            ):
                point = (float(x), float(y))
                if point not in hints:
                    hints.append(point)
    project._legacy_candidate_points = tuple(hints)
    return project
