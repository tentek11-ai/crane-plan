"""Versioned, auditable calculation engine for CranePlan."""

from .catalog import (
    CapacityPoint,
    CatalogIssue,
    CraneConfigurationV3,
    conservative_capacity_kg,
    load_catalog_v3,
    validate_capacity_curve,
)
from .domain import (
    ConstructionStage,
    InputIssue,
    LiftEndpoint,
    LiftingOperation,
    LoadSpec,
    Point2D,
    ProjectV3,
    SiteGeometry,
    SourceKind,
    SourceLocator,
    validate_project,
)
from .operations import (
    OperationBuildError,
    OperationRequest,
    build_operations,
    load_standard_loads,
    validate_operations,
)

__all__ = [
    "CapacityPoint",
    "CatalogIssue",
    "ConstructionStage",
    "CraneConfigurationV3",
    "InputIssue",
    "LiftEndpoint",
    "LiftingOperation",
    "LoadSpec",
    "OperationBuildError",
    "OperationRequest",
    "Point2D",
    "ProjectV3",
    "SiteGeometry",
    "SourceKind",
    "SourceLocator",
    "build_operations",
    "conservative_capacity_kg",
    "load_catalog_v3",
    "load_standard_loads",
    "validate_capacity_curve",
    "validate_operations",
    "validate_project",
]
