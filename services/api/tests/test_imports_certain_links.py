"""Objects get a part by themselves only when that is certain; the rest is a parts question."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import ImportTarget, ImportTargetKind
from filamentry.imports.linking import PartChoice
from filamentry.library import service as library
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
)
from tests.test_imports_unsure_answers import (
    BASE,
    CHANGED_BASE,
    CHANGED_LEFT,
    CHANGED_RIGHT,
    LEFT,
    NEW_NAME,
    RIGHT,
    Kit,
    Objects,
    confirm_as_proposed,
    give,
    known_kit,
    new_part,
    new_revision_of,
    on_plate,
    part_names,
    same,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

CAPS: Objects = {"cap*2": ("cap", "cap-1")}
LID: Objects = {"lid": ("lid", "lid-1")}


def revisions_on_plate(session: Session, record: Any) -> dict[str, tuple[str, int]]:
    """Revision label and copies per part, on the plate of this file."""
    [plate] = [
        found
        for found in service.plates_for_model(session, record.model_id)
        if found.slicer_project_id == record.project_id
    ]
    names = part_names(session, record.model_id)
    refs = library.revision_refs(session, [content.revision_id for content in plate.contents])

    return {
        names[refs[content.revision_id].part_id]: (
            refs[content.revision_id].revision_label,
            content.copies,
        )
        for content in plate.contents
    }


def kit_of_one_part_per_object(
    importer: Importer, session_factory: sessionmaker[Session], objects: Objects
) -> Kit:
    """The owner splits what looks like one part."""
    record = importer.one("kit.3mf", b"kit", described(objects, shape="kit"))
    keys = [entry.partition("*")[0] for entry in objects]

    with session_factory() as session, session.begin():
        choices = [PartChoice(key, 1, None, (key,)) for key in keys]
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    with session_factory() as session:
        [plate] = service.plates_for_model(session, record.model_id)
        parts = {name: part_id for part_id, name in part_names(session, record.model_id).items()}

    return Kit(record.model_id, record.project_id, plate.plate_id, parts)


def next_version(importer: Importer, kit: Kit, objects: Objects, shape: str = "kit-2") -> Any:
    return importer.one(
        "kit.3mf", shape.encode(), described(objects, shape=shape), into_model(kit.model_id)
    )


def assert_asks_about_parts(record: Any) -> None:
    assert record.question is not None
    assert record.question["kind"] == QuestionKind.PARTS


def test_a_new_version_of_a_one_part_model_takes_no_other_shapes(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT)
    record = next_version(importer, kit, CHANGED_LEFT | CAPS | LID)

    record = give(importer, session_factory, kit, record, new_revision_of("only"))

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({"only": 1}, ["cap", "cap", "lid"])


def test_a_new_part_takes_only_one_of_two_new_shapes_and_asks_which(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    record = next_version(importer, kit, CHANGED_BASE | CAPS)

    record = give(importer, session_factory, kit, record, new_part)

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({}, ["base", "cap", "cap"])
    # The part the owner just added is proposed for the object that is no known part.
    proposed = {part["name"]: part["existing_part_id"] for part in record.question["parts"]}
    names = part_names(session, kit.model_id)
    assert {name: names[UUID(part_id)] for name, part_id in proposed.items()} == {
        "base": "base",
        "cap": "Added",
    }


def test_a_late_parts_answer_leaves_a_newer_revision_on_the_plate(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    first = next_version(importer, kit, NEW_NAME)
    first = give(importer, session_factory, kit, first, new_revision_of("base"))
    assert_asks_about_parts(first)

    newer_base: Objects = {"base": ("base", "base-9")}
    second = next_version(importer, kit, LEFT | newer_base, "kit-3")
    give(importer, session_factory, kit, second, new_revision_of("base"))
    before = revisions_on_plate(session, first)
    session.rollback()

    first = give(importer, session_factory, kit, first, confirm_as_proposed)

    assert before["base"] == ("v3", 1)
    assert revisions_on_plate(session, first) == before
    assert first.question is None


def test_one_part_with_two_new_shapes_is_asked_about(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(
        importer, session_factory, {"cap": ("cap", "round"), "lid": ("lid", "round")} | BASE
    )
    record = next_version(
        importer, kit, {"cap": ("cap", "round-2"), "lid": ("lid", "round-3")} | BASE
    )

    record = give(importer, session_factory, kit, record, new_revision_of("cap"))

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({"base": 1}, ["cap", "lid"])


def test_an_open_shape_does_not_vouch_for_itself_in_the_next_file(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, {"cap": ("cap", "round"), "lid": ("lid", "round")})
    changed: Objects = {"cap": ("cap", "round-2"), "lid": ("lid", "round-3")}
    record = next_version(importer, kit, changed)
    record = give(importer, session_factory, kit, record, new_revision_of("cap"))

    again = next_version(importer, kit, changed | BASE, "kit-3")

    assert again.question is not None
    assert on_plate(session, record) == ({}, ["cap", "lid"])


def test_two_parts_that_change_to_one_new_shape_stay_two_parts(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = kit_of_one_part_per_object(importer, session_factory, LEFT | RIGHT | BASE)
    record = next_version(importer, kit, CHANGED_LEFT | CHANGED_RIGHT | BASE)
    assert {UUID(part_id) for part_id in record.question["part_ids"]} == {
        kit.parts["left"],
        kit.parts["right"],
    }

    record = give(importer, session_factory, kit, record, new_revision_of("left", "right"))

    assert record.question is None
    assert revisions_on_plate(session, record) == {
        "left": ("v2", 1),
        "right": ("v2", 2),
        "base": ("v1", 1),
    }


def test_a_file_kept_with_one_revision_does_not_make_all_its_objects_that_part(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    base = next(p for p in library.parts_of(session, kit.model_id) if p.name == "base")
    assert base.best_revision is not None
    target = ImportTarget(ImportTargetKind.REVISION, revision_id=base.best_revision.revision_id)
    session.rollback()
    file = described(CHANGED_LEFT | CHANGED_RIGHT | CHANGED_BASE, shape="kit-2")
    record = importer.one("kit.3mf", b"kit-2", file, target)

    record = give(importer, session_factory, kit, record, same)

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({"base": 1}, ["left", "right", "right"])


def test_a_file_for_one_revision_links_only_what_is_known_to_be_it(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    base = next(p for p in library.parts_of(session, kit.model_id) if p.name == "base")
    assert base.best_revision is not None
    target = ImportTarget(ImportTargetKind.REVISION, revision_id=base.best_revision.revision_id)
    session.rollback()

    record = importer.one("more.3mf", b"more", described(LEFT | BASE | CAPS, shape="more"), target)

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({"left": 1, "base": 1}, ["cap", "cap"])


def test_a_changed_part_that_the_answer_leaves_out_is_asked_about(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    record = next_version(importer, kit, CHANGED_LEFT | CHANGED_BASE)

    record = give(importer, session_factory, kit, record, new_revision_of("base"))

    assert_asks_about_parts(record)
    assert on_plate(session, record) == ({"base": 1}, ["left"])


def test_an_older_file_does_not_put_an_older_revision_back_by_itself(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    # A further project, which remembers what the first revision looks like.
    spare = described(BASE, shape="spare")
    importer.one("spare.3mf", b"spare", spare, into_model(kit.model_id))
    record = next_version(importer, kit, LEFT | CHANGED_BASE)
    record = give(importer, session_factory, kit, record, new_revision_of("base"))
    before = revisions_on_plate(session, record)
    session.rollback()

    older = next_version(importer, kit, LEFT | BASE, "kit-as-it-was")

    assert before["base"] == ("v2", 1)
    assert older.question["kind"] == QuestionKind.NEW_REVISION
    assert older.question["part_ids"] == [str(kit.parts["base"])]
    assert revisions_on_plate(session, record) == before


@pytest.mark.parametrize("answer", [same, new_revision_of("base")])
def test_a_late_revision_answer_leaves_the_plate_of_a_newer_file(
    answer: Any, importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    waiting = next_version(importer, kit, LEFT | CHANGED_BASE)
    newer_base: Objects = {"base*3": ("base", "base-9")}
    newer = next_version(importer, kit, LEFT | newer_base, "kit-3")
    newer = give(importer, session_factory, kit, newer, new_revision_of("base"))
    before = revisions_on_plate(session, newer)
    session.rollback()

    waiting = give(importer, session_factory, kit, waiting, answer)

    assert before == {"left": ("v1", 1), "base": ("v2", 3)}
    assert revisions_on_plate(session, newer) == before
    assert waiting.project_id != newer.project_id
