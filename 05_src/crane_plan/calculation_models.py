"""GUI-free contracts for the Stage 1 calculation boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .engine.catalog import CraneConfigurationV3
from .engine.domain import SourceLocator
from .models import CraneConfiguration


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
