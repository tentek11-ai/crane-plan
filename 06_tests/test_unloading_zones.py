import pytest

from crane_plan.models import ProjectInput, SiteInput, UnloadingMode, UnloadingZoneSelection
from crane_plan.project_io import load_project, save_project
from crane_plan.unloading_zones import (
    DEFAULT_VEHICLE_PROFILES,
    adjust_proposal,
    generate_unloading_proposals,
    proposal_contains_vehicle,
    resolve_unloading_sources,
    snap_entrance_to_boundary,
)


def test_default_profiles_have_fixed_order_and_dimensions():
    assert [(p.id, p.working_length_m, p.working_width_m) for p in DEFAULT_VEHICLE_PROFILES] == [
        ("A20", 22.0, 7.0),
        ("A16", 19.0, 7.0),
        ("RIGID", 14.0, 6.0),
    ]


def test_snap_at_vertex_uses_lowest_stable_segment_index():
    boundary = [(0, 0), (30, 0), (30, 30), (0, 30)]

    snapped = snap_entrance_to_boundary((30, 0), boundary, "ENT-1")

    assert snapped.boundary_segment_index == 0
    assert snapped.point == pytest.approx((30, 0))


def test_snap_rejects_empty_or_degenerate_boundary():
    with pytest.raises(ValueError, match="границ"):
        snap_entrance_to_boundary((0, 0), [], "ENT-1")


def test_generation_is_deterministic_inside_site_and_contains_vehicle():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")

    first = generate_unloading_proposals(site, entrance)
    second = generate_unloading_proposals(site, entrance)

    assert first == second
    assert first.proposals
    assert len(first.proposals) <= 90
    assert all(proposal_contains_vehicle(item) for item in first.proposals)


def test_manual_polygon_remains_authoritative_even_when_entrance_exists():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_zone=[(5, 5), (15, 5), (15, 12), (5, 12)],
        entrances=[snap_entrance_to_boundary((20, 0), [(0, 0), (60, 0), (60, 50), (0, 50)], "ENT-1")],
        unloading_mode=UnloadingMode.MANUAL,
    )
    project = ProjectInput("", "", 2026, "", "", 0, 10, site, [], [])

    proposal, = resolve_unloading_sources(project)

    assert proposal.working_polygon == site.unloading_zone
    assert proposal.origin.value == "MANUAL_LEGACY"


def test_resize_below_vehicle_footprint_is_atomic():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")
    proposal = generate_unloading_proposals(site, entrance).proposals[0]
    original = proposal.to_dict() if hasattr(proposal, "to_dict") else repr(proposal)

    with pytest.raises(ValueError, match="автомобил"):
        adjust_proposal(proposal, [(10, 10), (11, 10), (11, 11), (10, 11)], 0.0)

    assert (proposal.to_dict() if hasattr(proposal, "to_dict") else repr(proposal)) == original


def test_valid_move_rotate_resize_marks_user_adjusted():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")
    proposal = generate_unloading_proposals(site, entrance).proposals[0]

    adjusted = adjust_proposal(
        proposal,
        [(2, 10), (30, 10), (30, 20), (2, 20)],
        0.0,
    )

    assert adjusted.origin.value == "USER_ADJUSTED"
    assert proposal_contains_vehicle(adjusted)
    assert proposal.origin.value == "GENERATED"


def test_displayed_proposal_does_not_constrain_search_without_explicit_acceptance():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")
    proposals = list(generate_unloading_proposals(site, entrance).proposals[:3])
    site.entrances = [entrance]
    site.unloading_proposals = proposals
    site.unloading_selection = UnloadingZoneSelection([proposals[0].id], accepted=False)
    project = ProjectInput("", "", 2026, "", "", 0, 10, site, [], [])

    assert resolve_unloading_sources(project) == tuple(proposals)

    site.unloading_selection.accepted = True
    assert resolve_unloading_sources(project) == (proposals[0],)


def test_adjustment_rejects_building_overlap_and_rebuilds_access_corridor():
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")
    proposal = generate_unloading_proposals(site, entrance).proposals[0]

    with pytest.raises(ValueError, match="здани|доступ|разгруз",):
        adjust_proposal(
            proposal,
            [(35, 20), (50, 20), (50, 27), (35, 27)],
            0.0,
            site=site,
            entrance=entrance,
        )

    moved = adjust_proposal(
        proposal,
        [(2, 10), (30, 10), (30, 20), (2, 20)],
        0.0,
        site=site,
        entrance=entrance,
    )
    assert moved.access_corridor != proposal.access_corridor


def test_selected_proposal_id_and_geometry_survive_save_and_reopen(tmp_path):
    site = SiteInput(
        [(0, 0), (60, 0), (60, 50), (0, 50)],
        [(35, 20), (50, 20), (50, 35), (35, 35)],
        unloading_mode=UnloadingMode.AUTOMATIC,
    )
    entrance = snap_entrance_to_boundary((15, 0), site.boundary, "ENT-1")
    proposal = generate_unloading_proposals(site, entrance).proposals[0]
    site.entrances = [entrance]
    site.unloading_proposals = [proposal]
    site.unloading_zone = list(proposal.working_polygon)
    site.unloading_selection = UnloadingZoneSelection([proposal.id], accepted=True)
    project = ProjectInput("", "", 2026, "", "", 0, 10, site, [], [])

    path = save_project(tmp_path, project)
    restored = load_project(path)

    assert restored.site.unloading_selection.selected_proposal_ids == [proposal.id]
    assert restored.site.unloading_proposals[0].id == proposal.id
    assert restored.site.unloading_proposals[0].working_polygon == proposal.working_polygon
