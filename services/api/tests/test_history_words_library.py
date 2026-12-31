"""Library entries whose words or undo rules changed with the final words of D9."""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, UndoAvailability
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    ImportedPrint,
    NewRevision,
    PrintOutcome,
)
from filamentry.library.revisions import local_today
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_library_history_models import entries_of
from tests.test_library_history_parts import Enclosure, newest, update_revision

pytestmark = pytest.mark.postgres


@pytest.fixture
def enclosure(session: Session) -> Enclosure:
    return Enclosure(session)


def _can_be_undone(session: Session, item_id: UUID) -> bool:
    return entries_of(session, item_id)[0].undo.availability is UndoAvailability.POSSIBLE


def test_a_deleted_or_brought_back_revision_has_no_undo(
    session: Session, enclosure: Enclosure
) -> None:
    update_revision(session, enclosure.rail_1, archived=True)

    # Nobody chose it, but it was the one in use.
    assert newest(session, enclosure.id) == (
        "Deleted revision 1 of [Rail] in [NAS enclosure]",
        "Revision 1 is no longer in use.",
    )
    assert not _can_be_undone(session, enclosure.rail_1)

    update_revision(session, enclosure.rail_1)

    assert newest(session, enclosure.id)[0] == (
        "Brought back revision 1 of [Rail] in [NAS enclosure]"
    )
    assert not _can_be_undone(session, enclosure.rail_1)


def test_taking_a_revision_out_of_use_can_be_undone(session: Session, enclosure: Enclosure) -> None:
    library.set_preferred(session, OWNER, enclosure.rail_1, True)
    library.set_preferred(session, OWNER, enclosure.rail_1, False)

    assert newest(session, enclosure.id)[0] == (
        "Took revision 1 of [Rail] in [NAS enclosure] out of use"
    )
    assert _can_be_undone(session, enclosure.rail_1)


def test_deleting_the_revision_in_use_says_that_it_no_longer_is(
    session: Session, enclosure: Enclosure
) -> None:
    library.set_preferred(session, OWNER, enclosure.rail_1, True)
    update_revision(session, enclosure.rail_1, archived=True)

    assert newest(session, enclosure.id)[1] == "Revision 1 is no longer in use."


def test_deleting_or_removing_beside_another_change_reads_on_in_the_line(
    session: Session, enclosure: Enclosure
) -> None:
    update_revision(session, enclosure.rail_1, label="2", archived=True)
    assert newest(session, enclosure.id)[1] == "Name 1 to 2. Deleted no to yes."

    library.update_part(session, OWNER, enclosure.frame, quantity=2, archived=True)
    assert newest(session, enclosure.id)[1] == "Number needed 1 to 2. Removed no to yes."


def test_a_failed_fit_reads_as_on_the_model_page(session: Session, enclosure: Enclosure) -> None:
    library.record_fit(
        session, OWNER, FitNote(enclosure.rail_1, FitResult.FAILED, None, local_today())
    )

    assert newest(session, enclosure.id)[1] == "Not checked to Print failed."


def test_an_old_print_without_grams_says_that_they_are_unknown(
    session: Session, enclosure: Enclosure
) -> None:
    library.record_imported_print(
        session, ImportedPrint(enclosure.rail_1, PrintOutcome.SUCCESS, simulated=False)
    )

    assert written_out(the_entry(session, "print.recorded").detail) == "Good. Grams unknown."


def test_only_models_get_a_sentence_of_their_own(session: Session, enclosure: Enclosure) -> None:
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "2"))
    library.set_preferred(session, OWNER, enclosure.rail_1, True)

    own = {
        item.kind
        for entry in entries_of(session, enclosure.id)
        for item in entry.items
        if item.sentence
    }

    assert own == {"model"}


def test_deleting_a_revision_that_is_not_in_use_says_nothing_more(
    session: Session, enclosure: Enclosure
) -> None:
    library.add_revision(session, OWNER, NewRevision(enclosure.rail, "2"))
    library.set_preferred(session, OWNER, enclosure.rail_1, True)
    unused = next(
        revision.id
        for part in model_detail(session, enclosure.id).parts
        for revision in part.revisions
        if part.id == enclosure.rail and revision.label == "2"
    )

    update_revision(session, unused, label="2", archived=True)

    assert newest(session, enclosure.id)[1] == ""


def test_the_owners_own_text_stands_between_quotes(session: Session, enclosure: Enclosure) -> None:
    update_revision(session, enclosure.rail_1, notes="Print flat.")
    update_revision(session, enclosure.rail_1, notes="Print upright!")

    assert newest(session, enclosure.id)[1] == '"Print flat." to "Print upright!".'
