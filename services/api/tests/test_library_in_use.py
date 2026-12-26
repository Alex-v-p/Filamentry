"""A revision never comes into use by itself (D2, "Revision in use")."""

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitLinkEnd,
    FitNote,
    FitResult,
    FitSave,
    ImportedPrint,
    NewPart,
    NewRevision,
)
from filamentry.library.models import Revision
from filamentry.library.revisions import local_today
from tests.test_library_page_support import FAILED, PRINTED_AT, Sleeve, newest_entry

pytestmark = pytest.mark.postgres

FITS, POOR = FitResult.FIT_CONFIRMED, FitResult.POOR_FIT


def _save_fit(sleeve: Sleeve, label: str, verdict: FitResult, *, use_now: bool = False) -> None:
    save = FitSave(verdict, sleeve.version(label), use_now=use_now)
    library.save_fit(sleeve.session, OWNER, sleeve.revisions[label], save)


def _note_fit(sleeve: Sleeve, label: str, verdict: FitResult, attempt_id: UUID | None) -> None:
    note = FitNote(sleeve.revisions[label], verdict, None, local_today(), attempt_id)
    library.record_fit(sleeve.session, OWNER, note, record_event=attempt_id is None)


def _import_print(sleeve: Sleeve, label: str) -> None:
    library.record_imported_print(
        sleeve.session, ImportedPrint(sleeve.revisions[label], FAILED, PRINTED_AT)
    )


# With a, then b, and no choice stored, b is in use. Each of these would bring a into use.
CHANGES: dict[str, Callable[[Sleeve], object]] = {
    "fit on the form": lambda s: _save_fit(s, "a", FITS),
    "fit with a print": lambda s: _note_fit(s, "a", FITS, uuid4()),
    "fit by hand": lambda s: _note_fit(s, "a", FITS, None),
    "failed verdict": lambda s: _note_fit(s, "b", FitResult.FAILED, None),
    "failed print": lambda s: s.printed("b", FAILED),
    "imported print": lambda s: _import_print(s, "b"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_no_result_brings_another_revision_into_use(session: Session, name: str) -> None:
    sleeve = Sleeve(session, "a", "b")
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", False)

    CHANGES[name](sleeve)

    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", True)


@pytest.mark.parametrize("name", ["fit on the form", "fit by hand", "imported print"])
def test_nothing_is_stored_when_the_same_revision_stays_in_use(session: Session, name: str) -> None:
    sleeve = Sleeve(session, "b", "a") if name != "imported print" else Sleeve(session, "b")

    CHANGES[name](sleeve)

    assert not sleeve.page.owner_chose


def test_undoing_a_fit_takes_the_stored_choice_back(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    _save_fit(sleeve, "a", FITS)

    library.undo(session, OWNER, newest_entry(session))

    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", False)
    assert sleeve.card("a").fit is None


def test_an_undo_that_would_switch_the_revision_is_refused(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    _save_fit(sleeve, "a", FITS)
    fitted = newest_entry(session)
    _note_fit(sleeve, "b", FitResult.FAILED, None)
    failed = newest_entry(session)

    # Without the choice that came with the first entry, b would make way for a.
    with pytest.raises(ConflictError) as refused:
        library.undo(session, OWNER, fitted)

    assert refused.value.code == "cannot_be_undone"

    library.undo(session, OWNER, failed)
    library.undo(session, OWNER, fitted)
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", False)


def test_marking_the_chosen_one_as_poor_leaves_it_in_use(session: Session) -> None:
    """C23, the first half."""
    sleeve = Sleeve(session, "a", "b")
    library.set_preferred(session, OWNER, sleeve.revisions["b"], True)

    _save_fit(sleeve, "b", POOR)

    assert sleeve.in_use == "b"


def test_a_revision_added_with_the_box_empty_never_takes_over(session: Session) -> None:
    """C7 and C23, the second half."""
    sleeve = Sleeve(session, "b")
    _save_fit(sleeve, "b", FITS)

    sleeve.add("c", use_now=False)
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", True)

    _save_fit(sleeve, "c", FITS)
    assert sleeve.in_use == "b"

    # The box on that form is the owner's choice.
    _save_fit(sleeve, "c", FITS, use_now=True)
    assert sleeve.in_use == "c"


def test_the_ticked_box_brings_a_new_revision_into_use(session: Session) -> None:
    sleeve = Sleeve(session, "b")
    _save_fit(sleeve, "b", FITS)
    sleeve.add("c", use_now=True)
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("c", True)

    undone = library.undo(session, OWNER, newest_entry(session))
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("b", False)

    library.undo(session, OWNER, undone)
    assert sleeve.in_use == "c"


def test_the_box_only_counts_with_a_fit(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")

    _save_fit(sleeve, "a", POOR, use_now=True)

    assert sleeve.in_use == "b"


def test_without_the_question_a_new_revision_comes_into_use_unless_one_fits(
    session: Session,
) -> None:
    """Such as one from a watched folder (D3, "What a changed file becomes")."""
    sleeve = Sleeve(session, "a", "b")
    _note_fit(sleeve, "b", FitResult.FAILED, None)
    assert sleeve.in_use == "b"

    sleeve.add("c")
    assert (sleeve.in_use, sleeve.page.owner_chose) == ("c", False)

    _save_fit(sleeve, "a", FITS)
    sleeve.add("d")
    assert sleeve.in_use == "c"


def test_an_older_file_never_takes_over_and_the_next_version_can(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")

    library.add_older_revision(session, OWNER, NewRevision(sleeve.part_id, "old"))
    assert sleeve.in_use == "b"

    sleeve.add("c")
    assert sleeve.in_use == "c"


def test_the_first_revision_is_in_use_whatever_the_box_says(session: Session) -> None:
    assert Sleeve(session, "1").in_use == "1"

    other = Sleeve(session)
    other.add("1", use_now=False)
    assert (other.in_use, other.page.owner_chose) == ("1", False)


def test_deleting_the_one_in_use_drops_the_choice(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b", "c")
    library.set_preferred(session, OWNER, sleeve.revisions["a"], True)
    assert sleeve.card("a").in_use_after_deleting == "c"

    library.delete_revision(session, OWNER, sleeve.revisions["a"])

    assert (sleeve.in_use, sleeve.page.owner_chose) == ("c", False)


def test_bringing_a_revision_back_doesnt_switch(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    library.delete_revision(session, OWNER, sleeve.revisions["b"])
    assert sleeve.in_use == "a"

    library.update_revision(
        session,
        OWNER,
        sleeve.revisions["b"],
        version=sleeve.version("b"),
        label="b",
        notes=None,
        archived=False,
    )

    assert sleeve.in_use == "a"


def test_a_print_that_moves_away_switches_nothing(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    attempt_id = sleeve.printed("b")
    _note_fit(sleeve, "b", FITS, attempt_id)
    _save_fit(sleeve, "a", FITS)

    library.clear_fit_of_print(session, attempt_id, FitLinkEnd.OTHER_MODEL)

    assert sleeve.card("b").fit is None
    assert sleeve.in_use == "b"


def test_a_stored_choice_leaves_an_open_form_valid(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    version = sleeve.version("b")

    _save_fit(sleeve, "a", FITS)

    assert session.get_one(Revision, sleeve.revisions["b"]).kept_by_app
    assert sleeve.version("b") == version


def test_other_parts_never_notice(session: Session) -> None:
    """A63: a new revision of one part changes nothing for the others."""
    sleeve = Sleeve(session, "a")
    lid = Sleeve(session, "1", "2", name="Lid")
    before = lid.page

    sleeve.add("b", use_now=True)
    _save_fit(sleeve, "a", FITS)

    assert lid.page == before


def test_an_older_answer_from_a_print_still_changes_nothing(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    _save_fit(sleeve, "b", FITS)
    earlier = local_today() - timedelta(days=9)
    note = FitNote(sleeve.revisions["b"], POOR, None, earlier, uuid4())

    library.record_fit(session, OWNER, note)

    assert sleeve.card("b").status == "fits"


def test_nothing_switches_while_a_part_is_removed(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    library.add_part(session, OWNER, NewPart(sleeve.id, "Lid", first_part_name="Body"))
    library.update_part(session, OWNER, sleeve.part_id, archived=True)

    sleeve.printed("b", FAILED)
    library.update_part(session, OWNER, sleeve.part_id, archived=False)

    assert sleeve.in_use == "b"


# --- Merging parts ------------------------------------------------------------------------------


def _body_and_lid(session: Session) -> tuple[Sleeve, UUID]:
    """Body with a and b, and Lid with p and q. The last of each is in use, by the rule."""
    sleeve = Sleeve(session, "a", "b")
    body = sleeve.part_id
    sleeve.part_id = library.add_part(
        session, OWNER, NewPart(sleeve.id, "Lid", first_part_name="Body")
    )
    sleeve.add("p")
    sleeve.add("q")

    return sleeve, body


def _undo_merge(sleeve: Sleeve) -> None:
    sleeve.session.flush()
    library.undo(sleeve.session, OWNER, newest_entry(sleeve.session))


def _labels_in_use(sleeve: Sleeve) -> set[str]:
    return {one.label for one in sleeve.page.revisions if one.is_in_use}


def test_merging_parts_brings_nothing_into_use(session: Session) -> None:
    sleeve, body = _body_and_lid(session)

    library.merge_parts(session, OWNER, sleeve.part_id, body)
    assert _labels_in_use(sleeve) == {"b"}

    _undo_merge(sleeve)
    assert _labels_in_use(sleeve) == {"b", "q"}


def test_what_the_app_kept_in_use_is_no_choice_for_the_other_part(session: Session) -> None:
    sleeve, body = _body_and_lid(session)
    # From now on the app keeps q in use beside p, which fits.
    _save_fit(sleeve, "p", FITS)

    library.merge_parts(session, OWNER, sleeve.part_id, body)
    assert _labels_in_use(sleeve) == {"b"}

    _undo_merge(sleeve)
    assert _labels_in_use(sleeve) == {"b", "q"}


def test_a_choice_of_the_owner_comes_along(session: Session) -> None:
    sleeve, body = _body_and_lid(session)
    library.set_preferred(session, OWNER, sleeve.revisions["p"], True)

    library.merge_parts(session, OWNER, sleeve.part_id, body)

    assert _labels_in_use(sleeve) == {"p"}


def test_a_part_without_revisions_takes_over_what_is_in_use(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    _save_fit(sleeve, "a", FITS)
    lid = library.add_part(session, OWNER, NewPart(sleeve.id, "Lid", first_part_name="Body"))

    library.merge_parts(session, OWNER, sleeve.part_id, lid)

    assert _labels_in_use(sleeve) == {"b"}
