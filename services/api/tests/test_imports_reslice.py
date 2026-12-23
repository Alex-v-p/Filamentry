"""What a later file may replace: revisions, plates, slices and parts that already exist."""

import io
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.imports import decisions, intake, linking, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import (
    ExternalJobHint,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
)
from filamentry.imports.models import ImportRecord, Slice, SlicerProject
from filamentry.imports.parsing.types import ImportKind, ParsedFile, ParsedPlate
from filamentry.library import models as library_models
from filamentry.library import service as library
from filamentry.library.contracts import FitResult, PartKind
from tests.test_imports_support import (
    Importer,
    described,
    export,
    fake_library,
    fake_reader,
    importer,
    into_model,
    plate,
    project,
)

__all__ = ["fake_library", "fake_reader", "importer"]

pytestmark = pytest.mark.postgres


def gcode(grams: str = "7", seconds: int = 700) -> ParsedFile:
    """Plain G-code: always one plate "1" without a name."""
    return ParsedFile(
        kind=ImportKind.GCODE,
        plates=(plate("1", grams=grams, seconds=seconds, has_slice=True),),
    )


def proven_revision_and_newer_shape(
    importer: Importer, session_factory: sessionmaker[Session]
) -> tuple[Any, UUID, UUID]:
    """v1 has a confirmed fit; v2 is the shape the project has now."""
    first = importer.one("a.3mf", b"one", project(plate("1", objects=["a"], has_slice=True)))

    with session_factory() as session, session.begin():
        v1 = session.scalars(select(library_models.Revision)).one()
        v1.fit = FitResult.FIT_CONFIRMED
        v1_id = v1.id

    changed = importer.one(
        "a.3mf",
        b"two",
        project(plate("1", objects=["a"], has_slice=True), shape="shape-2"),
        into_model(first.model_id),
    )

    with session_factory() as session, session.begin():
        decisions.decide_revision(
            session,
            OWNER,
            changed.id,
            changed.version,
            decisions.RevisionAction.NEW_REVISION,
            part_ids=[UUID(part_id) for part_id in changed.question["part_ids"]],
        )
        v2_id = session.scalars(
            select(library_models.Revision.id).where(library_models.Revision.id != v1_id)
        ).one()

    return first, v1_id, v2_id


@pytest.mark.parametrize("kind", ["project", "export"])
def test_a_reslice_of_the_newer_shape_stays_on_it_even_if_an_older_one_is_best(
    importer: Importer, session_factory: sessionmaker[Session], session: Session, kind: str
) -> None:
    first, _v1, v2 = proven_revision_and_newer_shape(importer, session_factory)
    sliced = plate("1", grams="9", seconds=90, objects=["a"], has_slice=True)
    parsed = project(sliced, shape="shape-2") if kind == "project" else export(sliced)

    later = importer.one("a.3mf", b"three", parsed, into_model(first.model_id))
    (only,) = service.plates_for_model(session, first.model_id)

    assert later.question is None
    assert [c.revision_id for c in only.contents] == [v2]
    assert only.total_grams == Decimal(9)


def test_a_part_whose_revisions_all_failed_gets_no_second_first_revision(
    importer: Importer, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = importer.one("a.3mf", b"a", project())
    listed = library.parts_of

    def without_best(*args: Any) -> Any:
        return [replace_best(part) for part in listed(*args)]

    def replace_best(part: Any) -> Any:
        return type(part)(part.part_id, part.model_id, part.name, part.quantity, part.kind, None)

    monkeypatch.setattr(library, "parts_of", without_best)
    importer.one("b.3mf", b"b", project(plate("1")), into_model(first.model_id))

    assert len(session.scalars(select(library_models.Revision)).all()) == 1


def twelve_plates() -> list[ParsedPlate]:
    return [
        plate(f"{n:02}", f"Plate {n}", grams="10", seconds=1000 * n, has_slice=True)
        for n in range(1, 13)
    ]


def test_a_plain_gcode_asks_which_plate_and_replaces_only_that_one(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    record = importer.one("nas.3mf", b"nas", project(*twelve_plates()))
    waiting = importer.one(
        "nas_plate_4.gcode", b"g4", gcode("11", 4000), into_model(record.model_id)
    )
    plates = service.plates_for_model(session, record.model_id)
    fourth = plates[3].plate_id

    assert waiting.question["kind"] == QuestionKind.BELONGS_TO
    assert waiting.question["plate_id"] == str(fourth)
    assert waiting.question["plates"][0]["reasons"] == [
        "file_name_number",
        "same_duration",
        "same_materials",
    ]
    assert [p.total_grams for p in plates] == [Decimal(10)] * 12
    session.rollback()

    with session_factory() as writer, writer.begin():
        decisions.choose_owner_of_file(writer, OWNER, waiting.id, waiting.version, plate_id=fourth)

    plates = service.plates_for_model(session, record.model_id)

    assert [p.total_grams for p in plates] == [Decimal(11 if n == 4 else 10) for n in range(1, 13)]


def test_choosing_the_project_of_a_plain_gcode_still_asks_for_the_plate(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("nas.3mf", b"nas", project(*twelve_plates()))
    waiting = importer.one("x.gcode", b"g", gcode())

    with session_factory() as writer, writer.begin():
        decisions.choose_owner_of_file(
            writer, OWNER, waiting.id, waiting.version, project_id=record.project_id
        )

    question = importer.record(waiting.id).question

    assert len(question["plates"]) == 12
    assert question["plate_id"] is None


def test_the_same_slice_as_gcode_and_as_gcode_3mf_has_the_same_figures(
    importer: Importer, session: Session
) -> None:
    record = importer.one("clip.3mf", b"clip", project(plate("1", "Clip")))
    sliced = export(plate("1", "Clip", grams="4.20", seconds=420, has_slice=True))

    for name, content, parsed in (
        ("clip.gcode.3mf", b"packed", sliced),
        ("clip.gcode", b"plain", gcode("4.20", 420)),
    ):
        importer.one(name, content, parsed, into_model(record.model_id))
        (only,) = service.plates_for_model(session, record.model_id)

        assert (only.total_grams, only.duration_s) == (Decimal("4.2"), 420)
        assert [c.grams for c in only.channels] == [Decimal("4.2")]
        session.rollback()

    assert len(session.scalars(select(Slice)).all()) == 2


def test_a_changed_rail_uploaded_to_a_revision_of_a_multi_part_model_is_asked_about(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = described({"frame": ("frame", "shape-frame"), "rail": ("rail", "shape-rail")})
    record = importer.one("kit.3mf", b"kit", kit)
    choices = [
        linking.PartChoice(p["name"], 1, PartKind.NEEDED, tuple(p["object_keys"]))
        for p in record.question["parts"]
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, record.id, record.version, choices)

    rail = next(p for p in library.parts_of(session, record.model_id) if p.name == "rail")
    assert rail.best_revision is not None
    target = ImportTarget(ImportTargetKind.REVISION, revision_id=rail.best_revision.revision_id)
    session.rollback()

    changed = importer.one("rail.stl", b"rail-2", project(shape="shape-rail-2"), target)

    assert changed.question["kind"] == QuestionKind.NEW_REVISION
    assert changed.question["part_ids"] == [str(rail.part_id)]
    assert changed.model_file_id is None


@pytest.mark.parametrize("answer", ["model", "project"])
def test_a_lookalike_is_the_best_guess_and_adds_no_second_project(
    importer: Importer, session_factory: sessionmaker[Session], answer: str
) -> None:
    first = importer.one("a.3mf", b"a", project(plate("1", "Left", grams="5")))
    waiting = importer.one("other.3mf", b"b", project(plate("1", "Left", grams="5")))

    assert waiting.question["project_id"] == str(first.project_id)

    picked = {"model_id": first.model_id} if answer == "model" else {"project_id": first.project_id}

    with session_factory() as writer, writer.begin():
        decisions.choose_owner_of_file(writer, OWNER, waiting.id, waiting.version, **picked)

    with session_factory() as session:
        assert service.totals_for_model(session, first.model_id).known_grams == Decimal(5)
        assert len(session.scalars(select(SlicerProject)).all()) == 1


def test_another_shape_put_into_a_one_part_model_by_answer_is_a_revision_question(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    first = importer.one("a.3mf", b"a", project(plate("1", objects=["a"])))
    second = importer.one("b.3mf", b"b", project(plate("1", objects=["b"]), shape="shape-b"))
    # Only a lookalike asks by itself, so the question is put here by hand.
    with session_factory() as writer, writer.begin():
        record = writer.get_one(ImportRecord, second.id)
        record.question = {"kind": QuestionKind.BELONGS_TO, "model_id": None}
        record.model_file_id = None
        record.model_id = None

    waiting = importer.record(second.id)

    with session_factory() as writer, writer.begin():
        decisions.choose_owner_of_file(
            writer, OWNER, waiting.id, waiting.version, model_id=first.model_id
        )

    assert importer.record(second.id).question["kind"] == QuestionKind.NEW_REVISION


def test_an_older_identical_payload_names_what_was_printed_then(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    old, new = "a" * 64, "b" * 64
    first = importer.one(
        "a.3mf",
        b"one",
        project(plate("1", objects=["a"], has_slice=True, printable=True, digest=old)),
    )
    (before,) = service.plates_for_model(session, first.model_id)
    session.rollback()
    changed = importer.one(
        "a.3mf",
        b"two",
        project(
            plate("1", objects=["a"], has_slice=True, printable=True, digest=new),
            shape="shape-2",
        ),
        into_model(first.model_id),
    )

    with session_factory() as writer, writer.begin():
        decisions.decide_revision(
            writer,
            OWNER,
            changed.id,
            changed.version,
            decisions.RevisionAction.NEW_REVISION,
            part_ids=[UUID(part_id) for part_id in changed.question["part_ids"]],
        )

    (match,) = service.match_candidates(session, ExternalJobHint(None, payload_sha256=old))

    assert match.exact
    assert match.slice_id == before.slice_id
    assert match.revision_ids == tuple(c.revision_id for c in before.contents)


@pytest.mark.parametrize("first_name", [None, "Body"])
def test_a_new_part_on_a_simple_model_names_the_first_one_too(
    importer: Importer,
    session_factory: sessionmaker[Session],
    session: Session,
    first_name: str | None,
) -> None:
    first = importer.one("a.3mf", b"a", project(plate("1", objects=["vase"])))
    changed = importer.one(
        "lid.3mf",
        b"lid",
        project(plate("1", objects=["lid"]), shape="shape-lid"),
        into_model(first.model_id),
    )

    assert changed.question["first_part_name"] == "vase"

    with session_factory() as writer, writer.begin():
        decisions.decide_revision(
            writer,
            OWNER,
            changed.id,
            changed.version,
            decisions.RevisionAction.NEW_PART,
            part_name="Lid",
            existing_part_name=first_name,
        )

    names = [part.name for part in library.parts_of(session, first.model_id)]

    assert names == [first_name or "vase", "Lid"]


def test_grouped_files_of_different_shapes_are_asked_about_not_merged(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    frame = importer.one("frame.stl", b"frame", project(shape="frame"))
    records = {}

    for name, shape in (("rail.stl", "rail"), ("frame.3mf", "frame")):
        with session_factory() as writer, writer.begin():
            stored = library.store_file(writer, io.BytesIO(name.encode()))
            importer.reader.results[name.encode()] = project(shape=shape)
            (record,) = intake.accept_files(
                writer, OWNER, [intake.HandedFile(name, stored)], into_model(frame.model_id)
            )
            record.grouped = True
            records[name] = record.id

        importer.run()

    rail = importer.record(records["rail.stl"])

    assert rail.question["kind"] == QuestionKind.PARTS
    assert rail.revision_id is None
    assert importer.record(records["frame.3mf"]).question is None

    choices = [
        linking.PartChoice(p["name"], 1, PartKind.NEEDED, tuple(p["object_keys"]))
        for p in rail.question["parts"]
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(writer, OWNER, rail.id, rail.version, choices)

    assert [p.name for p in library.parts_of(session, frame.model_id)] == ["frame", "rail"]


def test_a_new_slice_without_figures_makes_the_old_estimate_stale(
    importer: Importer, session: Session
) -> None:
    record = importer.one(
        "a.3mf", b"a", project(plate("1", grams="10", seconds=100, has_slice=True, printable=True))
    )
    importer.one(
        "b.gcode.3mf",
        b"b",
        export(plate("1", has_slice=True, printable=True)),
        into_model(record.model_id),
    )
    (only,) = service.plates_for_model(session, record.model_id)

    assert only.estimate_stale
    assert only.readiness.value == "estimated"


def test_a_hand_made_plate_needs_an_existing_model(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record = importer.one("a.3mf", b"a", project())

    with session_factory() as session:
        with pytest.raises(Exception, match="model"):
            service.create_plate(
                session,
                OWNER,
                NewPlate(
                    record.stored_file_id,
                    "Orphan",
                    (),
                    channels=(),
                    total_grams=Decimal(1),
                ),
            )

        with pytest.raises(Exception, match="too long"):
            service.create_plate(
                session, OWNER, NewPlate(record.model_id, "Forever", (), duration_s=2**31)
            )
