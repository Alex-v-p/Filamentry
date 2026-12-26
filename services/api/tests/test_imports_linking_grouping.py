"""When objects become one part by themselves, and when the owner is asked first."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.linking import PartChoice
from filamentry.library import service as library
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

LEFT_AND_RIGHT: dict[str, tuple[str, str | None]] = {
    "left": ("left", "shape-side"),
    "right*2": ("right", "shape-side"),
}


def quantities(session: Session, model_id: UUID) -> list[tuple[str | None, int]]:
    return [(part.name, part.quantity) for part in library.parts_of(session, model_id)]


def test_one_shape_under_two_names_is_asked_about(importer: Importer, session: Session) -> None:
    record = importer.one("sides.3mf", b"sides", described(LEFT_AND_RIGHT))

    assert record.question["kind"] == QuestionKind.PARTS
    [proposed] = record.question["parts"]
    assert proposed["confidence"] == "unsure"
    assert proposed["object_names"] == ["left", "right"]
    assert proposed["quantity"] == 3

    # Nothing is applied by itself: every copy stays on the plate under its own name.
    [plate] = service.plates_for_model(session, record.model_id)
    assert plate.contents == ()
    assert plate.unassigned_objects == ("left", "right", "right")


def test_the_answer_one_part_is_not_asked_again(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("sides.3mf", b"sides", described(LEFT_AND_RIGHT))

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, record.id, record.version, [], one_part=True)

    again = importer.one(
        "sides.3mf", b"sides-2", described(LEFT_AND_RIGHT), into_model(record.model_id)
    )

    assert again.question is None


def answer_left_and_right(session_factory: sessionmaker[Session], record: Any) -> None:
    choices = [
        PartChoice("Left", 1, None, ("left",)),
        PartChoice("Right", 2, None, ("right",)),
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, record.id, record.version, choices)


def copies_on_plate(session: Session, model_id: UUID) -> dict[str | None, int]:
    [plate] = service.plates_for_model(session, model_id)
    names = {part.part_id: part.name for part in library.parts_of(session, model_id)}
    refs = library.revision_refs(session, [content.revision_id for content in plate.contents])

    return {names[refs[c.revision_id].part_id]: c.copies for c in plate.contents}


@pytest.mark.parametrize("file_name", ["sides.3mf", "renamed.3mf"])
def test_an_answer_with_two_parts_survives_the_next_import(
    file_name: str,
    importer: Importer,
    session: Session,
    session_factory: sessionmaker[Session],
) -> None:
    record = importer.one("sides.3mf", b"sides", described(LEFT_AND_RIGHT))
    answer_left_and_right(session_factory, record)

    again = importer.one(
        file_name, b"sides-2", described(LEFT_AND_RIGHT), into_model(record.model_id)
    )

    assert again.question is None
    assert copies_on_plate(session, record.model_id) == {"Left": 1, "Right": 2}


def test_an_unknown_name_of_a_shape_with_two_parts_is_asked(
    importer: Importer, session: Session, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("sides.3mf", b"sides", described(LEFT_AND_RIGHT))
    answer_left_and_right(session_factory, record)
    with_a_third = {**LEFT_AND_RIGHT, "middle": ("middle", "shape-side")}

    again = importer.one(
        "sides.3mf", b"sides-2", described(with_a_third), into_model(record.model_id)
    )

    proposed = {tuple(part["object_names"]): part for part in again.question["parts"]}
    assert proposed["middle",]["confidence"] == "unsure"
    assert proposed["middle",]["existing_part_id"] is None
    assert copies_on_plate(session, record.model_id) == {"Left": 1, "Right": 2}


@pytest.mark.parametrize("first_shape", ["shape-side", None])
def test_a_new_name_is_not_taken_for_a_known_part(
    first_shape: str | None, importer: Importer, session: Session
) -> None:
    first = importer.one("left.3mf", b"left", described({"left": ("left", first_shape)}))

    both = importer.one("left.3mf", b"both", described(LEFT_AND_RIGHT), into_model(first.model_id))

    [proposed] = both.question["parts"]
    assert proposed["confidence"] == "unsure"
    assert proposed["object_names"] == ["left", "right"]
    [plate] = service.plates_for_model(session, first.model_id)
    assert plate.unassigned_objects == ("right", "right")


def test_equal_copies_of_a_new_model_are_one_part_with_that_quantity(
    importer: Importer, session: Session
) -> None:
    rails: dict[str, tuple[str, str | None]] = {"rail*4": ("rail", "shape-rail")}
    record = importer.one("rails.3mf", b"rails", described(rails, rails))

    assert record.question is None
    assert quantities(session, record.model_id) == [(None, 8)]


def test_a_later_file_leaves_the_quantity_of_a_model(importer: Importer, session: Session) -> None:
    first = importer.one("rail.3mf", b"rail", described({"rail": ("rail", "shape-rail")}))

    later = importer.one(
        "rails.3mf",
        b"rails",
        described({"rail*8": ("rail", "shape-rail")}),
        into_model(first.model_id),
    )

    assert later.question is None
    assert quantities(session, first.model_id) == [(None, 1)]


def test_a_very_long_title_is_cut_to_a_model_name(importer: Importer, session: Session) -> None:
    parsed = project(metadata={"title": "n" * 9000})
    record = importer.one("long.3mf", b"long", parsed)

    assert library.model_context(session, record.model_id).name == "n" * 300
