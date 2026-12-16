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
    catalog_mode: Literal["commercial", "research"] = "commercial"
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
class Stage1Readiness:
    geometry_ok: bool
    capacity_ok: bool
    routes_ok: bool
    evidence_ok: bool

    @property
    def technical_feasible(self) -> bool:
        return self.geometry_ok and self.capacity_ok and self.routes_ok


@dataclass(frozen=True)
class SearchOutcome:
    status: SearchStatus
    candidates: tuple[ScenarioResult, ...]
    checked: int
    elapsed_s: float
    issues: tuple[Stage1Issue, ...] = ()


@dataclass(frozen=True)
class VariantMetrics:
    priority: Literal["balanced", "speed", "cost"]
    weights: tuple[float, float, float]
    raw: dict[str, float]
    normalized: dict[str, float]
    weighted: dict[str, float]
    total_score: float
    commercial_cost_available: bool
    cost_basis: Literal["commercial_cost", "organizational_complexity"]
    cost_note: str


@dataclass(frozen=True)
class RankedVariant:
    candidate_id: str
    candidate: ScenarioResult
    metrics: VariantMetrics
    rank: int
    selection_explanation: str = ""


@dataclass(frozen=True)
class SheetArtifact:
    logical_role: str
    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class CalculationPackage:
    schema_version: int
    input_snapshot: dict[str, object]
    input_sha256: str
    ranked_variants: tuple[dict[str, object], ...]
    selected_id: str
    checks: tuple[dict[str, object], ...]
    algorithm_version: str
    catalog_digest: str
    canonical_sha256: str
    sheets: tuple[SheetArtifact, ...]
    sheet_manifest_sha256: str
    # Envelope data is deliberately outside the canonical calculation hash.
    envelope: dict[str, str]
