"""Which later changes of parts and revisions end the undo of an entry, and which don't."""

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, OWNER, ActivityEntry, UndoAvailability
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    NewModel,
    NewPart,
    NewRevision,
    PartKind,
)
from filamentry.library.revisions import local_today
from tests.test_activity_sentences_support import the_entry, written_out
from tests.test_library_history_models import entries_of
from tests.test_library_history_parts import Enclosure

pytestmark = pytest.mark.postgres


@pytest.fixture
def enclosure(session: Session) -> Enclosure:
    return Enclosure(session)


@pytest.fixture
def comb(session: Session) -> tuple[UUID, UUID]:
    """A simple model and its only part, which has no revisions yet."""
    created = library.create_model(session, OWNER, NewModel("Comb"))

    return created.model_id, created.part_id


def newest_id(session: Session, item_id: UUID) -> UUID:
    return entries_of(session, item_id)[0].id


def entry_with(session: Session, item_id: UUID, entry_id: UUID) -> ActivityEntry:
    return next(entry for entry in entries_of(session, item_id) if entry.id == entry_id)


def can_undo(session: Session, item_id: UUID, entry_id: UUID) -> bool:
    undo = entry_with(session, item_id, entry_id).undo

    if undo.availability is UndoAvailability.POSSIBLE:
        return True

    assert undo.reason == CHANGED_SINCE

    return False


def test_a_merge_that_brings_the_revision_in_use(session: Session, enclosure: Enclosure) -> None:
    rail, frame, rail_1 = enclosure.rail, enclosure.frame, enclosure.rail_1
    library.set_preferred(session, OWNER, rail_1, True)
    chosen = newest_id(session, rail)

    library.merge_parts(session, OWNER, rail, frame)

    merged = the_entry(session, "part.merged")
    assert written_out(merged.detail) == (
        "Revision 1 is now called 1 (Rail). Revision 1 (Rail) is now the one in use in [Frame]."
    )
    assert merged.changes["preferred"] == {
        "from": {str(rail): str(rail_1), str(frame): None},
        "to": {str(rail): None, str(frame): str(rail_1)},
    }
    assert not can_undo(session, rail, chosen)
    assert can_undo(session, rail, merged.id)

    library.set_preferred(session, OWNER, enclosure.frame_1, True)

    assert not can_undo(session, rail, merged.id)


def test_a_merge_leaves_the_revision_in_use_of_the_other_part(
    session: Session, enclosure: Enclosure
) -> None:
    library.set_preferred(session, OWNER, enclosure.rail_1, True)
    chosen_rail = newest_id(session, enclosure.rail)
    library.set_preferred(session, OWNER, enclosure.frame_1, True)
    chosen_frame = newest_id(session, enclosure.frame)

    library.merge_parts(session, OWNER, enclosure.rail, enclosure.frame)

    assert written_out(the_entry(session, "part.merged").detail) == (
        "Revision 1 is now called 1 (Rail). Revision 1 (Rail) is no longer in use."
    )
    assert not can_undo(session, enclosure.rail, chosen_rail)
    assert can_undo(session, enclosure.frame, chosen_frame)


@pytest.mark.parametrize("choose_in", ["source", "new part"])
def test_a_split_that_takes_the_revision_in_use(
    session: Session, enclosure: Enclosure, choose_in: str
) -> None:
    rail = enclosure.rail
    rail_2 = library.add_revision(session, OWNER, NewRevision(rail, "2"))
    rail_3 = library.add_revision(session, OWNER, NewRevision(rail, "3"))
    library.set_preferred(session, OWNER, rail_2, True)
    chosen = newest_id(session, rail)

    library.split_part(session, OWNER, rail, [rail_2, rail_3], "Slide")

    split = the_entry(session, "part.split")
    assert written_out(split.detail) == (
        "2 revisions moved to [Slide]. Revision 2 is now the one in use in [Slide]."
    )
    assert not can_undo(session, rail, chosen)
    assert can_undo(session, rail, split.id)

    other = enclosure.rail_1 if choose_in == "source" else rail_3
    library.set_preferred(session, OWNER, other, True)

    assert not can_undo(session, rail, split.id)


@pytest.mark.parametrize("add_to", ["source", "new part"])
def test_a_new_revision_ends_the_undo_of_a_split(
    session: Session, enclosure: Enclosure, add_to: str
) -> None:
    rail = enclosure.rail
    rail_2 = library.add_revision(session, OWNER, NewRevision(rail, "2"))
    slide = library.split_part(session, OWNER, rail, [rail_2], "Slide")
    split = the_entry(session, "part.split")
    assert can_undo(session, rail, split.id)

    library.add_revision(session, OWNER, NewRevision(rail if add_to == "source" else slide, "3"))

    assert not can_undo(session, rail, split.id)


def test_a_new_revision_ends_the_undo_of_a_merge_and_of_an_added_part(
    session: Session, enclosure: Enclosure
) -> None:
    lid = library.add_part(session, OWNER, NewPart(enclosure.id, "Lid"))
    added = newest_id(session, lid)
    assert can_undo(session, lid, added)

    library.add_revision(session, OWNER, NewRevision(lid, "1"))
    first_revision = newest_id(session, lid)
    assert not can_undo(session, lid, added)

    library.merge_parts(session, OWNER, enclosure.rail, lid)
    merged = newest_id(session, lid)
    library.add_revision(session, OWNER, NewRevision(lid, "2"))

    assert not can_undo(session, lid, merged)
    # Another revision does not stand in the way of taking back this one.
    assert can_undo(session, lid, first_revision)


def test_a_part_that_takes_the_place_of_the_unnamed_one_remembers_it(
    session: Session, comb: tuple[UUID, UUID]
) -> None:
    model_id, placeholder_id = comb
    library.update_part(session, OWNER, placeholder_id, quantity=2)
    counted = newest_id(session, model_id)

    body = library.add_part(session, OWNER, NewPart(model_id, "Body", 4, PartKind.OPTIONAL))

    added = the_entry(session, "part.added")
    assert body == placeholder_id
    assert added.facts["placeholder"] == {"quantity": 2, "kind": "needed"}
    assert added.changes == {
        "name": {"from": None, "to": "Body"},
        "quantity": {"from": 2, "to": 4},
        "kind": {"from": "needed", "to": "optional"},
    }
    assert can_undo(session, model_id, added.id)
    assert not can_undo(session, model_id, counted)


@pytest.mark.parametrize("later", ["name", "quantity", "kind", "revision", "second part"])
def test_a_later_change_ends_the_undo_of_taking_that_place(
    session: Session, comb: tuple[UUID, UUID], later: str
) -> None:
    model_id, _ = comb
    body = library.add_part(session, OWNER, NewPart(model_id, "Body"))
    added = the_entry(session, "part.added")

    match later:
        case "name":
            library.rename_part(session, OWNER, body, "Case")
        case "quantity":
            library.update_part(session, OWNER, body, quantity=5)
        case "kind":
            library.update_part(session, OWNER, body, kind=PartKind.TEST)
        case "revision":
            library.add_revision(session, OWNER, NewRevision(body, "1"))
        case _:
            # Of two parts, neither can be without a name.
            library.add_part(session, OWNER, NewPart(model_id, "Lid"))

    assert not can_undo(session, model_id, added.id)


def test_an_older_verdict_leaves_the_undo_of_the_fit_alone(
    session: Session, enclosure: Enclosure
) -> None:
    today = local_today()
    rail_1 = enclosure.rail_1
    library.record_fit(session, OWNER, FitNote(rail_1, FitResult.FIT_CONFIRMED, None, today))
    fits = newest_id(session, rail_1)

    earlier = FitNote(rail_1, FitResult.POOR_FIT, None, today - timedelta(days=3))
    library.record_fit(session, OWNER, earlier)
    noted = newest_id(session, rail_1)

    assert can_undo(session, rail_1, fits)
    assert can_undo(session, rail_1, noted)

    library.record_fit(session, OWNER, FitNote(rail_1, FitResult.FAILED, None, today))

    assert not can_undo(session, rail_1, fits)
    assert can_undo(session, rail_1, noted)


def test_a_caller_is_told_what_its_verdict_is_going_to_change(
    session: Session, enclosure: Enclosure
) -> None:
    rail_1, today = enclosure.rail_1, local_today()
    unused = library.revision_unused(rail_1)
    fits = FitNote(rail_1, FitResult.FIT_CONFIRMED, None, today)
    earlier = FitNote(rail_1, FitResult.POOR_FIT, None, today - timedelta(days=1))
    entries_before = len(entries_of(session, rail_1))

    first = library.values_changed_by_fit(session, fits)
    library.record_fit(session, OWNER, fits, record_event=False)

    assert first == {unused: "fit_recorded", f"revision.fit:{rail_1}": CHANGED_SINCE}
    # The same verdict and an older one leave the fit as it is.
    assert library.values_changed_by_fit(session, fits).keys() == {unused}
    assert library.values_changed_by_fit(session, earlier).keys() == {unused}
    assert len(entries_of(session, rail_1)) == entries_before
