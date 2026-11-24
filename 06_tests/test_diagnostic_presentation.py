from crane_plan.pprk_models import ReleaseStatus
from crane_plan.release_presentation import (
    release_status_label,
    search_status_label,
    verification_status_label,
)


def test_all_public_status_labels_are_russian():
    labels = [release_status_label(status) for status in ReleaseStatus]
    labels.extend(search_status_label(status) for status in (
        "COMPLETE", "NO_FEASIBLE", "TIME_LIMITED", "CANCELLED", "BLOCKED",
    ))
    labels.extend(verification_status_label(status) for status in (
        "VERIFIED", "VERIFIED_WITH_CONDITIONS", "EXPERT_REVIEW_REQUIRED", "REJECTED",
    ))

    assert labels
    assert all(any("а" <= char.casefold() <= "я" or char in "ёЁ" for char in label) for label in labels)
    assert not any("_" in label for label in labels)


def test_public_diagnostic_hides_internal_codes_and_keeps_raw_technical_details():
    from crane_plan.diagnostic_presentation import (
        public_diagnostic,
        public_exception_message,
        technical_exception_details,
    )

    raw = "checks[11].measured_value must be a finite number; field=project.site.boundary"
    public = public_diagnostic("SEARCH_GEOMETRY", raw)
    exception_public = public_exception_message(ValueError(raw), "принять вариант")
    technical = technical_exception_details(ValueError(raw))

    for text in (public, exception_public):
        assert "SEARCH_" not in text
        assert "checks[" not in text
        assert "measured_value" not in text
        assert "project.site.boundary" not in text
        assert any("а" <= char.casefold() <= "я" or char in "ёЁ" for char in text)
    assert raw in technical
    assert "ValueError" in technical


def test_unknown_russian_diagnostic_is_preserved_but_technical_tokens_are_not():
    from crane_plan.diagnostic_presentation import public_diagnostic

    friendly = "Недостаточно места между зданием и границей площадки."
    assert public_diagnostic("CUSTOM", friendly) == friendly
    assert public_diagnostic("CUSTOM", "SEARCH_REJECTED: candidate[12]") != "SEARCH_REJECTED: candidate[12]"
