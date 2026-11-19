"""Immutable contracts for optional technical-stability analysis."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import math

from ..models import ProjectInput, ScenarioResult


class StabilityParameter(str, Enum):
    AXIS_POSITION = "AXIS_POSITION"
    LOAD_MASS = "LOAD_MASS"
    RIGGING_MASS = "RIGGING_MASS"
    PLAN_SCALE = "PLAN_SCALE"
    VERTICAL_INPUTS = "VERTICAL_INPUTS"
    SITE_BOUNDARY = "SITE_BOUNDARY"
    BUILDING_CONTOUR = "BUILDING_CONTOUR"
    RESTRICTED_ZONES = "RESTRICTED_ZONES"
    PAIR_RELATIVE_POSITION = "PAIR_RELATIVE_POSITION"
    PAIR_VERTICAL_SEPARATION = "PAIR_VERTICAL_SEPARATION"


class StabilitySourceKind(str, Enum):
    PROJECT_DOCUMENT = "PROJECT_DOCUMENT"
    MEASUREMENT = "MEASUREMENT"
    CALIBRATION = "CALIBRATION"
    EXPERT_JUDGMENT = "EXPERT_JUDGMENT"
    OTHER = "OTHER"


class GuaranteeLevel(str, Enum):
    CONSERVATIVE_INTERVAL = "CONSERVATIVE_INTERVAL"
    SCENARIO_EVALUATED = "SCENARIO_EVALUATED"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class AnalysisStatus(str, Enum):
    COMPLETE = "COMPLETE"
    BLOCKED = "BLOCKED"
    INDETERMINATE = "INDETERMINATE"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class StabilityTolerance:
    parameter: StabilityParameter
    value: float
    unit: str
    source_kind: StabilitySourceKind
    source_note: str
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameter", StabilityParameter(self.parameter))
        object.__setattr__(self, "source_kind", StabilitySourceKind(self.source_kind))
        object.__setattr__(self, "value", float(self.value))
        object.__setattr__(self, "unit", str(self.unit).strip())
        object.__setattr__(self, "source_note", str(self.source_note).strip())
        if self.enabled:
            if not math.isfinite(self.value) or self.value <= 0:
                raise ValueError("Активный диапазон должен быть положительным конечным числом")
            if not self.unit:
                raise ValueError("Для активного диапазона требуется единица измерения")
            if not self.source_note:
                raise ValueError("Для активного диапазона требуется пояснение или ссылка на источник")

    def to_dict(self) -> dict[str, object]:
        return _plain(asdict(self))


@dataclass(frozen=True)
class StabilitySettings:
    tolerances: tuple[StabilityTolerance, ...]
    alpha_max: float = 2.0
    alpha_tolerance: float = 0.01
    max_iterations: int = 24
    axis_direction_count: int = 8

    def __post_init__(self) -> None:
        items = tuple(
            item if isinstance(item, StabilityTolerance) else StabilityTolerance(**item)
            for item in self.tolerances
        )
        items = tuple(sorted(items, key=lambda item: list(StabilityParameter).index(item.parameter)))
        object.__setattr__(self, "tolerances", items)
        object.__setattr__(self, "alpha_max", float(self.alpha_max))
        object.__setattr__(self, "alpha_tolerance", float(self.alpha_tolerance))
        if len({item.parameter for item in items}) != len(items):
            raise ValueError("Параметры устойчивости не должны повторяться")
        if not math.isfinite(self.alpha_tolerance) or self.alpha_tolerance <= 0:
            raise ValueError("Точность alpha должна быть положительной")
        if not math.isfinite(self.alpha_max) or self.alpha_max <= self.alpha_tolerance:
            raise ValueError("Максимум alpha должен быть больше точности")
        if type(self.max_iterations) is not int or self.max_iterations < 1:
            raise ValueError("Число итераций должно быть положительным целым")
        if self.axis_direction_count != 8:
            raise ValueError("Первая версия проверяет ровно восемь направлений")

    @property
    def active_tolerances(self) -> tuple[StabilityTolerance, ...]:
        return tuple(item for item in self.tolerances if item.enabled)

    def to_dict(self) -> dict[str, object]:
        return {
            "tolerances": [item.to_dict() for item in self.tolerances],
            "alpha_max": self.alpha_max,
            "alpha_tolerance": self.alpha_tolerance,
            "max_iterations": self.max_iterations,
            "axis_direction_count": self.axis_direction_count,
        }


@dataclass(frozen=True)
class StabilityLimit:
    parameter: StabilityParameter
    last_pass_alpha: float | None
    first_fail_alpha: float | None
    accuracy_alpha: float | None
    absolute_last_pass: float | None
    absolute_first_fail: float | None
    unit: str
    lower_bound_only: bool
    critical_code: str
    critical_operation_id: str
    critical_crane_id: str
    measured_value: float | None
    limit_value: float | None
    evaluation_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameter", StabilityParameter(self.parameter))

    def to_dict(self) -> dict[str, object]:
        return _plain(asdict(self))


@dataclass(frozen=True)
class VariantStabilityResult:
    variant_id: str
    status: AnalysisStatus
    guarantee_level: GuaranteeLevel
    joint_limit: StabilityLimit | None
    individual_limits: tuple[StabilityLimit, ...]
    messages: tuple[str, ...]
    input_sha256: str
    result_sha256: str
    algorithm_version: str = "STABILITY-1.0"

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", AnalysisStatus(self.status))
        object.__setattr__(self, "guarantee_level", GuaranteeLevel(self.guarantee_level))
        object.__setattr__(self, "individual_limits", tuple(self.individual_limits))
        object.__setattr__(self, "messages", tuple(self.messages))

    def to_dict(self) -> dict[str, object]:
        return _plain(asdict(self))


@dataclass(frozen=True)
class PerturbedCase:
    project: ProjectInput
    scenario: ScenarioResult
    parameter: StabilityParameter
    alpha: float
    direction_id: str
    guarantee_level: GuaranteeLevel
    issue_code: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "parameter", StabilityParameter(self.parameter))
        object.__setattr__(self, "guarantee_level", GuaranteeLevel(self.guarantee_level))

