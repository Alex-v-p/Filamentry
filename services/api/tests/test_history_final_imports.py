"""What the history says about files: their shapes, their plates and which figures count."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER, ActorType
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import ChannelRequirement, LastPrint, NewPlate
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.linking import PartChoice
from filamentry.imports.parsing.types import (
    FileContainer,
    ImportKind,
    ParsedFile,
    ParsedObject,
)
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewPart, PartKind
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


def test_figures_that_are_not_the_slicers_and_not_typed_are_other_figures(
    importer: Importer, session_factory: Factory
) -> None:
    record = importer.one("comb.3mf", b"comb", project(plate("1", grams="20", seconds=3600)))

    with unit_of_work(session_factory) as session:
        (known,) = service.plates_for_model(session, record.model_id)
        black = ChannelRequirement(1, "PETG", "Black", None, Decimal("19"))
        printed = LastPrint(uuid4(), (black,), 3600, started_at=utc_now())
        service.record_last_print(session, known.plate_id, printed)
        [earlier_print] = [
            one.summary.estimate_id
            for one in service.figure_sets(session, [known.plate_id])[known.plate_id]
            if one.summary.origin == "last_print"
        ]

        for _ in range(2):
            service.accept_estimate(session, OWNER, earlier_print)

        chosen = the_entry(session, "estimate.accepted")

    under = "20.00 g PETG, 1 h to 19.00 g black, 1 h."
    check_entry(
        chosen,
        reads="Chose other figures for [Plate 1] of [comb]",
        under=under,
        own={record.model_id: ("You chose other figures for [Plate 1]", under)},
    )


# --- A file that is attached to a plate ---------------------------------------------------------


def _model_with_plate(session_factory: Factory) -> tuple[UUID, UUID]:
    with unit_of_work(session_factory) as session:
        model_id = library.create_model(session, OWNER, NewModel("Comb")).model_id

        return model_id, service.create_plate(session, OWNER, NewPlate(model_id, "Plate 1", ()))


def test_a_file_without_figures_leaves_the_estimate_as_it_was(
    importer: Importer, session_factory: Factory
) -> None:
    model_id, plate_id = _model_with_plate(session_factory)

    with unit_of_work(session_factory) as session:
        enter(session, plate_id)

    target = into_model(model_id)

    # The second one replaces the first as the file of the plate, and still changes no figure.
    for content in (b"one", b"two"):
        gcode = ParsedFile(
            kind=ImportKind.GCODE, plates=(plate("1", has_slice=True, digest=str(content)),)
        )
        importer.one(f"{content.decode()}.gcode", content, gcode, target)

    with session_factory() as session:
        second, first = entries(session, "estimate.attached")

    for entry, name in ((first, "one"), (second, "two")):
        assert written_out(entry.sentence) == f"Attached **{name}.gcode** to [Plate 1] of [Comb]"
        assert written_out(entry.detail) == "The estimate stays: 15.00 g black, 1 h."

    assert can_undo(second) and not can_undo(first)


def test_a_plate_the_owner_picks_is_attached_by_him(
    importer: Importer, session_factory: Factory
) -> None:
    model_id, plate_id = _model_with_plate(session_factory)

    with unit_of_work(session_factory) as session:
        service.create_plate(session, OWNER, NewPlate(model_id, "Plate 2", ()))

    gcode = ParsedFile(kind=ImportKind.GCODE, plates=(plate("1", has_slice=True),))
    record = importer.one("comb.gcode", b"gcode", gcode, into_model(model_id))

    with unit_of_work(session_factory) as session:
        decisions.choose_owner_of_file(session, OWNER, record.id, record.version, plate_id=plate_id)

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")

    assert attached.actor_type is ActorType.OWNER
    assert written_out(attached.detail) == "No estimate yet."


def test_a_file_for_several_plates_says_it_per_plate(
    importer: Importer, session_factory: Factory
) -> None:
    # The sliced file holds the shapes and the same settings, so its figures count at once.
    walls = {"walls": "3"}
    two_plates = project(plate("1", grams="20", settings=walls), plate("2"))
    record = importer.one("comb.3mf", b"comb", two_plates)
    sliced = project(
        plate("1", grams="22", has_slice=True, settings=walls),
        plate("2", has_slice=True),
        container=FileContainer.SLICED_3MF,
    )
    importer.one("comb.gcode.3mf", b"sliced", sliced, into_model(record.model_id))

    with session_factory() as session:
        attached = the_entry(session, "estimate.attached")

    assert written_out(attached.sentence) == (
        "Attached **comb.gcode.3mf** to [Plate 1] and [Plate 2] of [comb]"
    )
    assert written_out(attached.detail) == (
        "[Plate 1]: 20.00 g PETG, 1 h to 22.00 g PETG, 1 h. [Plate 2]: no estimate yet."
    )


# --- Shapes that are linked to parts ------------------------------------------------------------


def test_shapes_that_find_their_part_by_themselves_are_linked_by_the_app(
    importer: Importer, session_factory: Factory
) -> None:
    shapes = described({"frame": ("frame", "a"), "rail": ("rail", "b")}).objects
    record = importer.one("kit.3mf", b"kit", project(objects=shapes))
    choices = [
        PartChoice("Frame", 1, PartKind.NEEDED, ("frame",)),
        PartChoice("Rail", 1, PartKind.NEEDED, ("rail",)),
    ]

    with unit_of_work(session_factory) as session:
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    spare = project(objects=shapes[1:], shape="shape-2")
    importer.one("spare.3mf", b"spare", spare, into_model(record.model_id))

    with session_factory() as session:
        by_itself, by_owner = entries(session, "parts.linked")

    assert by_owner.actor_type is ActorType.OWNER
    assert by_itself.actor_type is ActorType.APP
    assert can_undo(by_itself)
    check_entry(
        by_itself,
        reads="Linked shapes of **spare.3mf** to 1 part of [kit]",
        under="[Rail]",
        own={record.model_id: ("Filamentry linked shapes of **spare.3mf** to 1 part", "[Rail]")},
    )


def _loose_mesh(name: str) -> ParsedFile:
    """An STL: one shape, and no plates that say what it is of."""
    return ParsedFile(
        kind=ImportKind.PLAIN_MESH,
        geometry=project(shape=name).geometry,
        objects=(ParsedObject(key=name, name=name, fingerprint=name),),
    )


@pytest.mark.parametrize("action", [RevisionAction.NEW_PART, RevisionAction.NEW_REVISION])
def test_a_file_that_became_a_new_part_or_revision_is_not_linked_to_it_once_more(
    importer: Importer, session_factory: Factory, action: RevisionAction
) -> None:
    first = importer.one("a.stl", b"a", _loose_mesh("a"))
    asked = importer.one("b.stl", b"b", _loose_mesh("b"), into_model(first.model_id))
    assert asked.question["kind"] == QuestionKind.NEW_REVISION

    with unit_of_work(session_factory) as session:
        [first_part] = library.parts_of(session, first.model_id)

        if action is RevisionAction.NEW_REVISION:
            # The only part of a model is never named, so there have to be two.
            library.rename_part(session, OWNER, first_part.part_id, "Frame")
            library.add_part(session, OWNER, NewPart(first.model_id, "Rail"))

        decisions.decide_revision(
            session,
            OWNER,
            asked.id,
            asked.version,
            action,
            part_ids=[first_part.part_id] if action is RevisionAction.NEW_REVISION else [],
            part_name="Lid" if action is RevisionAction.NEW_PART else None,
        )

    with session_factory() as session:
        assert entries(session, "parts.linked") == []
        assert entries(session, "revision.added")
        assert "Added **b.stl** to [a]" in {
            written_out(entry.sentence) for entry in entries(session, "file.attached")
        }
