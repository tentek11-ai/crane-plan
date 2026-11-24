from __future__ import annotations

from crane_plan.models import (
    ProposalOrigin,
    SiteEntrance,
    UnloadingZoneProposal,
)
from crane_plan.unloading_zone_presentation import build_unloading_zone_choices


def _proposal(
    proposal_id: str,
    entrance_id: str,
    profile_id: str,
    *,
    origin: ProposalOrigin = ProposalOrigin.GENERATED,
    length: float = 22.0,
    width: float = 7.0,
) -> UnloadingZoneProposal:
    polygon = [(0, 0), (length, 0), (length, width), (0, width)]
    return UnloadingZoneProposal(
        proposal_id,
        entrance_id,
        profile_id,
        polygon,
        polygon,
        [],
        0.0,
        min(length, 20.0),
        min(width, 2.6),
        length,
        width,
        origin=origin,
    )


def test_choices_have_clear_russian_names_without_internal_identifiers():
    proposals = (
        _proposal("UNLOAD-ENT-1-A20-001", "ENT-1", "A20"),
        _proposal("UNLOAD-ENT-1-A20-002", "ENT-1", "A20"),
        _proposal("UNLOAD-ENT-1-A16-001", "ENT-1", "A16", length=19.0),
        _proposal(
            "UNLOAD-ENT-2-RIGID-001",
            "ENT-2",
            "RIGID",
            origin=ProposalOrigin.USER_ADJUSTED,
            length=14.0,
            width=6.0,
        ),
    )
    entrances = (
        SiteEntrance("ENT-1", (0, 0), 0),
        SiteEntrance("ENT-2", (10, 0), 0, label="Северный въезд"),
    )

    choices = build_unloading_zone_choices(
        proposals,
        [(30, 10), (40, 10), (40, 15), (30, 15)],
        entrances,
    )

    assert [choice.label for choice in choices] == [
        "Автоматическая зона — Автопоезд 20 м — Въезд 1 — вариант 1 — 22 × 7 м",
        "Автоматическая зона — Автопоезд 20 м — Въезд 1 — вариант 2 — 22 × 7 м",
        "Автоматическая зона — Автопоезд 16,5 м — Въезд 1 — вариант 1 — 19 × 7 м",
        "Изменённая пользователем — Одиночный грузовик — Въезд 2: Северный въезд — вариант 1 — 14 × 6 м",
        "Ручная зона — 10 × 5 м",
    ]
    joined = " ".join(choice.label for choice in choices)
    assert "UNLOAD-" not in joined
    assert "A20" not in joined
    assert "RIGID" not in joined


def test_choice_keys_preserve_proposal_identity_and_manual_polygon_is_presentation_only():
    proposal = _proposal("UNLOAD-ENT-1-A20-001", "ENT-1", "A20")
    manual = [(30, 10), (40, 10), (40, 15), (30, 15)]

    automatic, manual_choice = build_unloading_zone_choices(
        (proposal,), manual, (SiteEntrance("ENT-1", (0, 0), 0),),
    )

    assert automatic.key == "proposal:UNLOAD-ENT-1-A20-001"
    assert automatic.proposal_id == proposal.id
    assert automatic.polygon == tuple(proposal.working_polygon)
    assert manual_choice.key == "manual"
    assert manual_choice.proposal_id is None
    assert manual_choice.polygon == tuple(manual)
    assert manual_choice.origin is ProposalOrigin.MANUAL_LEGACY


def test_duplicate_custom_entrance_labels_still_produce_unique_choice_labels():
    proposals = (
        _proposal("UNLOAD-ENT-1-A20-001", "ENT-1", "A20"),
        _proposal("UNLOAD-ENT-2-A20-001", "ENT-2", "A20"),
    )
    entrances = (
        SiteEntrance("ENT-1", (0, 0), 0, label="Основной въезд"),
        SiteEntrance("ENT-2", (10, 0), 0, label="Основной въезд"),
    )

    choices = build_unloading_zone_choices(proposals, (), entrances)

    assert len({choice.label for choice in choices}) == len(choices)
    assert "Въезд 1: Основной въезд" in choices[0].label
    assert "Въезд 2: Основной въезд" in choices[1].label


def test_unknown_profile_ids_with_equal_dimensions_have_unique_choice_labels():
    proposals = (
        _proposal("UNLOAD-ENT-1-CUSTOM-A-001", "ENT-1", "CUSTOM-A"),
        _proposal("UNLOAD-ENT-1-CUSTOM-B-001", "ENT-1", "CUSTOM-B"),
    )

    choices = build_unloading_zone_choices(
        proposals, (), (SiteEntrance("ENT-1", (0, 0), 0),),
    )

    assert len({choice.label for choice in choices}) == 2
    assert {choice.proposal_id for choice in choices} == {
        "UNLOAD-ENT-1-CUSTOM-A-001", "UNLOAD-ENT-1-CUSTOM-B-001",
    }
