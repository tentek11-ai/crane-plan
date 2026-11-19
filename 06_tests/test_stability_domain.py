from __future__ import annotations

from dataclasses import FrozenInstanceError
import json
import math

import pytest

from crane_plan.stability.domain import (
    AnalysisStatus,
    GuaranteeLevel,
    StabilityParameter,
    StabilitySettings,
    StabilitySourceKind,
    StabilityTolerance,
)


def tolerance(parameter=StabilityParameter.LOAD_MASS, **changes):
    values = {
        "parameter": parameter,
        "value": 150.0,
        "unit": "kg",
        "source_kind": StabilitySourceKind.PROJECT_DOCUMENT,
        "source_note": "Ведомость нагрузок, лист 2",
    }
    values.update(changes)
    return StabilityTolerance(**values)


@pytest.mark.parametrize("value", [0.0, -1.0, math.inf, math.nan])
def test_enabled_tolerance_requires_finite_positive_value(value):
    with pytest.raises(ValueError):
        tolerance(value=value)


@pytest.mark.parametrize(
    ("field", "value"),
    [("unit", ""), ("source_note", "  "), ("source_kind", "")],
)
def test_enabled_tolerance_requires_unit_source_and_note(field, value):
    with pytest.raises((ValueError, TypeError)):
        tolerance(**{field: value})


def test_disabled_tolerance_may_be_a_placeholder_but_remains_immutable():
    item = StabilityTolerance(
        StabilityParameter.AXIS_POSITION, 0.0, "", StabilitySourceKind.OTHER, "", False,
    )
    assert not item.enabled
    with pytest.raises(FrozenInstanceError):
        item.value = 10.0


def test_settings_reject_duplicate_parameters_and_invalid_search_limits():
    item = tolerance()
    with pytest.raises(ValueError, match="повтор"):
        StabilitySettings((item, item))
    with pytest.raises(ValueError):
        StabilitySettings((item,), alpha_tolerance=0.0)
    with pytest.raises(ValueError):
        StabilitySettings((item,), alpha_max=0.005, alpha_tolerance=0.01)
    with pytest.raises(ValueError):
        StabilitySettings((item,), max_iterations=0)
    with pytest.raises(ValueError):
        StabilitySettings((item,), axis_direction_count=7)


def test_canonical_settings_serialization_is_stable_and_parameter_ordered():
    settings = StabilitySettings((
        tolerance(StabilityParameter.RIGGING_MASS, value=25.0),
        tolerance(StabilityParameter.AXIS_POSITION, value=0.4, unit="m"),
    ))
    first = json.dumps(settings.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    second = json.dumps(settings.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert first == second
    assert [item["parameter"] for item in settings.to_dict()["tolerances"]] == [
        StabilityParameter.AXIS_POSITION.value,
        StabilityParameter.RIGGING_MASS.value,
    ]
    assert AnalysisStatus.COMPLETE.value == "COMPLETE"
    assert GuaranteeLevel.SCENARIO_EVALUATED.value == "SCENARIO_EVALUATED"

