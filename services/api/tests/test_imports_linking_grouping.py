"""When objects become one part by themselves, and when the owner is asked first."""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, service
from filamentry.imports.attaching import QuestionKind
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
