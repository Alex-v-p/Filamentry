"""What the history says when a file changes plates that the model had already."""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActorType
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, service
from filamentry.imports.contracts import NewPlate
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.linking import PartChoice
from filamentry.imports.parsing.types import FileContainer, ImportKind, ParsedFile
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, PartKind
from tests.test_activity_sentences_support import check_entry, the_entry, written_out
from tests.test_imports_history_files import entries
from tests.test_imports_history_plates import can_undo, enter
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def test_a_file_that_finds_its_plate_by_itself_says_old_and_new(
    importer: Importer, session_factory: Factory
) -> None:
    walls = {"walls": "3"}
    first = importer.one("comb.3mf", b"comb", project(plate("1", grams="20", settings=walls)))
    # It holds the shape and the same settings, so its figures count at once (D3, E2).
    sliced = project(
        plate("1", grams="22", has_slice=True, settings=walls), container=FileContainer.SLICED_3MF
    )
    second = importer.one("comb.gcode.3mf", b"sliced", sliced, into_model(first.model_id))

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")
        (on_plate,) = service.plates_for_model(session, first.model_id)

    under = "20.00 g PETG, 1 h to 22.00 g PETG, 1 h."
    check_entry(
        attached,
        reads="Attached **comb.gcode.3mf** to [Plate 1] of [comb]",
        under=under,
        linked={on_plate.plate_id, second.model_file_id},
        own={first.model_id: ("Filamentry attached **comb.gcode.3mf** to [Plate 1]", under)},
    )
    assert attached.actor_type is ActorType.APP
    assert can_undo(attached)


def test_a_file_that_replaces_an_estimate_by_hand_says_so_and_ends_its_undo(
    importer: Importer, session_factory: Factory
) -> None:
    record = importer.one("comb.3mf", b"comb", project(plate("1")))

    with unit_of_work(session_factory) as session:
        (before,) = service.plates_for_model(session, record.model_id)
        enter(session, before.plate_id)
        assert can_undo(the_entry(session, "estimate.set"))

    importer.one("comb.3mf", b"new", project(plate("1", grams="22")), into_model(record.model_id))

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")
        assert not can_undo(the_entry(session, "estimate.set"))

    assert written_out(attached.detail) == "15.00 g black, 1 h to 22.00 g PETG, 1 h."
    assert can_undo(attached)


def test_the_same_figures_from_a_newer_file_stay(
    importer: Importer, session_factory: Factory
) -> None:
    first = importer.one("comb.3mf", b"comb", project(plate("1", grams="20")))
    target = into_model(first.model_id)
    importer.one("comb.3mf", b"other", project(plate("1", grams="22")), target)
    importer.one("comb.3mf", b"same", project(plate("1", grams="22")), target)

    with session_factory() as session:
        newest, older = entries(session, "estimate.attached")
        assert written_out(newest.detail) == "The estimate stays: 22.00 g PETG, 1 h."
        # Undoing the older one would now replace the figures of the newest file.
        assert can_undo(newest)
        assert not can_undo(older)
        assert len(entries(session, "import.read")) == 3


def test_a_plate_by_hand_that_gets_a_file_can_no_longer_be_taken_back(
    importer: Importer, session_factory: Factory
) -> None:
    with unit_of_work(session_factory) as session:
        model_id = library.create_model(session, OWNER, NewModel("Comb")).model_id
        service.create_plate(session, OWNER, NewPlate(model_id, "Plate 1", ()))

    gcode = ParsedFile(kind=ImportKind.GCODE, plates=(plate("1", has_slice=True),))
    importer.one("comb.gcode", b"gcode", gcode, into_model(model_id))

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")
        assert not can_undo(the_entry(session, "plate.added"))

    assert written_out(attached.sentence) == "Attached **comb.gcode** to [Plate 1] of [Comb]"
    assert written_out(attached.detail) == "No estimate yet."


CHOICES = [
    PartChoice("Frame", 1, PartKind.NEEDED, ("frame",)),
    PartChoice("Rail", 2, PartKind.NEEDED, ("rail",)),
]


def two_parts(importer: Importer, session_factory: Factory) -> tuple[UUID, UUID]:
    """A project with a frame on Plate 1 and two rails on Plate 2: its model and the frame."""
    file = described({"frame": ("frame", "a")}, {"rail*2": ("rail", "b")})
    record = importer.one("kit.3mf", b"kit", file)

    with unit_of_work(session_factory) as session:
        decisions.confirm_parts(session, OWNER, record.id, record.version, CHOICES)

    with session_factory() as session:
        assert can_undo(the_entry(session, "parts.linked"))
        parts = library.parts_of(session, record.model_id)

    return record.model_id, next(part.part_id for part in parts if part.name == "Frame")


def test_an_answer_that_only_changes_what_is_on_a_plate_says_so(
    importer: Importer, session_factory: Factory
) -> None:
    model_id, frame = two_parts(importer, session_factory)
    changed = described({"frame": ("frame", "a2")}, {"rail*2": ("rail", "b")}, shape="shape-2")
    record = importer.one("kit.3mf", b"kit 2", changed, into_model(model_id))

    for _ in range(2):
        with unit_of_work(session_factory) as session:
            decisions.decide_revision(
                session,
                OWNER,
                record.id,
                record.version,
                RevisionAction.NEW_REVISION,
                part_ids=[frame],
            )

    with session_factory() as session:
        newest, older = entries(session, "parts.linked")

    assert written_out(newest.sentence) == "Changed what is on [Plate 1] of [kit]"
    assert written_out(newest.detail) == "1 × [Frame] (revision v1) to 1 × [Frame] (revision v2)."
    assert can_undo(newest)
    assert not can_undo(older)


def test_other_figures_and_other_contents_from_one_file_are_one_entry(
    importer: Importer, session_factory: Factory
) -> None:
    model_id, _ = two_parts(importer, session_factory)
    more_rails = described({"frame": ("frame", "a")}, {"rail*3": ("rail", "b")})
    first, second = more_rails.plates
    sliced = first.model_copy(update={"duration_s": 3600})
    file = more_rails.model_copy(update={"plates": (sliced, second)})
    importer.one("kit.3mf", b"kit 2", file, into_model(model_id))

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")
        assert not can_undo(the_entry(session, "parts.linked"))

    assert written_out(attached.sentence) == "Attached **kit.3mf** to [Plate 1] of [kit]"
    assert written_out(attached.detail) == (
        "[Plate 1]: unknown to unknown grams, 1 h. [Plate 2]: 2 × [Rail] to 3 × [Rail]."
    )
