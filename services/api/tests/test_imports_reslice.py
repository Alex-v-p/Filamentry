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
    EstimateState,
    ExternalJobHint,
    ImportTarget,
    ImportTargetKind,
    NewPlate,
)
from filamentry.imports.models import ImportRecord, Slice, SlicerProject
from filamentry.imports.parsing.types import ImportKind, ParsedFile, ParsedObject, ParsedPlate
from filamentry.library import models as library_models
from filamentry.library import service as library
from filamentry.library.contracts import FitResult, NewRevision, PartKind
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
    first, v1, v2 = proven_revision_and_newer_shape(importer, session_factory)
    sliced = plate("1", grams="9", seconds=90, objects=["a"], has_slice=True)
    parsed = project(sliced, shape="shape-2") if kind == "project" else export(sliced)

    later = importer.one("a.3mf", b"three", parsed, into_model(first.model_id))
    (only,) = service.plates_for_model(session, first.model_id)

    assert later.question is None
    # D3: a plate holds the revision in use, and figures made for another one stand beside.
    assert [c.revision_id for c in only.contents] == [v1]
    assert only.estimate_id is None
    assert [one.waits_for_revision_id for one in only.beside] == [v2]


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

    # D3, chain 66: without the tick the new figures stand beside the ones that count.
    assert [p.total_grams for p in plates] == [Decimal(10)] * 12
    assert [[one.state for one in p.beside] for p in plates] == [
        [EstimateState.NOT_CONFIRMED] if n == 4 else [] for n in range(1, 13)
    ]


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


def test_a_new_slice_without_figures_leaves_the_estimate_as_it_was(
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

    # D3: a .gcode.3mf never changes the plate, it only brings figures.
    assert not only.estimate_stale
    assert (only.total_grams, only.beside) == (Decimal(10), ())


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


FRAME = ("frame", "shape-frame")
RAIL = ("rail", "shape-rail")
RAIL_2 = ("rail", "shape-rail-2")


def confirm_proposal(
    session_factory: sessionmaker[Session], record: Any, *, one_part: bool = False
) -> None:
    """The owner accepts the proposed parts unchanged."""
    choices = [
        linking.PartChoice(
            p["name"],
            p["quantity"],
            PartKind.NEEDED,
            tuple(p["object_keys"]),
            UUID(p["existing_part_id"]) if p["existing_part_id"] else None,
        )
        for p in record.question["parts"]
    ]

    with session_factory() as writer, writer.begin():
        decisions.confirm_parts(
            writer, OWNER, record.id, record.version, choices, one_part=one_part
        )


def answer_new_revision(session_factory: sessionmaker[Session], record: Any) -> None:
    with session_factory() as writer, writer.begin():
        decisions.decide_revision(
            writer,
            OWNER,
            record.id,
            record.version,
            decisions.RevisionAction.NEW_REVISION,
            part_ids=[UUID(part_id) for part_id in record.question["part_ids"]],
        )


def confirmed_kit(
    importer: Importer,
    session_factory: sessionmaker[Session],
    *plates: dict[str, tuple[str, str | None]],
) -> Any:
    record = importer.one("kit.3mf", b"kit", described(*plates, shape="kit"))
    confirm_proposal(session_factory, record)

    return record


def revision_of(session: Session, model_id: UUID, part_name: str) -> UUID:
    """The part's best revision."""
    part = next(p for p in library.parts_of(session, model_id) if p.name == part_name)
    assert part.best_revision is not None

    return part.best_revision.revision_id


def on_plates(session: Session, model_id: UUID) -> list[set[UUID]]:
    return [
        {content.revision_id for content in found.contents}
        for found in service.plates_for_model(session, model_id)
    ]


def to_revision(revision_id: UUID) -> ImportTarget:
    return ImportTarget(ImportTargetKind.REVISION, revision_id=revision_id)


def test_confirming_parts_unchanged_keeps_the_newer_shape_of_a_known_part(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = confirmed_kit(importer, session_factory, {"frame": FRAME}, {"rail": RAIL})
    v1 = revision_of(session, kit.model_id, "rail")
    session.rollback()

    with session_factory() as writer, writer.begin():
        writer.get_one(library_models.Revision, v1).fit = FitResult.FIT_CONFIRMED

    changed = importer.one(
        "kit.3mf",
        b"kit-2",
        described({"frame": FRAME}, {"rail": RAIL_2}, shape="kit-2"),
        into_model(kit.model_id),
    )
    answer_new_revision(session_factory, changed)
    before = on_plates(session, kit.model_id)
    session.rollback()

    with_lid = importer.one(
        "kit.3mf",
        b"kit-3",
        described({"frame": FRAME}, {"rail": RAIL_2}, {"lid": ("lid", "shape-lid")}, shape="kit-3"),
        into_model(kit.model_id),
    )
    assert with_lid.question["kind"] == QuestionKind.PARTS
    confirm_proposal(session_factory, with_lid)

    assert revision_of(session, kit.model_id, "rail") == v1
    assert before[1] == {v1}  # the revision in use, because it fits
    assert on_plates(session, kit.model_id)[:2] == before


def test_calling_everything_one_part_keeps_the_newer_shape(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    first, v1, _v2 = proven_revision_and_newer_shape(importer, session_factory)
    # The shape of "a" is not known in these files, so the owner first says it did not change.
    peg = importer.one(
        "a.3mf",
        b"three",
        described({"a": ("a", None), "peg": ("peg", "shape-peg")}, shape="shape-3"),
        into_model(first.model_id),
    )

    with session_factory() as writer, writer.begin():
        decisions.decide_revision(writer, OWNER, peg.id, peg.version, decisions.RevisionAction.SAME)

    peg = importer.record(peg.id)
    assert peg.question["kind"] == QuestionKind.PARTS
    confirm_proposal(session_factory, peg, one_part=True)

    # The plate holds the revision in use (D3, E9), and that one fits.
    assert on_plates(session, first.model_id) == [{v1}]


def test_gcode_for_a_revision_that_is_on_no_plate_replaces_no_other_plate(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = confirmed_kit(importer, session_factory, {"frame": FRAME}, {"rail": RAIL})
    before = on_plates(session, kit.model_id)
    rail = next(p for p in library.parts_of(session, kit.model_id) if p.name == "rail")
    session.rollback()

    with session_factory() as writer, writer.begin():
        rail_2 = library.add_older_revision(
            writer, OWNER, NewRevision(part_id=rail.part_id, label="rail v2")
        )

    later = importer.one("rail_v2.gcode", b"g", gcode(), to_revision(rail_2))
    plates = service.plates_for_model(session, kit.model_id)

    assert later.question is None
    # The new plate holds the rail in use; its figures wait for the other one.
    assert on_plates(session, kit.model_id) == [*before, before[1]]
    assert [p.total_grams for p in plates] == [None, None, None]
    assert [one.waits_for_revision_id for one in plates[2].beside] == [rail_2]


def test_gcode_for_one_part_of_a_shared_plate_is_asked_about(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = confirmed_kit(importer, session_factory, {"frame": FRAME, "rail": RAIL})
    rail = revision_of(session, kit.model_id, "rail")
    session.rollback()

    waiting = importer.one("rail.gcode", b"g", gcode(), to_revision(rail))
    (only,) = service.plates_for_model(session, kit.model_id)

    assert waiting.question["kind"] == QuestionKind.BELONGS_TO
    assert [p["plate_id"] for p in waiting.question["plates"]] == [str(only.plate_id)]
    assert only.slice_id is None


@pytest.mark.parametrize("is_export", [False, True])
@pytest.mark.parametrize("plate_name", ["Spare rail", "Plate 1"])
def test_a_file_with_one_of_a_plates_objects_is_a_further_project(
    importer: Importer,
    session_factory: sessionmaker[Session],
    session: Session,
    plate_name: str,
    is_export: bool,
) -> None:
    kit = confirmed_kit(importer, session_factory, {"frame": FRAME, "rail": RAIL})
    (before,) = service.plates_for_model(session, kit.model_id)
    rail = revision_of(session, kit.model_id, "rail")
    session.rollback()

    sliced = plate("1", plate_name, grams="3", seconds=30, objects=["rail"], has_slice=True)
    spare = (
        export(sliced)
        if is_export
        else project(
            sliced,
            shape="spare",
            objects=(ParsedObject(key="rail", name="rail", fingerprint="shape-rail"),),
        )
    )
    later = importer.one("spare_rail.3mf", b"spare", spare, into_model(kit.model_id))
    first, second = service.plates_for_model(session, kit.model_id)

    assert later.question is None
    assert later.project_id != kit.project_id
    assert first == before
    assert [c.revision_id for c in second.contents] == [rail]
    assert session.get_one(SlicerProject, kit.project_id).fingerprint == "kit"


def test_a_file_with_some_of_the_plates_is_a_further_project(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = confirmed_kit(importer, session_factory, {"rail": RAIL}, {"frame": FRAME})

    later = importer.one(
        "spare_rail.3mf",
        b"spare",
        described({"rail": RAIL}, shape="spare"),
        into_model(kit.model_id),
    )

    assert later.question is None
    assert later.project_id != kit.project_id
    assert session.get_one(SlicerProject, kit.project_id).fingerprint == "kit"


def test_the_whole_kit_is_no_new_version_of_a_spare_part_project(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    kit = confirmed_kit(importer, session_factory, {"frame": FRAME, "rail": RAIL})
    importer.one(
        "spare_rail.3mf",
        b"spare",
        described({"rail": RAIL}, shape="spare"),
        into_model(kit.model_id),
    )

    changed = importer.one(
        "kit_v2.3mf",
        b"kit-2",
        described({"frame": FRAME, "rail": RAIL_2}, shape="kit-2"),
        into_model(kit.model_id),
    )

    assert changed.question["kind"] == QuestionKind.NEW_REVISION
    assert changed.question["project_id"] == str(kit.project_id)


def sliced_then_changed_without_a_slice(
    importer: Importer, session_factory: sessionmaker[Session], digest: str
) -> tuple[Any, UUID]:
    """The plate holds v2, while its current slice is still the one of v1."""
    sliced = plate("1", objects=["a"], has_slice=True, printable=True, digest=digest)
    first = importer.one("a.3mf", b"one", project(sliced))
    v1 = first.revision_id
    changed = importer.one(
        "a.3mf",
        b"two",
        project(plate("1", objects=["a"]), shape="shape-2"),
        into_model(first.model_id),
    )
    answer_new_revision(session_factory, changed)

    return first, v1


def test_a_current_slice_names_what_it_printed_after_an_unsliced_change(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    digest = "a" * 64
    first, v1 = sliced_then_changed_without_a_slice(importer, session_factory, digest)

    (match,) = service.match_candidates(session, ExternalJobHint(None, payload_sha256=digest))

    assert on_plates(session, first.model_id) != [{v1}]
    assert match.exact
    assert match.revision_ids == (v1,)


def test_a_current_slice_with_unknown_contents_is_no_exact_match_once_the_plate_has_some(
    importer: Importer, session_factory: sessionmaker[Session], session: Session
) -> None:
    digest = "a" * 64
    sliced_then_changed_without_a_slice(importer, session_factory, digest)

    with session_factory() as writer, writer.begin():
        writer.scalars(select(Slice)).one().contents = None

    (match,) = service.match_candidates(session, ExternalJobHint(None, payload_sha256=digest))

    assert not match.exact


def link_object(
    session_factory: sessionmaker[Session], project_id: UUID, key: str, part_name: str
) -> None:
    choice = linking.PartChoice(part_name, 1, PartKind.NEEDED, (key,))

    with session_factory() as writer, writer.begin():
        linking.link_project(writer, OWNER, writer.get_one(SlicerProject, project_id), [choice])


@pytest.mark.parametrize("changed_since", [False, True])
def test_a_corrected_part_reaches_the_current_slice_only_if_the_shape_is_the_same(
    importer: Importer,
    session_factory: sessionmaker[Session],
    session: Session,
    changed_since: bool,
) -> None:
    digest = "a" * 64
    sliced = plate("1", objects=["frame"], has_slice=True, printable=True, digest=digest)
    kit = importer.one("kit.3mf", b"kit", project(sliced, plate("2", objects=["rail"])))
    confirm_proposal(session_factory, kit)
    frame = revision_of(session, kit.model_id, "frame")
    session.rollback()

    if changed_since:
        unsliced = project(
            plate("1", objects=["frame"]), plate("2", objects=["rail"]), shape="shape-2"
        )
        changed = importer.one("kit.3mf", b"kit-2", unsliced, into_model(kit.model_id))

        with session_factory() as writer, writer.begin():
            decisions.decide_revision(
                writer, OWNER, changed.id, changed.version, decisions.RevisionAction.SAME
            )

    link_object(session_factory, kit.project_id, "frame", "rail")
    rail = revision_of(session, kit.model_id, "rail")
    (match,) = service.match_candidates(session, ExternalJobHint(None, payload_sha256=digest))

    assert on_plates(session, kit.model_id)[0] == {rail}
    assert match.exact
    assert match.revision_ids == ((frame,) if changed_since else (rail,))
