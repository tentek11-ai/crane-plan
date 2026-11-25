"""Safe Russian presentation of internal diagnostics and exceptions."""

from __future__ import annotations

import re


_DIAGNOSTICS = {
    "SEARCH_REACH": (
        "Стрела проверенных кранов не обеспечивает требуемый охват. "
        "Проверьте границы установки, точки подачи и доступные длины стрел."
    ),
    "SEARCH_CAPACITY": (
        "Грузоподъёмности проверенных конфигураций недостаточно. "
        "Проверьте массу грузов, оснастку и паспортные характеристики кранов."
    ),
    "SEARCH_HEIGHT": (
        "Проверенные конфигурации не обеспечивают требуемую высоту подъёма. "
        "Проверьте высотную привязку и допустимые схемы крепления крана."
    ),
    "SEARCH_ROUTE": (
        "Не удалось подтвердить безопасный маршрут подачи груза. "
        "Проверьте препятствия, запретные зоны и точки подачи."
    ),
    "SEARCH_GEOMETRY": (
        "Проверенные положения кранов не удовлетворяют геометрическим ограничениям. "
        "Проверьте границу площадки, контур здания и расстояния установки."
    ),
    "SEARCH_ASSIGNMENT": (
        "Не удалось допустимо распределить операции между кранами. "
        "Проверьте точки подачи и назначения грузов."
    ),
    "SEARCH_REJECTED": (
        "Проверка одно- и двухкрановых схем завершена; допустимый вариант не найден. "
        "Скорректируйте границы, ограничения или доступные конфигурации кранов."
    ),
    "POINT_LOAD_MISSING": (
        "Добавьте точку подачи и назначьте ей активный груз. Если точка уже "
        "существует, включите назначенный груз или переназначьте точку подачи."
    ),
}

_TECHNICAL_TOKEN = re.compile(
    r"(?:\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b|checks?\[|"
    r"\b(?:measured_value|object_ref|candidate)\b|"
    r"\b(?:project|site|scenario|verification)\.[A-Za-z_])",
    re.IGNORECASE,
)
_CYRILLIC = re.compile(r"[А-Яа-яЁё]")

_MODE_LABELS = {
    "site": "Граница площадки",
    "building": "Контур здания",
    "restricted": "Опасная зона",
    "entrance": "Точка въезда",
    "unloading": "Зона разгрузки",
    "storage": "Зона складирования",
    "zone_edit": "Редактирование логистических зон",
    "calibration": "Настройка масштаба",
    "workpoint": "Точка подачи",
}


def _safe_fallback(text: str) -> str:
    normalized = " ".join(str(text or "").split())
    if normalized and _CYRILLIC.search(normalized) and not _TECHNICAL_TOKEN.search(normalized):
        return normalized
    return "Проверка не выполнена. Проверьте исходные данные и повторите действие."


def public_diagnostic(code: str, fallback: str = "") -> str:
    """Return an actionable Russian message without exposing protocol tokens."""
    normalized_code = str(code or "").strip().upper()
    normalized_fallback = " ".join(str(fallback or "").split())
    if (
        normalized_code == "POINT_LOAD_MISSING"
        or normalized_code.startswith("POINT_LOAD_MISSING:")
    ) and (
        normalized_fallback
        and _CYRILLIC.search(normalized_fallback)
        and not _TECHNICAL_TOKEN.search(normalized_fallback)
    ):
        return normalized_fallback
    if normalized_code in _DIAGNOSTICS:
        return _DIAGNOSTICS[normalized_code]
    for prefix, message in _DIAGNOSTICS.items():
        if normalized_code.startswith(prefix + ":"):
            return message
    return _safe_fallback(fallback)


def public_exception_message(exc: Exception, action: str) -> str:
    """Present an exception safely while keeping its raw value out of the dialog."""
    action = " ".join(str(action or "выполнить действие").split())
    detail = _safe_fallback(str(exc))
    return f"Не удалось {action}.\n{detail}"


def technical_exception_details(exc: Exception) -> str:
    """Retain the exact exception for an explicit technical-details view."""
    return f"{type(exc).__name__}: {exc}"


def mode_label(value: object) -> str:
    """Return a Russian UI label while keeping internal mode keys unchanged."""
    return _MODE_LABELS.get(str(value), "Режим не выбран")
