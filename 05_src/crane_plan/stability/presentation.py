"""Russian presentation helpers for optional stability-analysis inputs."""

from __future__ import annotations

from .domain import StabilitySourceKind


_SOURCE_LABELS = {
    StabilitySourceKind.PROJECT_DOCUMENT: "Проектная документация",
    StabilitySourceKind.MEASUREMENT: "Измерение",
    StabilitySourceKind.CALIBRATION: "Калибровка",
    StabilitySourceKind.EXPERT_JUDGMENT: "Экспертная оценка",
    StabilitySourceKind.OTHER: "Другой источник",
}


def stability_source_label(kind: StabilitySourceKind | str) -> str:
    """Return the user-facing Russian label without changing stored enum values."""

    return _SOURCE_LABELS[StabilitySourceKind(kind)]


def stability_source_from_label(label: str) -> StabilitySourceKind:
    """Convert a Russian label or a legacy raw enum value to the domain enum."""

    normalized = str(label).strip()
    for kind, user_label in _SOURCE_LABELS.items():
        if normalized == user_label:
            return kind
    try:
        return StabilitySourceKind(normalized)
    except ValueError as exc:
        raise ValueError("Выберите источник исходных данных") from exc

