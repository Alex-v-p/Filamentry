""" "Did it fit?" in one save, and what happens to it when its print changes (D2, "Fit result")."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ChangedElsewhereError, ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitLinkEnd,
    FitNote,
    FitReason,
    FitResult,
    FitSave,
    MeasuredSize,
    NewPart,
)
from filamentry.library.revisions import local_today
from tests.test_activity_sentences_support import written_out
from tests.test_library_page_support import Sleeve, entry_count, newest_entry

pytestmark = pytest.mark.postgres

FITS, POOR, NOT_CHECKED = FitResult.FIT_CONFIRMED, FitResult.POOR_FIT, FitResult.UNTESTED


@pytest.fixture
def sleeve(session: Session) -> Sleeve:
    return Sleeve(session, "a")


def poor(sleeve: Sleeve) -> FitSave:
    return FitSave(
        POOR,
        sleeve.version("a"),
        reasons=(FitReason.SOMETHING_ELSE, FitReason.TOO_TIGHT),
        other_reason="The clip broke",
        note="Lip did not sit flat",
        noted_on=local_today() - timedelta(days=3),
        attempt_id=sleeve.printed("a"),
        measured=MeasuredSize(z=Decimal("17.9")),
    )


def save(sleeve: Sleeve, form: FitSave) -> object:
    return library.save_fit(sleeve.session, OWNER, sleeve.revisions["a"], form)


def test_the_whole_form_is_one_save_with_one_entry(session: Session, sleeve: Sleeve) -> None:
    before = entry_count(session)
    form = poor(sleeve)

    save(sleeve, form)

    card = sleeve.card("a")
    assert card.fit is not None
    assert card.status == "poor_fit"
    assert card.note == "Lip did not sit flat"
    assert card.fit.reasons == [FitReason.TOO_TIGHT, FitReason.SOMETHING_ELSE]
    assert (card.fit.other_reason, card.fit.attempt_id) == ("The clip broke", form.attempt_id)
    assert card.fit.noted_on == form.noted_on
    assert card.size.measured is not None
    assert card.size.measured.z == Decimal("17.9")
    assert entry_count(session) == before + 1

    # The same form again changes nothing.
    repeat = poor(sleeve)
    save(sleeve, FitSave(**{**vars(form), "version": repeat.version}))
    assert entry_count(session) == before + 1


def test_not_checked_keeps_what_was_stored(session: Session, sleeve: Sleeve) -> None:
    form = poor(sleeve)
    save(sleeve, form)

    save(sleeve, FitSave(NOT_CHECKED, sleeve.version("a")))

    card = sleeve.card("a")
    assert card.fit is not None
    assert (card.status, card.fit.verdict) == ("not_checked", NOT_CHECKED)
    assert (card.note, card.fit.attempt_id) == ("Lip did not sit flat", form.attempt_id)
    assert card.fit.reasons == [FitReason.TOO_TIGHT, FitReason.SOMETHING_ELSE]
    assert card.size.measured is not None


def test_a_new_answer_counts_with_an_earlier_day_too(session: Session, sleeve: Sleeve) -> None:
    save(sleeve, FitSave(FITS, sleeve.version("a")))

    save(sleeve, poor(sleeve))

    assert sleeve.card("a").status == "poor_fit"

    library.undo(session, OWNER, newest_entry(session))
    assert sleeve.card("a").status == "fits"


def test_too_tight_and_too_loose_exclude_each_other(sleeve: Sleeve) -> None:
    reasons = (FitReason.TOO_TIGHT, FitReason.TOO_LOOSE)

    with pytest.raises(InvalidInputError):
        save(sleeve, FitSave(POOR, sleeve.version("a"), reasons=reasons))


def test_a_day_after_today_is_refused(sleeve: Sleeve) -> None:
    tomorrow = local_today() + timedelta(days=1)

    with pytest.raises(InvalidInputError):
        save(sleeve, FitSave(FITS, sleeve.version("a"), noted_on=tomorrow))


def test_an_answer_on_another_device_is_not_overwritten(sleeve: Sleeve) -> None:
    form = poor(sleeve)
    save(sleeve, FitSave(FITS, sleeve.version("a")))

    with pytest.raises(ChangedElsewhereError):
        save(sleeve, form)


def test_the_entry_says_what_changed(session: Session, sleeve: Sleeve) -> None:
    save(sleeve, poor(sleeve))

    entry = activity.get_event(session, newest_entry(session))

    assert written_out(entry.sentence) == "Set the fit of [Sleeve], revision a"
    assert written_out(entry.detail) == (
        'Not checked to Poor fit. Note none to "Lip did not sit flat". '
        "Measured size unknown to unknown × unknown × 17.9 mm."
    )


def test_only_a_print_of_this_revision_was_tried(session: Session, sleeve: Sleeve) -> None:
    sleeve.add("b")
    of_other_revision = sleeve.printed("b")

    for attempt_id in (of_other_revision, uuid4()):
        with pytest.raises(InvalidInputError):
            save(sleeve, FitSave(POOR, sleeve.version("a"), attempt_id=attempt_id))

    # A print that was stored earlier stays, also when the library has no record of it.
    stored = uuid4()
    library.record_fit(
        session, OWNER, FitNote(sleeve.revisions["a"], POOR, None, local_today(), stored)
    )
    save(sleeve, FitSave(FITS, sleeve.version("a"), attempt_id=stored))

    fit = sleeve.card("a").fit
    assert fit is not None
    assert (fit.verdict, fit.attempt_id) == (FITS, stored)


def test_a_deleted_revision_gets_no_answer(session: Session, sleeve: Sleeve) -> None:
    sleeve.add("b")
    sleeve.add("c")
    library.set_preferred(session, OWNER, sleeve.revisions["b"], True)
    library.delete_revision(session, OWNER, sleeve.revisions["a"])

    with pytest.raises(ConflictError) as refused:
        save(sleeve, FitSave(FITS, sleeve.version("a"), use_now=True))

    assert refused.value.code == "revision_archived"
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", True)


def test_a_revision_of_a_removed_part_gets_no_answer(session: Session, sleeve: Sleeve) -> None:
    """The part was removed on another device while the form was open."""
    library.add_part(session, OWNER, NewPart(sleeve.id, "Lid", first_part_name="Body"))
    version = sleeve.version("a")
    library.update_part(session, OWNER, sleeve.part_id, archived=True)

    with pytest.raises(ConflictError) as refused:
        save(sleeve, FitSave(FITS, version, use_now=True))

    assert refused.value.code == "part_archived"


# --- When the print turns out to be about something else ----------------------------------------


@pytest.mark.parametrize("why", [FitLinkEnd.OTHER_REVISION, FitLinkEnd.NOT_GOOD])
def test_the_result_stays_without_the_print(
    session: Session, sleeve: Sleeve, why: FitLinkEnd
) -> None:
    form = poor(sleeve)
    save(sleeve, form)
    assert form.attempt_id is not None

    library.clear_fit_of_print(session, form.attempt_id, why)

    fit = sleeve.card("a").fit
    assert fit is not None
    assert (fit.verdict, fit.attempt_id) == (POOR, None)


@pytest.mark.parametrize("why", [FitLinkEnd.OTHER_MODEL, FitLinkEnd.REMOVED])
def test_a_print_of_something_else_takes_its_result_along(
    session: Session, sleeve: Sleeve, why: FitLinkEnd
) -> None:
    form = poor(sleeve)
    save(sleeve, form)
    assert form.attempt_id is not None

    library.clear_fit_of_print(session, form.attempt_id, why)
    library.clear_fit_of_print(session, form.attempt_id, why)

    assert (sleeve.card("a").status, sleeve.card("a").fit) == ("not_checked", None)


def test_only_the_print_that_gave_the_result_takes_it_along(
    session: Session, sleeve: Sleeve
) -> None:
    attempt_id = uuid4()
    earlier = local_today() - timedelta(days=5)
    note = FitNote(sleeve.revisions["a"], POOR, None, earlier, attempt_id)
    library.record_fit(session, OWNER, note)
    library.record_fit(session, OWNER, FitNote(sleeve.revisions["a"], FITS, None, local_today()))

    library.clear_fit_of_print(session, attempt_id, FitLinkEnd.REMOVED)

    assert sleeve.card("a").status == "fits"
