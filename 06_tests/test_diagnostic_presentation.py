from crane_plan.pprk_models import ReleaseStatus
from crane_plan.pprk_models import CompletenessIssue
from crane_plan.release_presentation import (
    external_status_from_label,
    external_status_label,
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


def test_internal_mode_and_document_status_values_have_russian_labels():
    from crane_plan.diagnostic_presentation import mode_label

    assert mode_label("unloading") == "Зона разгрузки"
    assert mode_label("zone_edit") == "Редактирование логистических зон"
    assert external_status_label("UNVERIFIED") == "Не проверен"
    assert external_status_label("VERIFIED") == "Проверен"
    assert external_status_from_label("Не проверен") == "UNVERIFIED"
    assert external_status_from_label("Проверен") == "VERIFIED"


def test_completeness_presentation_hides_field_paths_and_internal_codes():
    from crane_plan.release_presentation import issue_presentation

    rows = issue_presentation(
        [CompletenessIssue(
            "PPRK_TITLE_FIELD_REQUIRED",
            "Не заполнено обязательное поле титульного листа: developer_position.",
            blocking=False,
            field_id="title/developer_position",
        )],
        ReleaseStatus.PRELIMINARY,
    )
    visible = "\n".join(message for _group, _level, message in rows)

    assert "developer_position" not in visible
    assert "PPRK_" not in visible
    assert "провер" in visible.lower() or "заполн" in visible.lower()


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


def test_missing_delivery_point_diagnostic_explains_the_available_gui_action_in_russian():
    from crane_plan.diagnostic_presentation import public_diagnostic

    public = public_diagnostic(
        "POINT_LOAD_MISSING",
        "At least one delivery point with an active load is required.",
    )

    assert "точк" in public.lower()
    assert "активн" in public.lower()
    assert "стандарт" not in public.lower()
    assert "POINT_LOAD_MISSING" not in public
    assert "delivery point" not in public


def test_missing_delivery_point_keeps_more_specific_safe_russian_fallback():
    from crane_plan.diagnostic_presentation import public_diagnostic

    specific = (
        "Точке подачи назначен груз, который не включён в проект. "
        "Включите груз или переназначьте точку подачи."
    )

    assert public_diagnostic("POINT_LOAD_MISSING", specific) == specific
