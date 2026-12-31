"""Parts proposed from a file's objects, and what a later import does with the parts a model has."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, linking, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import (
    ChannelRequirement,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
    PlateContent,
)
from filamentry.imports.models import SlicerProject
from filamentry.library import service as library
from filamentry.library.contracts import PartInfo, PartKind
from tests.test_imports_support import (
    Importer,
    described,
    export,
    fake_reader,
    importer,
    into_model,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres

FRAME = ("frame", "shape-frame")
RAIL = ("rail", "shape-rail")


def rails(prefix: str) -> dict[str, tuple[str, str | None]]:
    return {f"{prefix}*2": RAIL}


CLIP = ("clip", "shape-clip")
GAUGE = ("gauge", "shape-gauge")


def kit(importer: Importer) -> Any:
    """A frame and eight rails of one shape on four plates."""
    return importer.one(
        "kit.3mf", b"kit", described({"frame": FRAME}, *[rails("rail") for _ in range(4)])
    )


def confirm(session_factory: sessionmaker[Session], record: Any) -> None:
    choices = [
        linking.PartChoice(p["name"], p["quantity"], PartKind.NEEDED, tuple(p["object_keys"]), None)
        for p in record.question["parts"]
    ]

    with session_factory() as session, session.begin():
        decisions.confirm_parts(session, OWNER, record.id, record.version, choices)


def parts_by_name(session: Session, model_id: UUID) -> dict[str, PartInfo]:
    return {part.name or "": part for part in library.parts_of(session, model_id)}


def revisions_per_plate(session: Session, model_id: UUID) -> list[set[UUID]]:
    return [
        {content.revision_id for content in plate.contents}
        for plate in service.plates_for_model(session, model_id)
    ]


def test_identical_objects_are_one_part_with_reasons_as_codes(importer: Importer) -> None:
    record = kit(importer)
    proposal = {p["name"]: p for p in record.question["parts"]}

    assert proposal["rail"]["quantity"] == 8
    assert proposal["rail"]["confidence"] == "certain"
    assert proposal["rail"]["reasons"] == [
        {"code": "same_shape", "count": 8},
        {"code": "same_name", "count": 8},
    ]
    assert proposal["frame"]["quantity"] == 1


def test_the_first_part_gets_the_confirmed_quantity_and_kind(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    record = importer.one("clips.3mf", b"clips", described({"clip*4": CLIP, "gauge": GAUGE}))
    choices = [
        linking.PartChoice("Clip", 4, PartKind.NEEDED, ("clip",)),
        linking.PartChoice("Gauge", 1, PartKind.TEST, ("gauge",)),
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, record.id, record.version, choices)

    found = parts_by_name(session, record.model_id)
    assert {(p.name, p.quantity, p.kind) for p in found.values()} == {
        ("Clip", 4, PartKind.NEEDED),
        ("Gauge", 1, PartKind.TEST),
    }


def test_a_file_with_fewer_copies_leaves_the_quantity_of_a_part(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    first = kit(importer)
    confirm(session_factory, first)
    later = importer.one(
        "more.3mf",
        b"more",
        described({"rail*2": ("rail", "shape-rail"), "clip": CLIP}, shape="more"),
        into_model(first.model_id),
    )
    proposal = {p["name"]: p for p in later.question["parts"]}

    assert (proposal["rail"]["quantity"], proposal["clip"]["quantity"]) == (8, 1)

    choices = [
        linking.PartChoice(
            "rail", None, None, ("rail",), UUID(proposal["rail"]["existing_part_id"])
        ),
        linking.PartChoice("clip", 2, None, ("clip",)),
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, later.id, later.version, choices)

    found = parts_by_name(session, first.model_id)
    assert {name: part.quantity for name, part in found.items()} == {
        "frame": 1,
        "rail": 8,
        "clip": 2,
    }


def test_one_name_with_two_shapes_is_two_parts_and_unsure(importer: Importer) -> None:
    record = importer.one(
        "a.3mf", b"a", described({"clip": ("clip", "a"), "clip-b": ("clip", "b")})
    )
    proposal = record.question["parts"]

    assert [p["name"] for p in proposal] == ["clip", "clip (2)"]
    assert {p["confidence"] for p in proposal} == {"unsure"}


def test_a_later_import_maps_by_shape_and_removes_nothing(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    first = kit(importer)
    confirm(session_factory, first)

    # The rails come back under another name; the frame is not in this file.
    later = importer.one(
        "rails.3mf",
        b"rails",
        described({"runner*2": ("runner", "shape-rail")}, shape="rails-only"),
        into_model(first.model_id),
    )
    found = parts_by_name(session, first.model_id)

    assert later.question is None
    assert set(found) == {"frame", "rail"}
    assert later.parts_not_in_file == [str(found["frame"].part_id)]

    # A separate small project: the frame plate keeps its place, the rail plate is added.
    plates = service.plates_for_model(session, first.model_id)
    frame = found["frame"].best_revision
    assert frame is not None
    assert len(plates) == 6
    assert revisions_per_plate(session, first.model_id)[0] == {frame.revision_id}
    assert later.project_id != first.project_id


def test_a_changed_object_gets_a_new_revision_of_its_part_only(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    first = kit(importer)
    confirm(session_factory, first)
    before = parts_by_name(session, first.model_id)
    session.rollback()

    new_rail = ("rail", "shape-rail-2")
    changed = importer.one(
        "kit.3mf",
        b"kit-2",
        described({"frame": FRAME}, {"rail*2": new_rail}, shape="shape-2"),
        into_model(first.model_id),
    )

    assert changed.question["kind"] == QuestionKind.NEW_REVISION
    assert changed.question["part_ids"] == [str(before["rail"].part_id)]

    with session_factory() as writer, writer.begin():
        decisions.decide_revision(
            writer,
            OWNER,
            changed.id,
            changed.version,
            decisions.RevisionAction.NEW_REVISION,
            part_ids=[before["rail"].part_id],
        )

    after = parts_by_name(session, first.model_id)
    old_rail = before["rail"].best_revision
    rail = after["rail"].best_revision
    assert old_rail is not None and rail is not None
    assert rail.revision_id != old_rail.revision_id
    assert after["frame"].best_revision == before["frame"].best_revision

    plates = service.plates_for_model(session, first.model_id)

    # D3, E9: every plate with a rail holds the revision in use, also those not in the new file.
    # "Older version" is about the figures, and these plates have none.
    assert revisions_per_plate(session, first.model_id)[1:] == [{rail.revision_id}] * 4
    assert not any(plate.holds_older_version for plate in plates)
    assert importer.record(changed.id).question is None


def test_objects_left_out_stay_unassigned_until_they_are_linked(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    record = kit(importer)
    frame_only = linking.PartChoice("frame", 1, PartKind.NEEDED, ("frame",))

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, record.id, record.version, [frame_only])

    plates = service.plates_for_model(session, record.model_id)
    assert plates[1].unassigned_objects == ("rail", "rail")
    assert plates[1].contents == ()
    assert plates[1].contents_known
    session.rollback()

    rest = linking.PartChoice("rail", 8, PartKind.NEEDED, ("rail",))

    for _ in range(2):
        with session_factory() as writer, writer.begin():
            project = writer.get_one(SlicerProject, record.project_id)
            linking.link_project(writer, OWNER, project, [rest])

    plates = service.plates_for_model(session, record.model_id)

    assert [sum(c.copies for c in p.contents) for p in plates] == [1, 2, 2, 2, 2]
    assert len(library.parts_of(session, record.model_id)) == 2


def test_a_hand_made_plate_can_have_contents_that_are_not_set(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("a.3mf", b"a", described({"frame": FRAME}))

    with session_factory() as session, session.begin():
        unknown = service.create_plate(session, OWNER, NewPlate(record.model_id, "Mystery", ()))
        known = service.create_plate(
            session,
            OWNER,
            NewPlate(
                record.model_id,
                "Frame again",
                (PlateContent(record.revision_id, 2, channels=(2,)),),
                channels=(ChannelRequirement(2, "PETG", "Black", None, None),),
            ),
        )
        found = service.plate_requirements(session, [unknown, known])

    assert not found[unknown].contents_known
    assert found[known].contents == (PlateContent(record.revision_id, 2, channels=(2,)),)
    assert found[known].total_grams is None


def test_an_export_that_only_lists_a_plate_leaves_its_contents(
    importer: Importer, session: Session
) -> None:
    record = importer.one("a.3mf", b"a", project(plate("1", objects=["a"]), plate("2")))
    revision_id = record.revision_id
    target = ImportTarget(ImportTargetKind.REVISION, revision_id=revision_id)

    importer.one("a.gcode.3mf", b"g", export(plate("1", grams="3", seconds=9), plate("2")), target)
    plates = service.plates_for_model(session, record.model_id)

    assert [len(p.contents) for p in plates] == [1, 0]
