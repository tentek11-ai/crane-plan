"""Расчётное ядро Crane Plan."""

from .release_identity import APP_VERSION as __version__

from .normative import (
    NormativeInputError,
    danger_zone_offset_from_outer_edge,
    fall_distance,
    required_hook_height,
    validate_joint_crane_clearances,
)

__all__ = [
    "__version__",
    "NormativeInputError",
    "danger_zone_offset_from_outer_edge",
    "fall_distance",
    "required_hook_height",
    "validate_joint_crane_clearances",
]
