"""What the history says about plates, their estimates and the parts on them."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActivityEntry, LinkedItem, UndoAvailability
from filamentry.activity.sentences import write
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, history_changes, linking, service
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.imports.history_format import duration, figures, found_in, grams
from filamentry.imports.linking import PartChoice
from filamentry.imports.models import Estimate, Plate, SlicerProject
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, NewRevision, PartKind
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_imports_history_files import entries
from tests.test_imports_support import (
    Importer,
    channel,
    described,
    fake_reader,
    importer,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

BLACK = ChannelRequirement(1, "PETG", "Black", None, Decimal("15"))


@dataclass(frozen=True)
class Kit:
    model_id: UUID
    rail: UUID
    frame: UUID
    # The first revision of each part.
    rail_1: UUID
    frame_1: UUID


@pytest.fixture
def kit(session: Session) -> Kit:
    model_id = library.create_model(session, OWNER, NewModel("NAS enclosure")).model_id
    rail = library.add_part(session, OWNER, NewPart(model_id, "Rail", quantity=8))
    rail_1 = library.add_revision(session, OWNER, NewRevision(rail, "1"))
    frame = library.add_part(session, OWNER, NewPart(model_id, "Frame"))
    frame_1 = library.add_revision(session, OWNER, NewRevision(frame, "1"))

    return Kit(model_id, rail, frame, rail_1, frame_1)


def set_contents(session: Session, plate_id: UUID, *contents: PlateContent) -> None:
    session.expire_all()
    version = session.get_one(Plate, plate_id).version
    service.set_plate_contents(session, OWNER, plate_id, version, contents)
    session.flush()


def enter(
    session: Session,
    plate_id: UUID,
    channels: Sequence[ChannelRequirement] = (BLACK,),
    duration_s: int | None = 3600,
) -> UUID:
    return service.set_manual_estimate(
        session, OWNER, plate_id, channels=channels, total_grams=None, duration_s=duration_s
    )


def can_undo(entry: ActivityEntry) -> bool:
    return entry.undo.availability is UndoAvailability.POSSIBLE


# --- Words --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [("15", "15.00 g"), ("1110.57", "1,110.57 g"), ("12.345", "12.345 g"), ("12.5", "12.50 g")],
)
def test_estimated_grams_are_never_rounded(value: str, text: str) -> None:
    assert grams(Decimal(value)) == text


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(20, "less than 1 min"), (3600, "1 h"), (5420, "1 h 30 min"), (290_404, "80 h 40 min")],
)
def test_a_print_time_reads_in_hours_and_minutes(seconds: int, text: str) -> None:
    assert duration(seconds) == text


@pytest.mark.parametrize(
    ("amounts", "total", "seconds", "text"),
    [
        (("27.5", "5"), None, 5400, "27.50 g PETG and 5.00 g PETG, 1 h 30 min"),
        # The figures disagree, so the slicer's own total counts.
        (("27.5", "5"), "40", 5400, "40.00 g, 1 h 30 min"),
        (("12.5", None), None, None, "at least 12.50 g, unknown time"),
        ((None,), None, 3600, "unknown grams, 1 h"),
    ],
)
def test_missing_figures_are_called_unknown(
    amounts: Sequence[str | None], total: str | None, seconds: int | None, text: str
) -> None:
    estimate = Estimate(
        channels=[
            {"channel": number, "material": "PETG", "grams": amount}
            for number, amount in enumerate(amounts, start=1)
        ],
        total_grams=None if total is None else Decimal(total),
        duration_s=seconds,
    )

    assert figures(estimate) == text


def test_what_was_found_counts_no_unknown_plate_as_nothing() -> None:
    known = plate("1", grams="12.5")
    partly = plate("2", channels=[channel("5"), channel(None, number=2)])

    assert found_in(project(known, known)) == "2 plates, 25.00 g estimated."
    assert found_in(project(known, partly)) == "2 plates, 1 without estimate."
    assert found_in(project(plate("1"))) == "1 plate, no estimate."
    assert found_in(project()) == "One part, no estimate."


# --- Plates entered by hand ---------------------------------------------------------------------


@pytest.mark.postgres
def test_a_plate_by_hand_is_one_entry_with_its_parts_and_estimate(
    session: Session, kit: Kit
) -> None:
    new = NewPlate(
        kit.model_id,
        "Plate 03",
        (PlateContent(kit.rail_1, 2),),
        channels=(BLACK,),
        duration_s=3600,
        source_key="plate-03",
    )

    for _ in range(2):
        plate_id = service.create_plate(session, OWNER, new)

    added = the_entry(session, "plate.added")
    under = "2 × [Rail]. 15.00 g black, 1 h."
    check_entry(
        added,
        reads="Added [Plate 03] to [NAS enclosure]",
        under=under,
        linked={plate_id, kit.rail},
        own={kit.model_id: ("You added [Plate 03]", under)},
    )
    assert can_undo(added)
    assert entries(session, "estimate.set") == []


@pytest.mark.postgres
def test_changed_contents_say_old_and_new_and_the_same_contents_nothing(
    session: Session, kit: Kit
) -> None:
    plate_id = service.create_plate(session, OWNER, NewPlate(kit.model_id, "Plate 03", ()))
    set_contents(session, plate_id, PlateContent(kit.rail_1, 2))
    # The same two copies, written in two lines.
    set_contents(session, plate_id, PlateContent(kit.rail_1, 1), PlateContent(kit.rail_1, 1))

    changed = the_entry(session, "plate.contents_changed")
    check_entry(
        changed,
        reads="Changed what is on [Plate 03] of [NAS enclosure]",
        under="Not set to 2 × [Rail].",
        linked={plate_id, kit.rail},
        own={
            kit.model_id: ("You changed what is on [Plate 03]", "Not set to 2 × [Rail]."),
        },
    )
    assert can_undo(changed)
    assert not can_undo(the_entry(session, "plate.added"))


@pytest.mark.postgres
def test_revisions_are_named_only_when_they_tell_the_sides_apart(
    session: Session, kit: Kit
) -> None:
    contents = (PlateContent(kit.rail_1, 2), PlateContent(kit.frame_1, 1))
    plate_id = service.create_plate(session, OWNER, NewPlate(kit.model_id, "Plate 03", contents))
    rail_2 = library.add_revision(session, OWNER, NewRevision(kit.rail, "2"))
    [plate] = service.plate_requirements(session, [plate_id]).values()
    item = LinkedItem("plate", plate_id, plate.name)

    [change] = history_changes.contents_in_words(session, [(item, contents, plate.contents)])

    # The plate holds the revision in use now (D3, E9); the library wrote the entry about that.
    assert rail_2 in {content.revision_id for content in plate.contents}
    assert written_out(write(t"{change.old} to {change.new}.", 500).parts) == (
        "1 × [Frame] and 2 × [Rail] (revision 1) to 1 × [Frame] and 2 × [Rail] (revision 2)."
    )


# --- Estimates ----------------------------------------------------------------------------------


@pytest.mark.postgres
def test_the_same_estimate_again_changes_nothing_but_confirms_an_outdated_one(
    session: Session, kit: Kit
) -> None:
    contents = (PlateContent(kit.rail_1, 2),)
    plate_id = service.create_plate(session, OWNER, NewPlate(kit.model_id, "Plate 03", contents))

    assert enter(session, plate_id) == enter(session, plate_id)
    entered = the_entry(session, "estimate.set")
    assert written_out(entered.detail) == "Previous estimate unknown. Now 15.00 g black, 1 h."

    set_contents(session, plate_id, PlateContent(kit.rail_1, 1))
    enter(session, plate_id)

    confirmed, first = entries(session, "estimate.set")
    check_entry(
        confirmed,
        reads="Confirmed the estimate of [Plate 03] of [NAS enclosure]",
        under="15.00 g black, 1 h.",
        own={kit.model_id: ("You confirmed the estimate of [Plate 03]", "15.00 g black, 1 h.")},
    )
    assert can_undo(confirmed)
    assert not can_undo(first)


@pytest.mark.postgres
def test_choosing_figures_says_whose_and_links_the_file(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    sliced = project(plate("1", grams="20", seconds=3600, has_slice=True))
    record = importer.one("comb.3mf", b"comb", sliced)

    with unit_of_work(session_factory) as session:
        (slicers,) = service.plates_for_model(session, record.model_id)
        assert slicers.estimate_id is not None
        enter(session, slicers.plate_id)

        for _ in range(2):
            service.accept_estimate(session, OWNER, slicers.estimate_id)

        chosen = the_entry(session, "estimate.accepted")

    under = "15.00 g black, 1 h to 20.00 g PETG, 1 h."
    check_entry(
        chosen,
        reads="Chose the slicer's figures for [Plate 1] of [comb]",
        under=under,
        linked={record.model_file_id},
        own={record.model_id: ("You chose the slicer's figures for [Plate 1]", under)},
    )


@pytest.mark.postgres
def test_the_same_estimate_sent_twice_at_once_is_entered_once(
    session_factory: sessionmaker[Session],
) -> None:
    with unit_of_work(session_factory) as session:
        model_id = library.create_model(session, OWNER, NewModel("Comb")).model_id
        plate_id = service.create_plate(session, OWNER, NewPlate(model_id, "Plate 1", ()))

    def enter_in_own_transaction() -> UUID:
        with unit_of_work(session_factory) as own_session:
            return enter(own_session, plate_id)

    with ThreadPoolExecutor(1) as pool:
        with unit_of_work(session_factory) as session:
            first = enter(session, plate_id)
            second = pool.submit(enter_in_own_transaction)

            # The other request waits until this one is stored.
            with pytest.raises(TimeoutError):
                second.result(timeout=0.5)

        assert second.result(timeout=30) == first

    with session_factory() as session:
        the_entry(session, "estimate.set")


# --- Which parts the objects of a file are ------------------------------------------------------


@pytest.mark.postgres
def test_an_answer_about_parts_is_one_entry_for_all_its_plates(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    file = described({"frame": ("frame", "a")}, {"rail*2": ("rail", "b")})
    record = importer.one("kit.3mf", b"kit", file)
    choices = [
        PartChoice("Frame", 1, PartKind.NEEDED, ("frame",)),
        PartChoice("Rail", 2, PartKind.NEEDED, ("rail",)),
    ]

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    # Saying the same later, on the project itself, changes nothing either.
    with unit_of_work(session_factory) as session:
        slicer_project = session.get_one(SlicerProject, record.project_id)
        linking.link_project(session, OWNER, slicer_project, choices)

    with session_factory() as session:
        linked = the_entry(session, "parts.linked")

    under = "[Plate 1]: not set to 1 × [Frame]. [Plate 2]: not set to 2 × [Rail]."
    check_entry(
        linked,
        reads="Changed what is on [Plate 1] and [Plate 2] of [kit]",
        under=under,
        linked={record.model_file_id},
        own={record.model_id: ("You changed what is on [Plate 1] and [Plate 2]", under)},
    )
    assert can_undo(linked)
    assert set(linked.changes["links"]["from"].values()) == {None}


@pytest.mark.postgres
def test_objects_on_no_plate_are_still_written_down(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    shapes = described({"frame": ("frame", "a"), "rail": ("rail", "b")}).objects
    record = importer.one("kit.3mf", b"kit", project(objects=shapes))
    choices = [
        PartChoice("Frame", 1, PartKind.NEEDED, ("frame",)),
        PartChoice("Rail", 1, PartKind.NEEDED, ("rail",)),
    ]

    with unit_of_work(session_factory) as session:
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    with session_factory() as session:
        linked = the_entry(session, "parts.linked")

    assert written_out(linked.sentence) == "Linked shapes of **kit.3mf** to 2 parts of [kit]"
    assert written_out(linked.detail) == "[Frame] and [Rail]"
    assert {item.name for item in linked.items if item.kind == "part"} == {"Frame", "Rail"}
