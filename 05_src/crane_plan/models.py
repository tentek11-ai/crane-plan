"""Переносимые модели данных проекта без внешних зависимостей."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import math
from typing import Any

from .pprk_models import PPRKReleaseConfig


Point = tuple[float, float]


def _plain_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_value(item) for item in value]
    return value


class RestrictedZoneKind(str, Enum):
    LOAD_PROHIBITED = "LOAD_PROHIBITED"
    HEIGHT_OBSTACLE = "HEIGHT_OBSTACLE"
    FULL_EXCLUSION = "FULL_EXCLUSION"


class WorkflowStage(str, Enum):
    ARRANGEMENT = "ARRANGEMENT"
    PPRK = "PPRK"


class CalculationInputMode(str, Enum):
    STANDARD_AREA = "STANDARD_AREA"
    EXPLICIT_OPERATIONS = "EXPLICIT_OPERATIONS"


class UnloadingMode(str, Enum):
    MANUAL = "MANUAL"
    AUTOMATIC = "AUTOMATIC"


class ProposalOrigin(str, Enum):
    GENERATED = "GENERATED"
    USER_ADJUSTED = "USER_ADJUSTED"
    MANUAL_LEGACY = "MANUAL_LEGACY"


class LogisticsZoneKind(str, Enum):
    UNLOADING = "UNLOADING"
    STORAGE = "STORAGE"


class LogisticsZoneOrigin(str, Enum):
    GENERATED = "GENERATED"
    USER_ADJUSTED = "USER_ADJUSTED"
    MANUAL = "MANUAL"
    LEGACY = "LEGACY"


class LogisticsZoneState(str, Enum):
    PREVIEW = "PREVIEW"
    VALID = "VALID"
    WARNING = "WARNING"


@dataclass
class LogisticsZone:
    id: str
    kind: LogisticsZoneKind
    polygon: list[Point]
    assigned_crane_slots: tuple[int, ...] = ()
    stage1_variant_id: str = ""
    origin: LogisticsZoneOrigin = LogisticsZoneOrigin.MANUAL
    profile_id: str = ""
    vehicle_polygon: list[Point] = field(default_factory=list)
    orientation_deg: float = 0.0
    state: LogisticsZoneState = LogisticsZoneState.VALID
    warnings: list[str] = field(default_factory=list)
    algorithm_version: str = "LOGISTICS-POST-1.0"

    def __post_init__(self) -> None:
        self.kind = LogisticsZoneKind(self.kind)
        self.origin = LogisticsZoneOrigin(self.origin)
        self.state = LogisticsZoneState(self.state)
        self.polygon = [tuple(point) for point in self.polygon]
        self.vehicle_polygon = [tuple(point) for point in self.vehicle_polygon]
        self.assigned_crane_slots = tuple(
            dict.fromkeys(int(slot) for slot in self.assigned_crane_slots)
        )
        if not str(self.id).strip():
            raise ValueError("Идентификатор логистической зоны не может быть пустым")
        if any(slot <= 0 for slot in self.assigned_crane_slots):
            raise ValueError("Номера кранов в назначении зоны должны быть положительными")
        if not math.isfinite(float(self.orientation_deg)):
            raise ValueError("Ориентация логистической зоны должна быть конечным числом")


class AccessCheckStatus(str, Enum):
    PRELIMINARY = "PRELIMINARY"
    FAILED = "FAILED"


@dataclass
class SiteEntrance:
    id: str
    point: Point
    boundary_segment_index: int
    opening_width_m: float = 6.0
    enabled: bool = True
    label: str = ""

    def __post_init__(self) -> None:
        self.point = tuple(self.point)
        if not self.id.strip():
            raise ValueError("Идентификатор въезда не может быть пустым")
        if type(self.boundary_segment_index) is not int or self.boundary_segment_index < 0:
            raise ValueError("Индекс сегмента границы для въезда должен быть неотрицательным")
        if any(not math.isfinite(value) for value in self.point) or not math.isfinite(self.opening_width_m) or self.opening_width_m <= 0:
            raise ValueError("Координаты и ширина въезда должны быть конечными положительными значениями")


@dataclass
class UnloadingZoneProposal:
    id: str
    entrance_id: str
    profile_id: str
    working_polygon: list[Point]
    vehicle_polygon: list[Point]
    access_corridor: list[Point]
    orientation_deg: float
    vehicle_length_m: float
    vehicle_width_m: float
    working_length_m: float
    working_width_m: float
    access_status: AccessCheckStatus = AccessCheckStatus.PRELIMINARY
    origin: ProposalOrigin = ProposalOrigin.GENERATED
    diagnostics: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.access_status = AccessCheckStatus(self.access_status)
        self.origin = ProposalOrigin(self.origin)
        self.working_polygon = [tuple(point) for point in self.working_polygon]
        self.vehicle_polygon = [tuple(point) for point in self.vehicle_polygon]
        self.access_corridor = [tuple(point) for point in self.access_corridor]
        if not self.id.strip() or not self.entrance_id.strip() or not self.profile_id.strip():
            raise ValueError("Идентификатор предложения, въезда и профиля не может быть пустым")
        dimensions = (
            self.vehicle_length_m,
            self.vehicle_width_m,
            self.working_length_m,
            self.working_width_m,
        )
        if any(not math.isfinite(value) or value <= 0 for value in dimensions):
            raise ValueError("Размеры зоны разгрузки должны быть конечными положительными числами")


@dataclass
class UnloadingZoneSelection:
    selected_proposal_ids: list[str] = field(default_factory=list)
    accepted: bool = False
    user_adjusted: bool = False
    warning_comment: str = ""


@dataclass
class StandardAreaLoadCase:
    enabled: bool = True
    load_kg: float = 1600.0
    rigging_kg: float = 200.0
    clearance_m: float = 2.3
    element_height_m: float = 3.0
    rigging_height_m: float = 1.5
    version: str = "MONOLITHIC-1800-V1"

    def __post_init__(self) -> None:
        values = (
            self.load_kg,
            self.rigging_kg,
            self.clearance_m,
            self.element_height_m,
            self.rigging_height_m,
        )
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError(
                "Параметры стандартного расчётного случая должны быть "
                "конечными неотрицательными числами"
            )

    @property
    def total_kg(self) -> float:
        return self.load_kg + self.rigging_kg

    @property
    def hook_allowance_m(self) -> float:
        return self.clearance_m + self.element_height_m + self.rigging_height_m


@dataclass(frozen=True)
class AreaCoverageRequirement:
    id: str
    polygon: tuple[Point, ...]
    level_m: float
    total_kg: float
    source_version: str

    def __post_init__(self) -> None:
        normalized = tuple((float(x), float(y)) for x, y in self.polygon)
        if len(normalized) > 1 and normalized[0] == normalized[-1]:
            normalized = normalized[:-1]
        object.__setattr__(self, "polygon", normalized)
        if len(normalized) < 3 or len(set(normalized)) < 3:
            raise ValueError("Контур покрытия должен содержать не менее трёх уникальных точек")
        if any(not math.isfinite(value) for point in normalized for value in point):
            raise ValueError("Координаты контура покрытия должны быть конечными")
        twice_area = sum(
            x1 * y2 - x2 * y1
            for (x1, y1), (x2, y2) in zip(normalized, normalized[1:] + normalized[:1])
        )
        if math.isclose(twice_area, 0.0, abs_tol=1e-9):
            raise ValueError("Контур покрытия должен иметь ненулевую площадь")
        edge_count = len(normalized)
        for first in range(edge_count):
            a1 = normalized[first]
            a2 = normalized[(first + 1) % edge_count]
            for second in range(first + 1, edge_count):
                if second in {first, (first + 1) % edge_count}:
                    continue
                if first == 0 and second == edge_count - 1:
                    continue
                b1 = normalized[second]
                b2 = normalized[(second + 1) % edge_count]
                if _segments_intersect(a1, a2, b1, b2):
                    raise ValueError("Контур покрытия не должен самопересекаться")
        if not math.isfinite(self.level_m):
            raise ValueError("Высотная отметка покрытия должна быть конечной")
        if not math.isfinite(self.total_kg) or self.total_kg < 0:
            raise ValueError("Масса расчётного случая должна быть конечной и неотрицательной")


def _segments_intersect(a1: Point, a2: Point, b1: Point, b2: Point) -> bool:
    def orientation(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    ab1 = orientation(a1, a2, b1)
    ab2 = orientation(a1, a2, b2)
    ba1 = orientation(b1, b2, a1)
    ba2 = orientation(b1, b2, a2)
    return ab1 * ab2 <= 0.0 and ba1 * ba2 <= 0.0


@dataclass
class RestrictedZone:
    id: str
    name: str
    kind: RestrictedZoneKind
    polygon: list[Point]
    height_m: float
    horizontal_clearance_m: float = 0.0
    note: str = ""
    verified: bool = True
    source_refs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.kind = RestrictedZoneKind(self.kind)
        self.polygon = [tuple(point) for point in self.polygon]
        if len(set(self.polygon)) < 3:
            raise ValueError("Контур опасной зоны должен содержать не менее трёх уникальных точек")
        if self.height_m < 0:
            raise ValueError("Высота опасной зоны не может быть отрицательной")
        if self.horizontal_clearance_m < 0:
            raise ValueError("Дополнительный горизонтальный запас не может быть отрицательным")

    def __iter__(self):
        return iter(self.polygon)

    def __len__(self) -> int:
        return len(self.polygon)

    def __getitem__(self, index):
        return self.polygon[index]


@dataclass(frozen=True)
class WarningAcceptance:
    warning_id: str
    input_sha256: str
    comment: str = ""


@dataclass
class Load:
    name: str
    load_kg: float
    rigging_kg: float
    length_m: float
    width_m: float
    height_m: float
    lifts: int = 1
    active: bool = True
    exclusion_reason: str = ""
    rigging_height_m: float = 1.5
    rigging_type: str = ""
    rigging_branch_count: int | None = None
    sling_identification: str = ""
    rigging_capacity_kg: float | None = None
    rigging_evidence: str = ""
    rigging_verified: bool = False

    @property
    def total_kg(self) -> float:
        return self.load_kg + self.rigging_kg

    @property
    def largest_dimension_m(self) -> float:
        return max(self.length_m, self.width_m, self.height_m)


@dataclass
class WorkPoint:
    x: float
    y: float
    level_m: float
    load_index: int
    name: str = "Точка подачи груза"
    special_roof_load: bool = False
    critical_load_indices: list[int] = field(default_factory=list)

    def assigned_load_indices(self) -> tuple[int, ...]:
        if self.critical_load_indices:
            return tuple(dict.fromkeys(self.critical_load_indices))
        return (self.load_index,)

    @property
    def point(self) -> Point:
        return (self.x, self.y)


@dataclass
class SiteInput:
    boundary: list[Point]
    building: list[Point]
    restricted_zones: list[RestrictedZone] = field(default_factory=list)
    unloading_zone: list[Point] = field(default_factory=list)
    storage_zones: list[list[Point]] = field(default_factory=list)
    min_crane_to_building_m: float = 1.0
    max_crane_to_building_m: float = 25.0
    entrances: list[SiteEntrance] = field(default_factory=list)
    unloading_mode: UnloadingMode = UnloadingMode.MANUAL
    unloading_proposals: list[UnloadingZoneProposal] = field(default_factory=list)
    unloading_selection: UnloadingZoneSelection = field(default_factory=UnloadingZoneSelection)
    logistics_zones: list[LogisticsZone] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.unloading_mode = UnloadingMode(self.unloading_mode)
        self.entrances = [
            item if isinstance(item, SiteEntrance) else SiteEntrance(**item)
            for item in self.entrances
        ]
        self.unloading_proposals = [
            item if isinstance(item, UnloadingZoneProposal) else UnloadingZoneProposal(**item)
            for item in self.unloading_proposals
        ]
        if not isinstance(self.unloading_selection, UnloadingZoneSelection):
            self.unloading_selection = UnloadingZoneSelection(**self.unloading_selection)
        self.logistics_zones = [
            item if isinstance(item, LogisticsZone) else LogisticsZone(**item)
            for item in self.logistics_zones
        ]
        logistics_ids = [item.id for item in self.logistics_zones]
        if len(logistics_ids) != len(set(logistics_ids)):
            raise ValueError("Повторяющийся идентификатор логистической зоны")
        entrance_ids = [item.id for item in self.entrances]
        proposal_ids = [item.id for item in self.unloading_proposals]
        if len(entrance_ids) != len(set(entrance_ids)) or len(proposal_ids) != len(set(proposal_ids)):
            raise ValueError("Повторяющийся идентификатор въезда или предложения разгрузки")
        known_entrances = set(entrance_ids)
        if any(item.entrance_id not in known_entrances for item in self.unloading_proposals):
            raise ValueError("Предложение разгрузки ссылается на неизвестный идентификатор въезда")
        if any(item not in set(proposal_ids) for item in self.unloading_selection.selected_proposal_ids):
            raise ValueError("Выбран неизвестный идентификатор предложения разгрузки")
        normalized: list[RestrictedZone] = []
        for index, zone in enumerate(self.restricted_zones, start=1):
            if isinstance(zone, RestrictedZone):
                normalized.append(zone)
            else:
                normalized.append(
                    RestrictedZone(
                        id=f"runtime-legacy-zone-{index}",
                        name=f"Опасная зона {index}",
                        kind=RestrictedZoneKind.FULL_EXCLUSION,
                        polygon=[tuple(point) for point in zone],
                        height_m=0.0,
                        verified=False,
                    )
                )
        self.restricted_zones = normalized


@dataclass
class ProjectInput:
    name: str
    city: str
    year: int
    author: str
    email: str
    pit_bottom_m: float
    parapet_m: float
    site: SiteInput
    loads: list[Load]
    work_points: list[WorkPoint]
    priority: str = "cost"
    hours_per_day: float = 24.0
    utilization: float = 0.7
    protective_screen_possible: bool = False
    commercial_offer_present: bool = False
    commercial_offer_daily_cost: float = 0.0
    source_plan_pdf: str = ""
    source_section_pdf: str = ""
    plan_origin_x_px: float = 0.0
    plan_origin_y_px: float = 0.0
    plan_m_per_pixel: float = 0.0
    plan_render_scale: float = 1.5
    section_origin_x_px: float = 0.0
    section_origin_y_px: float = 0.0
    section_axis_dx: float = 0.0
    section_axis_dy: float = -1.0
    section_m_per_pixel: float = 0.0
    section_render_scale: float = 1.5
    plan_crop_box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    section_crop_box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    plan_background_intensity: float = 0.35
    section_background_intensity: float = 0.35
    floors: int = 1
    tie_ins_possible: bool = True
    tie_length_m: float = 12.0
    tie_angle_deg: float = 60.0
    section_building_contour: list[Point] = field(default_factory=list)
    organization: str = ""
    project_code: str = ""
    project_stage: str = "ППРк"
    checked_by: str = ""
    approved_by: str = ""
    schema_version: int = 6
    restricted_zones_confirmed: bool = False
    loads_verified: bool = False
    route_angle_step_deg: float = 1.0
    route_radius_step_m: float = 0.5
    vertical_clearance_m: float = 3.0
    warning_acceptances: list[WarningAcceptance] = field(default_factory=list)
    pprk_release: PPRKReleaseConfig = field(default_factory=PPRKReleaseConfig)
    workflow_stage: WorkflowStage = WorkflowStage.ARRANGEMENT
    calculation_input_mode: CalculationInputMode | None = None
    standard_area_case: StandardAreaLoadCase = field(default_factory=StandardAreaLoadCase)
    accepted_stage1_sha256: str = ""
    app_version: str = ""
    engine_version: str = ""
    catalog_version: str = ""
    calculated_at: str = ""
    release_id: str = ""

    def __post_init__(self) -> None:
        self.workflow_stage = WorkflowStage(self.workflow_stage)
        if self.calculation_input_mode is None:
            has_legacy_operations = bool(self.work_points) or any(load.active for load in self.loads)
            self.calculation_input_mode = (
                CalculationInputMode.EXPLICIT_OPERATIONS
                if has_legacy_operations
                else CalculationInputMode.STANDARD_AREA
            )
        else:
            self.calculation_input_mode = CalculationInputMode(self.calculation_input_mode)
        if not isinstance(self.standard_area_case, StandardAreaLoadCase):
            self.standard_area_case = StandardAreaLoadCase(**self.standard_area_case)

    def to_dict(self) -> dict[str, Any]:
        result = _plain_value(asdict(self))
        result["warning_acceptances"] = [
            {
                "warning_id": item.warning_id,
                "input_sha256": item.input_sha256,
                **({"comment": item.comment} if item.comment else {}),
            }
            for item in self.warning_acceptances
        ]
        return result


class RouteFailureCode(str, Enum):
    SOURCE_BLOCKED = "SOURCE_BLOCKED"
    DESTINATION_BLOCKED = "DESTINATION_BLOCKED"
    HEIGHT_EXCEEDED = "HEIGHT_EXCEEDED"
    CAPACITY_EXCEEDED = "CAPACITY_EXCEEDED"
    INNER_BYPASS_BLOCKED = "INNER_BYPASS_BLOCKED"
    OUTER_BYPASS_BLOCKED = "OUTER_BYPASS_BLOCKED"
    SITE_BOUNDARY = "SITE_BOUNDARY"
    SECOND_CRANE_CONFLICT = "SECOND_CRANE_CONFLICT"
    NO_PATH = "NO_PATH"
    EXACT_RECHECK_FAILED = "EXACT_RECHECK_FAILED"


@dataclass(frozen=True)
class RouteEndpoint:
    id: str
    point: Point
    level_m: float = 0.0
    kind: str = ""


@dataclass(frozen=True)
class RouteFailure:
    code: RouteFailureCode
    message: str
    zone_id: str = ""
    required_m: float | None = None
    actual_m: float | None = None


@dataclass(frozen=True)
class RouteWaypoint:
    x: float
    y: float
    hook_height_m: float
    movement: str

    @property
    def point(self) -> Point:
        return (self.x, self.y)


@dataclass(frozen=True)
class RouteAlternative:
    kind: str
    accepted: bool
    min_clearance_m: float
    path_length_m: float
    failures: tuple[RouteFailure, ...] = ()


@dataclass(frozen=True)
class LiftRoute:
    operation_id: str
    waypoints: tuple[RouteWaypoint, ...]
    transport_hook_height_m: float
    alternatives: tuple[RouteAlternative, ...]
    input_sha256: str


@dataclass
class RoutePlanResult:
    route: LiftRoute | None
    failures: list[RouteFailure] = field(default_factory=list)


@dataclass(frozen=True)
class LogisticsLeg:
    operation_id: str
    source_kind: str
    source_id: str
    destination_kind: str
    destination_id: str
    source: RouteEndpoint
    destination: RouteEndpoint
    load_index: int


@dataclass
class ChainPlanResult:
    safe: bool
    routes: list[LiftRoute] = field(default_factory=list)
    failures: list[RouteFailure] = field(default_factory=list)
    failed_leg: LogisticsLeg | None = None


class SOZRRestrictionClass(str, Enum):
    PERMANENT = "PERMANENT"
    CONDITIONAL = "CONDITIONAL"


@dataclass(frozen=True)
class SOZRContour:
    zone_id: str
    points: tuple[Point, ...]
    restriction_class: SOZRRestrictionClass
    zone_height_m: float
    condition: str


@dataclass(frozen=True)
class SOZRPoint:
    label: str
    x: float
    y: float
    bearing_deg: float
    radius_m: float
    restriction_class: SOZRRestrictionClass
    zone_id: str
    zone_height_m: float
    condition: str


@dataclass(frozen=True)
class SOZRPlan:
    crane_id: str
    technical_radius_m: float
    permanent_contours: tuple[SOZRContour, ...]
    conditional_contours: tuple[SOZRContour, ...]
    points: tuple[SOZRPoint, ...]
    critical_routes: tuple[LiftRoute, ...]
    algorithm_version: str
    crane_x: float = 0.0
    crane_y: float = 0.0
    admissible_contours: tuple[tuple[Point, ...], ...] = ()


@dataclass(frozen=True)
class CraneConfiguration:
    id: str
    model: str
    priority: int
    jib_length_m: float
    max_capacity_kg: float
    max_free_standing_hook_height_m: float
    capacity_curve: tuple[tuple[float, float], ...]
    source: str


@dataclass
class Placement:
    crane_id: str
    model: str
    x: float
    y: float
    assigned_work_points: list[int]
    max_radius_m: float
    required_hook_height_m: float
    jib_length_m: float = 0.0
    assigned_contour_points: list[int] = field(default_factory=list)
    jib_level_m: float | None = None
    allowed_sector_start_deg: float | None = None
    allowed_sector_end_deg: float | None = None
    tower_exclusion_start_deg: float | None = None
    tower_exclusion_end_deg: float | None = None
    assigned_logistics_zones: list[int] = field(default_factory=list)
    max_free_standing_height_m: float = 0.0
    accepted_crane_height_m: float = 0.0
    tie_in_levels_m: list[float] = field(default_factory=list)
    tie_in_stage_sections: list[int] = field(default_factory=list)
    total_additional_sections: int = 0
    required_tie_length_m: float = 0.0
    tie_geometry_ok: bool = True
    tie_nearest_floors: list[int] = field(default_factory=list)
    radial_limits_m: list[tuple[float, float]] = field(default_factory=list)
    sozr_plan: SOZRPlan | None = None


@dataclass
class JointCranePlan:
    axis_distance_m: float
    working_horizontal_clearance_m: float
    parking_horizontal_clearance_m: float
    vertical_separation_m: float
    higher_crane_index: int
    priority_crane_index: int
    overlap_exists: bool
    overlap_area_m2: float
    overlap_polygon: list[Point] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    jib_structural_height_m: float = 2.0
    tower_protection_radius_m: float = 2.0
    combined_tower_envelope_m: float = 4.0
    schedule_stages: list[str] = field(default_factory=list)
    minimum_vertical_clearance_m: float = 1.0


@dataclass
class ScenarioResult:
    status: str
    placements: list[Placement]
    reasons: list[str]
    warnings: list[str]
    calendar_days: float | None = None
    score: float | None = None
    joint_plan: JointCranePlan | None = None
    estimated_cost: float | None = None
    total_active_lifts: int = 0
    accounted_lifts: int = 0
    crane_work_hours: list[float] = field(default_factory=list)
    selection_audit: list[str] = field(default_factory=list)
    routes: list[LiftRoute] = field(default_factory=list)
    route_failures: list[RouteFailure] = field(default_factory=list)
    # Explicit Stage 1 operation ownership: legacy operation ID -> one-based crane slot.
    operation_assignment_slots: dict[str, int] = field(default_factory=dict)
    # Worst verified relative Q(R) margin among assigned operations.  None
    # means the legacy producer did not preserve the capacity evidence.
    capacity_reserve_ratio: float | None = None
    # Set only by the public Stage 1 boundary after independent verification
    # has allowed release. Optimizer status alone is not release evidence.
    stage1_release_verified: bool = False
    # Stage 1 logistics evidence used to reproduce the selected arrangement.
    unloading_proposal_ids: list[str] = field(default_factory=list)
    operation_source_zone_ids: dict[str, str] = field(default_factory=dict)
    # Transient Stage 2 proposals. They do not participate in Stage 1 status,
    # scoring or the accepted technical fingerprint.
    suggested_logistics_zones: list[LogisticsZone] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _plain_value(asdict(self))
