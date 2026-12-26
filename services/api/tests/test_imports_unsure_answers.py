"""No answer to another question also decides which objects are copies of one part."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import ImportTarget, ImportTargetKind
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.linking import PartChoice
from filamentry.imports.models import ProjectObject
from filamentry.imports.parsing.types import ImportKind, ParsedFile
from filamentry.library import models as library_models
from filamentry.library import service as library
from filamentry.library.contracts import FitResult
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

Objects = dict[str, tuple[str, str | None]]

LEFT: Objects = {"left": ("left", "side")}
CHANGED_LEFT: Objects = {"left": ("left", "side-2")}
RIGHT: Objects = {"right*2": ("right", "side")}
CHANGED_RIGHT: Objects = {"right*2": ("right", "side-2")}
BASE: Objects = {"base": ("base", "base-1")}
CHANGED_BASE: Objects = {"base": ("base", "base-2")}
FOOT_LIKE_BASE: Objects = {"foot*2": ("foot", "base-2")}
SECOND_BASE: Objects = {"other": ("base", "base-3")}
CAP_AND_LID: Objects = {"cap": ("cap", "round"), "lid": ("lid", "round")}
RAIL: Objects = {"rail": ("rail", "rail-1")}
EIGHT_RAILS: Objects = {"rail*8": ("rail", "rail-1")}
EIGHT_CHANGED_RAILS: Objects = {"rail*8": ("rail", "rail-2")}
EIGHT_DRIVE_RAILS: Objects = {"drive*8": ("drive rail", "rail-3")}


@dataclass(frozen=True)
class Kit:
    """A model that is already known, with one plate."""

    model_id: UUID
    project_id: UUID
    plate_id: UUID
    parts: Mapping[str, UUID]


Answer = Callable[[Session, Any, Kit], object]


def same(session: Session, record: Any, _kit: Kit) -> None:
    decisions.decide_revision(session, OWNER, record.id, record.version, RevisionAction.SAME)


def new_part(session: Session, record: Any, _kit: Kit) -> None:
    decisions.decide_revision(
        session, OWNER, record.id, record.version, RevisionAction.NEW_PART, part_name="Added"
    )


def new_revision_of(*names: str) -> Answer:
    def answer(session: Session, record: Any, kit: Kit) -> None:
        decisions.decide_revision(
            session,
            OWNER,
            record.id,
            record.version,
            RevisionAction.NEW_REVISION,
            part_ids=[kit.parts[name] for name in names],
        )

    return answer


def that_project(session: Session, record: Any, kit: Kit) -> None:
    decisions.choose_owner_of_file(
        session, OWNER, record.id, record.version, project_id=kit.project_id
    )


def that_model(session: Session, record: Any, kit: Kit) -> None:
    decisions.choose_owner_of_file(session, OWNER, record.id, record.version, model_id=kit.model_id)


def that_plate(session: Session, record: Any, kit: Kit) -> None:
    decisions.choose_owner_of_file(session, OWNER, record.id, record.version, plate_id=kit.plate_id)


def a_new_model(session: Session, record: Any, _kit: Kit) -> None:
    decisions.choose_owner_of_file(session, OWNER, record.id, record.version)


def gcode(objects: Objects) -> ParsedFile:
    """Plain G-code of these objects. It does not say which plate it is."""
    project = described(objects)
    [plate] = project.plates

    return ParsedFile(
        kind=ImportKind.GCODE,
        plates=(plate.model_copy(update={"name": None, "has_slice": True}),),
        objects=project.objects,
    )


def part_names(session: Session, model_id: UUID) -> dict[UUID, str]:
    """The unnamed part of a simple model is called "only" here."""
    return {part.part_id: part.name or "only" for part in library.parts_of(session, model_id)}


def known_kit(importer: Importer, session_factory: sessionmaker[Session], objects: Objects) -> Kit:
    """The parts are confirmed as proposed, so they are named after the objects."""
    record = importer.one("kit.3mf", b"kit", described(objects, shape="kit"))

    if record.question is not None:
        choices = [
            PartChoice(part["name"], part["quantity"], None, tuple(part["object_keys"]))
            for part in record.question["parts"]
        ]

        with session_factory() as session, session.begin():
            decisions.confirm_parts(session, OWNER, record.id, record.version, choices)

    with session_factory() as session:
        [plate] = service.plates_for_model(session, record.model_id)
        parts = {name: part_id for part_id, name in part_names(session, record.model_id).items()}

    return Kit(record.model_id, record.project_id, plate.plate_id, parts)


def give(
    importer: Importer,
    session_factory: sessionmaker[Session],
    kit: Kit,
    record: Any,
    *answers: Answer,
) -> Any:
    for answer in answers:
        assert record.question is not None

        with session_factory() as session, session.begin():
            answer(session, record, kit)

        record = importer.record(record.id)

    return record


def on_plate(session: Session, record: Any) -> tuple[dict[str, int], list[str]]:
    """Copies per part, and the unassigned objects, on the plate this file is about."""
    [plate] = [
        found
        for found in service.plates_for_model(session, record.model_id)
        if found.slicer_project_id == record.project_id
    ]
    names = part_names(session, record.model_id)
    refs = library.revision_refs(session, [content.revision_id for content in plate.contents])
    copies: Counter[str] = Counter()

    for content in plate.contents:
        copies[names[refs[content.revision_id].part_id]] += content.copies

    return dict(copies), list(plate.unassigned_objects)


@dataclass(frozen=True)
class Case:
    known: Objects
    file: Objects
    answers: tuple[Answer, ...]
    assigned: dict[str, int]
    unassigned: tuple[str, ...] = ()
    is_gcode: bool = False
    shape: str = "kit-2"  # "kit" is the shape of the known project as a whole
    is_targeted: bool = True  # False: dropped without saying which model it is for


TWO_PARTS = LEFT | BASE
# `right` has the shape of `left`, and only Base is asked about.
NEW_NAME = LEFT | RIGHT | CHANGED_BASE
# `foot` has the new shape of `base`.
CHANGED_WITH_NEW_NAME = LEFT | CHANGED_BASE | FOOT_LIKE_BASE
# Two new shapes are both called base.
TWO_SHAPES_ONE_NAME = LEFT | CHANGED_BASE | SECOND_BASE
RIGHTS = ("right", "right")

UNSURE_CASES = {
    "same": Case(TWO_PARTS, NEW_NAME, (same,), {"left": 1, "base": 1}, RIGHTS),
    "new revision": Case(
        TWO_PARTS, NEW_NAME, (new_revision_of("base"),), {"left": 1, "base": 1}, RIGHTS
    ),
    "new revision, unsure part chosen too": Case(
        TWO_PARTS, NEW_NAME, (new_revision_of("left", "base"),), {"left": 1, "base": 1}, RIGHTS
    ),
    "new part": Case(TWO_PARTS, NEW_NAME, (new_part,), {"Added": 1}, ("left", *RIGHTS)),
    "same, changed shape with a new name": Case(
        TWO_PARTS, CHANGED_WITH_NEW_NAME, (same,), {"left": 1, "base": 1}, ("foot", "foot")
    ),
    "new revision, changed shape with a new name": Case(
        TWO_PARTS,
        CHANGED_WITH_NEW_NAME,
        (new_revision_of("base"),),
        {"left": 1, "base": 1},
        ("foot", "foot"),
    ),
    "new part, changed shape with a new name": Case(
        TWO_PARTS, CHANGED_WITH_NEW_NAME, (new_part,), {"left": 1}, ("base", "foot", "foot")
    ),
    "same, one name with two shapes": Case(
        TWO_PARTS, TWO_SHAPES_ONE_NAME, (same,), {"left": 1, "base": 1}, ("base",)
    ),
    "new revision, one name with two shapes": Case(
        TWO_PARTS,
        TWO_SHAPES_ONE_NAME,
        (new_revision_of("base"),),
        {"left": 1, "base": 1},
        ("base",),
    ),
    "new part, one name with two shapes": Case(
        TWO_PARTS, TWO_SHAPES_ONE_NAME, (new_part,), {"left": 1}, ("base", "base")
    ),
    "new revision, nothing else in the file": Case(
        TWO_PARTS,
        CHANGED_BASE | FOOT_LIKE_BASE,
        (new_revision_of("base"),),
        {"base": 1},
        ("foot", "foot"),
    ),
    "new part, nothing else in the file": Case(
        TWO_PARTS, CAP_AND_LID, (new_part,), {}, ("cap", "lid")
    ),
    "same, model with one part": Case(
        LEFT, CHANGED_LEFT | CHANGED_RIGHT, (same,), {"only": 1}, RIGHTS
    ),
    "new revision, model with one part": Case(
        LEFT, CHANGED_LEFT | CHANGED_RIGHT, (new_revision_of("only"),), {"only": 1}, RIGHTS
    ),
    "new part, model with one part": Case(LEFT, CAP_AND_LID, (new_part,), {}, ("cap", "lid")),
    "same project again, not asked": Case(LEFT, LEFT | RIGHT, (), {"only": 1}, RIGHTS, shape="kit"),
    "same project again, by answer": Case(
        LEFT, LEFT | RIGHT, (that_project,), {"only": 1}, RIGHTS, shape="kit", is_targeted=False
    ),
    "new model instead of the same project": Case(
        LEFT, LEFT | RIGHT, (a_new_model,), {}, ("left", *RIGHTS), shape="kit", is_targeted=False
    ),
    # A sliced file never changes the plate (D3), so what it has more isn't on the plate.
    "sliced file, not asked": Case(LEFT, LEFT | RIGHT, (), {"only": 1}, is_gcode=True),
    "sliced file for a plate": Case(
        TWO_PARTS,
        LEFT | RIGHT | BASE,
        (that_plate,),
        {"left": 1, "base": 1},
        is_gcode=True,
        is_targeted=False,
    ),
    "project, then new revision": Case(
        TWO_PARTS,
        NEW_NAME,
        (that_project, new_revision_of("base")),
        {"left": 1, "base": 1},
        RIGHTS,
        is_targeted=False,
    ),
    "model, then same": Case(
        TWO_PARTS, NEW_NAME, (that_model, same), {"left": 1, "base": 1}, RIGHTS, is_targeted=False
    ),
    "model, then new part": Case(
        TWO_PARTS,
        NEW_NAME,
        (that_model, new_part),
        {"Added": 1},
        ("left", *RIGHTS),
        is_targeted=False,
    ),
}

TWO_PARTS_WITH_RAIL = LEFT | RAIL

CERTAIN_CASES = {
    "new model": Case(LEFT, EIGHT_RAILS, (a_new_model,), {"only": 8}, is_targeted=False),
    "same project again": Case(
        TWO_PARTS_WITH_RAIL, LEFT | EIGHT_RAILS, (), {"left": 1, "rail": 8}, shape="kit"
    ),
    "same": Case(TWO_PARTS_WITH_RAIL, LEFT | EIGHT_CHANGED_RAILS, (same,), {"left": 1, "rail": 8}),
    "new revision": Case(
        TWO_PARTS_WITH_RAIL,
        LEFT | EIGHT_CHANGED_RAILS,
        (new_revision_of("rail"),),
        {"left": 1, "rail": 8},
    ),
    "new revision, nothing else in the file": Case(
        TWO_PARTS_WITH_RAIL, EIGHT_CHANGED_RAILS, (new_revision_of("rail"),), {"rail": 8}
    ),
    "new part": Case(TWO_PARTS_WITH_RAIL, EIGHT_DRIVE_RAILS, (new_part,), {"Added": 8}),
    "sliced file for a plate": Case(
        TWO_PARTS_WITH_RAIL,
        LEFT | EIGHT_RAILS,
        (that_plate,),
        {"left": 1, "rail": 1},
        is_gcode=True,
        is_targeted=False,
    ),
}


def import_and_answer(
    case: Case, importer: Importer, session_factory: sessionmaker[Session]
) -> Any:
    kit = known_kit(importer, session_factory, case.known)
    parsed = gcode(case.file) if case.is_gcode else described(case.file, shape=case.shape)
    target = (
        into_model(kit.model_id) if case.is_targeted else ImportTarget(ImportTargetKind.NEW_MODEL)
    )

    if not case.is_targeted and not case.is_gcode:
        # Only a file that looks like a known one is asked about instead of becoming a new model.
        importer.one("lookalike.3mf", b"lookalike", described(LEFT, shape=case.shape))

    record = importer.one("kit.3mf", b"kit-2", parsed, target)

    return give(importer, session_factory, kit, record, *case.answers)


@pytest.mark.parametrize("case", UNSURE_CASES.values(), ids=UNSURE_CASES.keys())
def test_an_unsure_group_stays_a_question_after_every_answer(
    case: Case, importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    record = import_and_answer(case, importer, session_factory)

    assert on_plate(session, record) == (case.assigned, sorted(case.unassigned))
    assert record.question is not None
    assert record.question["kind"] == QuestionKind.PARTS
    assert "unsure" in {part["confidence"] for part in record.question["parts"]}


@pytest.mark.parametrize("case", CERTAIN_CASES.values(), ids=CERTAIN_CASES.keys())
def test_eight_equal_rails_are_grouped_without_another_question(
    case: Case, importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    record = import_and_answer(case, importer, session_factory)

    assert on_plate(session, record) == (case.assigned, [])
    assert record.question is None


def confirm_as_proposed(session: Session, record: Any, _kit: Kit) -> None:
    choices = [
        PartChoice(
            part["name"],
            part["quantity"],
            None,
            tuple(part["object_keys"]),
            UUID(part["existing_part_id"]) if part["existing_part_id"] else None,
        )
        for part in record.question["parts"]
    ]
    decisions.confirm_parts(session, OWNER, record.id, record.version, choices)


def confirm_one_part(session: Session, record: Any, _kit: Kit) -> None:
    decisions.confirm_parts(session, OWNER, record.id, record.version, [], one_part=True)


@pytest.mark.parametrize("confirm", [confirm_as_proposed, confirm_one_part])
def test_confirming_the_parts_uses_the_revision_the_owner_just_made(
    confirm: Answer,
    importer: Importer,
    session_factory: sessionmaker[Session],
    session: Session,
) -> None:
    kit = known_kit(importer, session_factory, LEFT)
    [first] = library.parts_of(session, kit.model_id)
    assert first.best_revision is not None
    proven = first.best_revision.revision_id
    session.rollback()

    with session_factory() as writer, writer.begin():
        writer.get_one(library_models.Revision, proven).fit = FitResult.FIT_CONFIRMED

    # Another file name and other numbers: a further project, so no object has a link yet.
    record = importer.one(
        "sides.3mf",
        b"sides",
        described(CHANGED_LEFT | CHANGED_RIGHT, shape="sides"),
        into_model(kit.model_id),
    )
    record = give(importer, session_factory, kit, record, new_revision_of("only"))
    assert on_plate(session, record) == ({}, ["left", "right", "right"])
    session.rollback()

    record = give(importer, session_factory, kit, record, confirm)
    plates = service.plates_for_model(session, kit.model_id)
    [content] = next(p for p in plates if p.slicer_project_id == record.project_id).contents

    assert record.question is None
    assert content.copies == 3
    # The objects are the new revision; the plate holds the one in use, which fits (D3, E9).
    linked = session.scalars(
        select(ProjectObject.revision_id).where(ProjectObject.project_id == record.project_id)
    ).all()
    assert proven not in linked and len(set(linked)) == 1
    assert content.revision_id == proven


def test_the_part_the_owner_just_added_is_proposed_for_its_unsure_objects(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    record = importer.one(
        "caps.3mf", b"caps", described(CAP_AND_LID, shape="caps"), into_model(kit.model_id)
    )

    record = give(importer, session_factory, kit, record, new_part, confirm_as_proposed)

    assert on_plate(session, record) == ({"Added": 2}, [])
    assert sorted(part_names(session, kit.model_id).values()) == ["Added", "base", "left"]
