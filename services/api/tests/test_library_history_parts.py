"""Parts, revisions, fit and prints: every entry is found from its model."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER, UndoAvailability
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    ImportedPrint,
    NewModel,
    NewPart,
    NewRevision,
    PartKind,
    PrintFact,
    PrintOutcome,
)
from filamentry.library.revisions import local_today
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_library_history_models import entries_of

pytestmark = pytest.mark.postgres


class Enclosure:
    """A model with two parts, one revision each."""

    def __init__(self, session: Session) -> None:
        self.id = library.create_model(session, OWNER, NewModel("NAS enclosure")).model_id
        self.frame = library.add_part(session, OWNER, NewPart(self.id, "Frame"))
        self.rail = library.add_part(session, OWNER, NewPart(self.id, "Rail", 2))
        self.frame_1 = library.add_revision(session, OWNER, NewRevision(self.frame, "1"))
        self.rail_1 = library.add_revision(session, OWNER, NewRevision(self.rail, "1"))


@pytest.fixture
def enclosure(session: Session) -> Enclosure:
    return Enclosure(session)


@pytest.fixture
def comb(session: Session) -> tuple[UUID, UUID]:
    """A simple model and its only part."""
    created = library.create_model(session, OWNER, NewModel("Comb"))

    return created.model_id, created.part_id


def newest(session: Session, model_id: UUID) -> tuple[str, str]:
    entry = entries_of(session, model_id)[0]

    return written_out(entry.sentence), written_out(entry.detail)


def update_revision(
    session: Session,
    revision_id: UUID,
    label: str = "1",
    notes: str | None = None,
    archived: bool = False,
) -> None:
    session.flush()
    version = next(
        revision.version
        for model_id in [library.revision_refs(session, [revision_id])[revision_id].model_id]
        for part in model_detail(session, model_id).parts
        for revision in part.revisions
        if revision.id == revision_id
    )
    library.update_revision(
        session,
        OWNER,
        revision_id,
        version=version,
        label=label,
        notes=notes,
        archived=archived,
    )


def test_a_part_is_found_from_its_model_and_from_itself(
    session: Session, enclosure: Enclosure
) -> None:
    added = entries_of(session, enclosure.rail)[-1]

    check_entry(
        added,
        reads="Added the part [Rail] to [NAS enclosure]",
        linked={enclosure.id, enclosure.rail},
        own={enclosure.id: ("You added the part [Rail]", "")},
    )
    assert added.id in [entry.id for entry in entries_of(session, enclosure.id)]


def test_naming_the_first_part_on_the_way_is_no_entry_of_its_own(
    session: Session, comb: tuple[UUID, UUID]
) -> None:
    model_id, first_id = comb
    library.add_revision(session, OWNER, NewRevision(first_id, "1"))
    known = len(entries_of(session, model_id))
    library.add_part(session, OWNER, NewPart(model_id, "Lid", first_part_name="Body"))

    entries = entries_of(session, model_id)
    assert len(entries) == known + 1
    assert written_out(entries[0].detail) == "The part it already had is now [Body]."
    assert entries_of(session, first_id)[0].id == entries[0].id


@pytest.mark.parametrize(
    ("values", "reads", "under"),
    [
        ({"name": "Slide"}, "Renamed the part **Rail** to [Slide] in [NAS enclosure]", ""),
        ({"quantity": 4}, "Changed how many [Rail] are needed", "2 to 4."),
        (
            {"kind": PartKind.OPTIONAL},
            "Changed the kind of [Rail] in [NAS enclosure]",
            "Needed to Optional.",
        ),
        ({"archived": True}, "Removed the part [Rail] from [NAS enclosure]", ""),
        (
            {"name": "Slide", "quantity": 1},
            "Changed 2 details of [Slide] in [NAS enclosure]",
            "Name: Rail to Slide. Number needed: 2 to 1.",
        ),
    ],
)
def test_changing_a_part(
    session: Session, enclosure: Enclosure, values: dict[str, object], reads: str, under: str
) -> None:
    known = len(entries_of(session, enclosure.id))

    for _ in range(2):
        library.update_part(session, OWNER, enclosure.rail, **values)  # type: ignore[arg-type]

    assert len(entries_of(session, enclosure.id)) == known + 1
    assert newest(session, enclosure.id) == (reads, under)


def test_a_simple_model_never_mentions_its_part(session: Session, comb: tuple[UUID, UUID]) -> None:
    model_id, part_id = comb
    library.update_part(session, OWNER, part_id, quantity=3)
    check_entry(
        the_entry(session, "part.updated"),
        reads="Changed how many [Comb] are needed",
        under="1 to 3.",
        linked={model_id, part_id},
        own={model_id: ("You changed how many are needed", "1 to 3.")},
    )

    library.add_revision(
        session, OWNER, NewRevision(part_id, "b", notes="Wider slots", fit=FitResult.FIT_CONFIRMED)
    )
    under = "Wider slots. Fits."
    check_entry(
        the_entry(session, "revision.added"),
        reads="Added revision b to [Comb]",
        under=under,
        linked={model_id, part_id},
        own={model_id: ("You added revision b", under)},
    )


def test_older_entries_keep_the_names_of_a_part_and_a_revision(
    session: Session, enclosure: Enclosure
) -> None:
    fits = FitNote(enclosure.rail_1, FitResult.FIT_CONFIRMED, None, local_today())
    library.record_fit(session, OWNER, fits)
    older = {entry.id: entry for entry in entries_of(session, enclosure.id)}

    library.update_part(session, OWNER, enclosure.rail, name="Slide")
    update_revision(session, enclosure.rail_1, label="final")

    reread = {entry.id: entry for entry in entries_of(session, enclosure.id)}
    assert len(reread) == len(older) + 2

    for entry_id, entry in older.items():
        now = reread[entry_id]
        assert (now.sentence, now.detail, now.items) == (entry.sentence, entry.detail, entry.items)


def test_order_merge_and_split(session: Session, enclosure: Enclosure) -> None:
    order = [enclosure.rail, enclosure.frame]

    for _ in range(2):
        library.reorder_parts(session, OWNER, enclosure.id, order)

    reordered = the_entry(session, "part.reordered")
    assert written_out(reordered.detail) == "Now [Rail] and [Frame]."

    for _ in range(2):
        library.merge_parts(session, OWNER, enclosure.rail, enclosure.frame)

    merged = the_entry(session, "part.merged")
    under = "Revision 1 is now 1 (Rail)."
    check_entry(
        merged,
        reads="Merged [Rail] into [Frame]",
        under=under,
        linked={enclosure.id, enclosure.rail, enclosure.frame, enclosure.rail_1},
        own={enclosure.id: ("You merged [Rail] into [Frame]", under)},
    )

    library.split_part(session, OWNER, enclosure.frame, [enclosure.rail_1], "Slide")

    split = the_entry(session, "part.split")
    assert written_out(split.sentence) == "Split [Frame]"
    assert written_out(split.detail) == "1 revision moved to [Slide]."
    assert the_entry(session, "part.merged").undo.by_event_id == split.id


def test_changing_a_revision(session: Session, enclosure: Enclosure) -> None:
    rail_1 = enclosure.rail_1
    known = len(entries_of(session, enclosure.id))
    update_revision(session, rail_1, notes="  ")
    assert len(entries_of(session, enclosure.id)) == known

    blank = library.add_revision(session, OWNER, NewRevision(enclosure.rail, "b", notes=" "))
    update_revision(session, blank, label="b", notes=" ")
    added, *_ = entries_of(session, blank)
    assert (added.action, written_out(added.detail)) == ("revision.added", "")

    update_revision(session, rail_1, notes="Stiffer")
    assert newest(session, enclosure.id) == (
        "Added a note to revision 1 of [Rail] in [NAS enclosure]",
        "None to Stiffer.",
    )

    update_revision(session, rail_1, label="2", notes="Stiffer")
    assert newest(session, enclosure.id) == (
        "Renamed revision 1 of [Rail] in [NAS enclosure] to 2",
        "1 to 2.",
    )

    update_revision(session, rail_1, label="2", notes="Stiffer", archived=True)
    assert newest(session, enclosure.id) == (
        "Archived revision 2 of [Rail] in [NAS enclosure]",
        "",
    )


def test_the_revision_in_use(session: Session, enclosure: Enclosure) -> None:
    rail_2 = library.add_revision(session, OWNER, NewRevision(enclosure.rail, "2"))

    for revision_id in (enclosure.rail_1, enclosure.rail_1, rail_2):
        library.set_preferred(session, OWNER, revision_id, True)

    second, first = entries_of(session, enclosure.id)[:2]
    assert written_out(first.detail) == ""
    under = "Revision 1 to revision 2."
    check_entry(
        second,
        reads="Set revision 2 of [Rail] in [NAS enclosure] as in use",
        under=under,
        linked={enclosure.rail, enclosure.rail_1, rail_2},
        own={enclosure.id: ("You set revision 2 of [Rail] as in use", under)},
    )
    assert first.undo.by_event_id == second.id


def test_a_fit_is_found_from_the_model_and_from_its_print(
    session: Session, enclosure: Enclosure
) -> None:
    today = local_today()
    attempt_id = uuid4()
    fits = FitNote(enclosure.rail_1, FitResult.FIT_CONFIRMED, "Snug", today, attempt_id)

    for _ in range(2):
        library.record_fit(session, OWNER, fits)

    entry = the_entry(session, "revision.fit_recorded")
    check_entry(
        entry,
        reads="Set the fit of [Rail] in [NAS enclosure], revision 1",
        under="Not tried to Fits.",
        linked={enclosure.rail, enclosure.rail_1, attempt_id},
        own={enclosure.id: ("You set the fit of [Rail], revision 1", "Not tried to Fits.")},
    )

    # An older verdict is kept, but it does not change the fit.
    earlier = FitNote(enclosure.rail_1, FitResult.POOR_FIT, None, today - timedelta(days=3))
    library.record_fit(session, OWNER, earlier)

    sentence, detail = newest(session, enclosure.id)
    assert sentence == "Added a fit result to [Rail] in [NAS enclosure], revision 1"
    assert detail.startswith("Poor fit, on ")
    assert detail.endswith("The fit stays: Fits.")


def test_an_added_revision_can_be_undone_until_it_is_used(
    session: Session, enclosure: Enclosure
) -> None:
    added = entries_of(session, enclosure.rail_1)[0]
    assert added.undo.availability is UndoAvailability.POSSIBLE

    library.record_fit(
        session, OWNER, FitNote(enclosure.rail_1, FitResult.FAILED, None, local_today())
    )

    used = entries_of(session, enclosure.rail_1)[-1]
    assert used.id == added.id
    assert (used.undo.availability, used.undo.reason) == (
        UndoAvailability.IMPOSSIBLE,
        "fit_recorded",
    )


def test_a_print_from_before_the_app(session: Session, enclosure: Enclosure) -> None:
    imported = ImportedPrint(
        enclosure.rail_1,
        PrintOutcome.SUCCESS,
        material="PETG",
        colour_name="black",
        grams=Decimal("22.50"),
        simulated=True,
    )

    for _ in range(2):
        library.record_imported_print(session, imported)

    under = "Good. 22.50 g of black PETG."
    entry = the_entry(session, "print.recorded")
    check_entry(
        entry,
        reads="Logged a print of [Rail] in [NAS enclosure], revision 1",
        under=under,
        linked={enclosure.id, enclosure.rail_1},
        own={enclosure.id: ("Filamentry logged a print of [Rail], revision 1", under)},
    )
    assert entry.sample


def test_unknown_grams_of_an_old_print_are_not_mentioned(
    session: Session, enclosure: Enclosure
) -> None:
    library.record_imported_print(session, ImportedPrint(enclosure.rail_1, PrintOutcome.UNKNOWN))

    assert written_out(the_entry(session, "print.recorded").detail) == "Result unknown."


def test_a_reported_print_leaves_the_entry_to_the_printer_module(
    session: Session, enclosure: Enclosure
) -> None:
    known = len(entries_of(session, enclosure.id))
    attempt_id = uuid4()
    fact = PrintFact(attempt_id, enclosure.rail_1, PrintOutcome.SUCCESS, 1, 1, 0, None)
    library.record_prints(session, attempt_id, [fact])

    assert len(entries_of(session, enclosure.id)) == known
