"""GUI-free contracts for the Stage 1 calculation boundary."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from .engine.catalog import CraneConfigurationV3
from .engine.domain import SourceLocator
from .models import CraneConfiguration
from .models import ScenarioResult


@dataclass(frozen=True)
class Stage1Issue:
    code: str
    message: str
    object_ref: str | None
    severity: Literal["error", "warning"] = "error"


@dataclass(frozen=True)
class CatalogBundle:
    optimizer: tuple[CraneConfiguration, ...]
    verified: tuple[CraneConfigurationV3, ...]
    digest: str
    normative_sources: tuple[SourceLocator, ...] = ()


@dataclass(frozen=True)
class CalculationSettings:
    grid_step_m: float = 1.0
    local_step_m: float = 0.25
    jib_step_m: float = 5.0
    time_limit_s: float = 120.0
    seed: int = 0
    priority: Literal["balanced", "speed", "cost"] = "balanced"
    # Entries are zero-based point/load indices and a one-based crane slot.
    fixed_assignments: tuple[tuple[int, int, int], ...] = ()


@dataclass(frozen=True)
class SearchProgress:
    phase: str
    checked: int
    feasible: int
    elapsed_s: float


class SearchStatus(str, Enum):
    COMPLETE = "COMPLETE"
    TIME_LIMITED = "TIME_LIMITED"
    CANCELLED = "CANCELLED"
    NO_FEASIBLE = "NO_FEASIBLE"


@dataclass(frozen=True)
class SearchOutcome:
    status: SearchStatus
    candidates: tuple[ScenarioResult, ...]
    checked: int
    elapsed_s: float
