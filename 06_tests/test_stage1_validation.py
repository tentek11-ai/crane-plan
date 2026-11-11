"""Engineering readiness is independent of PPRk release completeness."""

from copy import deepcopy
from dataclasses import replace
import math

import pytest

from crane_plan.engine.catalog import CapacityPoint, CraneConfigurationV3
from crane_plan.engine.domain import SourceKind, SourceLocator
from crane_plan.models import CraneConfiguration, Load, ProjectInput, SiteInput, WorkPoint


@pytest.fixture
def project():
    return ProjectInput(
        name="Engineering project", city="Moscow", year=2026, author="", email="",
        pit_bottom_m=-3, parapet_m=30,
        site=SiteInput(
            boundary=[(0, 0), (50, 0), (50, 50)],
            building=[(10, 10), (20, 10), (20, 20)],
            unloading_zone=[(1, 1), (5, 1), (5, 5)],
        ),
        loads=[Load("Panel", 1000, 100, 2, 1, 1) for _ in range(3)],
        work_points=[WorkPoint(15, 15, 30, 0)],
        source_plan_pdf="unopened-plan.pdf", plan_m_per_pixel=0.1,
        source_section_pdf="unopened-section.pdf", section_m_per_pixel=0.2,
    )


@pytest.fixture
def catalog():
    return {
        "optimizer": (CraneConfiguration(
            "CFG-1", "Crane", 1, 30, 5000, 40, ((30, 5000),), "Passport p. 1",
        ),),
        "verified": (CraneConfigurationV3(
            "CFG-1", "Maker", "Crane", 1, 30, 40,
            (CapacityPoint(30, 5000),), (30,), (5,),
            SourceLocator(SourceKind.PASSPORT, "passport", "p. 1", sha256="a" * 64),
        ),),
        "digest": "catalog-digest",
        "normative_sources": (
            SourceLocator(SourceKind.NORMATIVE, "rule", "clause 1", sha256="b" * 64),
        ),
    }


def validate(project, catalog):
    # Import at the call boundary so missing production modules fail tests,
    # rather than preventing collection of the readiness cases.
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_validation import validate_stage1_inputs

    return validate_stage1_inputs(project, CatalogBundle(**catalog))


def test_blank_release_metadata_and_default_attachments_do_not_block(project, catalog):
    assert validate(project, catalog) == ()


@pytest.mark.parametrize("kind", ["plan", "section"])
@pytest.mark.parametrize("scale", [0, -0.1, math.nan, math.inf, -math.inf, None, "missing"])
def test_calibration_requires_a_finite_positive_scale(project, catalog, kind, scale):
    setattr(project, f"{kind}_m_per_pixel", scale)
    issues = validate(project, catalog)
    assert [issue.code for issue in issues] == [f"{kind.upper()}_SCALE_MISSING"]
    assert all(issue.severity == "error" and issue.object_ref and issue.message for issue in issues)


@pytest.mark.parametrize("kind", ["plan", "section"])
@pytest.mark.parametrize("source", ["", " \t", None])
def test_calibration_requires_source_identity(project, catalog, kind, source):
    setattr(project, f"source_{kind}_pdf", source)
    assert [issue.code for issue in validate(project, catalog)] == [f"{kind.upper()}_SCALE_MISSING"]


@pytest.mark.parametrize("attribute,code", [
    ("boundary", "SITE_BOUNDARY_MISSING"),
    ("building", "BUILDING_CONTOUR_MISSING"),
    ("unloading_zone", "UNLOAD_ZONE_MISSING"),
])
@pytest.mark.parametrize("points", [[], [(0, 0)], [(0, 0), (1, 1)]])
def test_geometry_needs_three_points(project, catalog, attribute, code, points):
    setattr(project.site, attribute, points)
    assert [issue.code for issue in validate(project, catalog)] == [code]


@pytest.mark.parametrize("height", [None, "", "30", math.nan, math.inf, -math.inf])
def test_delivery_height_must_be_present_and_numeric(project, catalog, height):
    project.work_points[0].level_m = height
    issues = validate(project, catalog)
    assert [(issue.code, issue.object_ref) for issue in issues] == [
        ("POINT_HEIGHT_MISSING", "work_points[0].level_m"),
    ]


@pytest.mark.parametrize("height", [0, -3.5])
def test_zero_and_below_ground_delivery_heights_are_valid(project, catalog, height):
    project.work_points[0].level_m = height
    assert validate(project, catalog) == ()


def test_third_assigned_load_is_checked(project, catalog):
    project.work_points[0].critical_load_indices = [0, 1, 99]
    issues = validate(project, catalog)
    assert [(issue.code, issue.object_ref) for issue in issues] == [
        ("LOAD_INDEX_INVALID", "work_points[0].loads[99]"),
    ]


def test_all_invalid_load_indices_are_named_at_each_point(project, catalog):
    project.work_points[0].critical_load_indices = [-1, 99, 2, 100]
    project.work_points.append(WorkPoint(16, 16, 20, 99))
    issues = validate(project, catalog)
    assert [(issue.code, issue.object_ref) for issue in issues] == [
        ("LOAD_INDEX_INVALID", "work_points[0].loads[-1]"),
        ("LOAD_INDEX_INVALID", "work_points[0].loads[100]"),
        ("LOAD_INDEX_INVALID", "work_points[0].loads[99]"),
        ("LOAD_INDEX_INVALID", "work_points[1].loads[99]"),
    ]


@pytest.mark.parametrize("index", [None, "0", 0.5, True])
def test_nonnumeric_or_noninteger_assignments_are_invalid(project, catalog, index):
    project.work_points[0].load_index = index
    assert [issue.code for issue in validate(project, catalog)] == ["LOAD_INDEX_INVALID"]


def test_explicit_assignments_override_an_invalid_legacy_index(project, catalog):
    project.work_points[0].load_index = 99
    project.work_points[0].critical_load_indices = [0, 1, 2]
    assert validate(project, catalog) == ()


def test_inactive_assigned_load_blocks_even_with_an_active_assignment(project, catalog):
    project.work_points[0].critical_load_indices = [0, 1, 2]
    project.loads[2].active = False
    assert [(issue.code, issue.object_ref) for issue in validate(project, catalog)] == [
        ("POINT_LOAD_MISSING", "work_points[0].loads[2]"),
    ]
    assert validate(project, catalog)[0].message == (
        "Точке подачи назначен груз, который не включён в проект. "
        "Включите груз или переназначьте точку подачи."
    )


def test_inactive_unassigned_catalogue_rows_do_not_block(project, catalog):
    project.loads[2].active = False
    assert validate(project, catalog) == ()


def test_no_delivery_points_blocks(project, catalog):
    project.work_points = []
    assert [issue.code for issue in validate(project, catalog)] == ["POINT_LOAD_MISSING"]


def test_empty_load_catalogue_reports_the_assigned_index(project, catalog):
    project.loads = []
    assert [(issue.code, issue.object_ref) for issue in validate(project, catalog)] == [
        ("LOAD_INDEX_INVALID", "work_points[0].loads[0]"),
    ]


@pytest.mark.parametrize("side", ["optimizer", "verified"])
def test_catalogue_requires_both_sides(project, catalog, side):
    catalog[side] = ()
    issues = validate(project, catalog)
    assert issues and {issue.code for issue in issues} == {"CRANE_SOURCE_UNVERIFIED"}


def test_empty_catalogue_cannot_pass(project, catalog):
    catalog.update(optimizer=(), verified=())
    assert {issue.code for issue in validate(project, catalog)} == {"CRANE_SOURCE_UNVERIFIED"}


@pytest.mark.parametrize("side", ["optimizer", "verified"])
def test_catalogue_ids_must_map_one_to_one(project, catalog, side):
    catalog[side] += catalog[side]
    assert {issue.code for issue in validate(project, catalog)} == {"CRANE_SOURCE_UNVERIFIED"}


@pytest.mark.parametrize("blank_id", ["", "   "])
@pytest.mark.parametrize("sides", [("optimizer",), ("verified",), ("optimizer", "verified")])
def test_catalogue_configuration_ids_must_be_nonblank(project, catalog, blank_id, sides):
    for side in sides:
        catalog[side] = (replace(catalog[side][0], id=blank_id),)
    id_issues = [issue for issue in validate(project, catalog) if issue.object_ref.endswith("[0].id")]
    assert [(issue.code, issue.object_ref) for issue in id_issues] == [
        ("CRANE_SOURCE_UNVERIFIED", f"catalog.{side}[0].id") for side in sides
    ]


def test_catalogue_id_sets_must_match(project, catalog):
    catalog["verified"] = (replace(catalog["verified"][0], id="other"),)
    assert {issue.code for issue in validate(project, catalog)} == {"CRANE_SOURCE_UNVERIFIED"}


@pytest.mark.parametrize("field", ["digest", "legacy_source"])
@pytest.mark.parametrize("blank", ["", " \t", None])
def test_catalogue_requires_digest_and_legacy_source(project, catalog, field, blank):
    if field == "digest":
        catalog["digest"] = blank
    else:
        catalog["optimizer"] = (replace(catalog["optimizer"][0], source=blank),)
    assert {issue.code for issue in validate(project, catalog)} == {"CRANE_SOURCE_UNVERIFIED"}


@pytest.mark.parametrize("source_type,code,kind", [
    ("verified", "CRANE_SOURCE_UNVERIFIED", SourceKind.PROJECT),
    ("normative_sources", "RULE_SOURCE_UNVERIFIED", SourceKind.PASSPORT),
])
@pytest.mark.parametrize("field,value", [
    ("kind", None), ("document_id", ""), ("locator", " \t"), ("sha256", ""),
])
def test_every_source_requires_kind_and_complete_evidence(
    project, catalog, source_type, code, kind, field, value,
):
    if source_type == "verified":
        record = catalog[source_type][0]
        source = record.source
    else:
        source = catalog[source_type][0]
    source = replace(source, **{field: kind if field == "kind" else value})
    # Keep the first source valid, proving every record/source is checked.
    if source_type == "verified":
        catalog["optimizer"] += (replace(catalog["optimizer"][0], id="CFG-2"),)
        catalog[source_type] += (replace(record, id="CFG-2", source=source),)
    else:
        catalog[source_type] += (source,)
    issues = validate(project, catalog)
    assert len(issues) == 1 and issues[0].code == code


def test_normative_sources_are_required_by_default(project, catalog):
    del catalog["normative_sources"]
    assert [issue.code for issue in validate(project, catalog)] == ["RULE_SOURCE_UNVERIFIED"]


def test_all_readiness_issues_are_returned_in_deterministic_order(project, catalog):
    project.source_plan_pdf = ""
    project.section_m_per_pixel = 0
    project.site.boundary = []
    project.site.building = []
    project.site.unloading_zone = []
    project.work_points[0].level_m = None
    project.work_points[0].critical_load_indices = [99, -1]
    catalog["digest"] = ""
    catalog["normative_sources"] = ()
    issues = validate(project, catalog)
    assert {issue.code for issue in issues} == {
        "PLAN_SCALE_MISSING", "SECTION_SCALE_MISSING", "SITE_BOUNDARY_MISSING",
        "BUILDING_CONTOUR_MISSING", "UNLOAD_ZONE_MISSING", "POINT_HEIGHT_MISSING",
        "LOAD_INDEX_INVALID", "CRANE_SOURCE_UNVERIFIED", "RULE_SOURCE_UNVERIFIED",
    }
    keys = [(issue.object_ref or "", issue.code, issue.message) for issue in issues]
    assert keys == sorted(keys)
    assert validate(project, catalog) == issues
    assert isinstance(issues, tuple)


def test_validation_is_offline_and_does_not_mutate_inputs(project, catalog, monkeypatch):
    from pathlib import Path
    import socket

    # Load the public boundary before prohibiting external IO.
    from crane_plan.calculation_models import CatalogBundle
    from crane_plan.stage1_validation import validate_stage1_inputs

    bundle = CatalogBundle(**catalog)
    before = deepcopy((project, bundle))

    def unexpected_io(*args, **kwargs):
        pytest.fail("Readiness validation attempted external IO")

    monkeypatch.setattr("builtins.open", unexpected_io)
    for method in ("open", "read_bytes", "read_text", "exists", "is_file"):
        monkeypatch.setattr(Path, method, unexpected_io)
    monkeypatch.setattr(socket, "socket", unexpected_io)
    assert validate_stage1_inputs(project, bundle) == ()
    assert (project, bundle) == before
