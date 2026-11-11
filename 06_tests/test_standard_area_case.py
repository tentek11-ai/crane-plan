import math

import pytest

from crane_plan.models import (
    AreaCoverageRequirement,
    CalculationInputMode,
    Load,
    ProjectInput,
    SiteInput,
    StandardAreaLoadCase,
    WorkflowStage,
)


def test_monolithic_default_drives_the_approved_hook_load_and_allowance():
    case = StandardAreaLoadCase()

    assert case.load_kg == 1600.0
    assert case.rigging_kg == 200.0
    assert case.total_kg == 1800.0
    assert case.clearance_m == 2.3
    assert case.element_height_m == 3.0
    assert case.rigging_height_m == 1.5
    assert case.hook_allowance_m == 6.8
    assert case.version == "MONOLITHIC-1800-V1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("load_kg", -1.0),
        ("rigging_kg", -1.0),
        ("clearance_m", -1.0),
        ("element_height_m", -1.0),
        ("rigging_height_m", -1.0),
        ("load_kg", math.inf),
    ],
)
def test_standard_case_rejects_negative_or_nonfinite_engineering_values(field, value):
    values = {field: value}

    with pytest.raises(ValueError, match="стандартного расчётного случая"):
        StandardAreaLoadCase(**values)


def test_workflow_and_input_modes_have_stable_serialized_values():
    assert WorkflowStage.ARRANGEMENT.value == "ARRANGEMENT"
    assert WorkflowStage.PPRK.value == "PPRK"
    assert CalculationInputMode.STANDARD_AREA.value == "STANDARD_AREA"
    assert CalculationInputMode.EXPLICIT_OPERATIONS.value == "EXPLICIT_OPERATIONS"


def test_new_empty_project_starts_in_standard_arrangement_mode():
    project = ProjectInput("", "", 2026, "", "", 0, 0, SiteInput([], []), [], [])

    assert project.workflow_stage is WorkflowStage.ARRANGEMENT
    assert project.calculation_input_mode is CalculationInputMode.STANDARD_AREA
    assert project.standard_area_case.enabled is True


def test_direct_project_with_active_legacy_operations_keeps_explicit_mode():
    project = ProjectInput(
        "Legacy",
        "Moscow",
        2026,
        "",
        "",
        0,
        10,
        SiteInput([], []),
        [Load("Load", 1000, 100, 1, 1, 1)],
        [],
    )

    assert project.calculation_input_mode is CalculationInputMode.EXPLICIT_OPERATIONS


@pytest.mark.parametrize(
    "polygon",
    [
        ((0.0, 0.0), (1.0, 0.0), (2.0, 0.0)),
        ((0.0, 0.0), (2.0, 2.0), (0.0, 2.0), (2.0, 0.0)),
    ],
)
def test_area_requirement_rejects_degenerate_or_self_intersecting_polygon(polygon):
    with pytest.raises(ValueError, match="Контур покрытия"):
        AreaCoverageRequirement("building", polygon, 36.8, 1800.0, "MONOLITHIC-1800-V1")
