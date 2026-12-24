from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.jobs import Job, JobStatus
from filamentry.imports import decisions, intake, service
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import (
    EstimateState,
    ImportStatus,
    ImportTarget,
    ImportTargetKind,
    PlateReadiness,
)
from filamentry.imports.models import ImportRecord, Slice, SlicerProject
from filamentry.imports.parsing.document import parse_document
from filamentry.imports.parsing.types import (
    ImportKind,
    ParsedFile,
    ParseLimits,
    ParseProblem,
    ParseRefused,
)
from filamentry.library import models as library_models
from filamentry.library import service as library
from filamentry.library.schemas_browse import PreviewState
from tests import parsing_samples as samples
from tests.test_imports_support import (
    FakeReader,
    Importer,
    LibraryNotes,
    channel,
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


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_missing_estimates_stay_unknown_and_nothing_is_ready_to_print(
    importer: Importer, session: Session
) -> None:
    record = importer.one(
        "partial.3mf",
        b"partial",
        project(
            plate("1", "Demo 1", grams="12.50", seconds=1800, has_slice=True),
            plate("2", "Demo 2"),
        ),
    )

    first, second = service.plates_for_model(session, record.model_id)
    totals = service.totals_for_model(session, record.model_id)

    assert first.readiness is PlateReadiness.ESTIMATED
    assert second.readiness is PlateReadiness.NO_ESTIMATE
    assert (second.total_grams, second.duration_s) == (None, None)
    assert totals.known_grams == Decimal("12.5")
    assert (totals.plates_without_grams, totals.complete) == (1, False)


def test_a_complete_project_totals_every_material(importer: Importer, session: Session) -> None:
    two_colours = [channel("15"), channel("5", colour="#EEEEEE", number=2)]
    record = importer.one(
        "estimated.3mf",
        b"estimated",
        project(
            plate("1", grams="12.50", seconds=1800),
            plate("2", grams="20", seconds=3600, channels=two_colours),
        ),
    )

    plates = service.plates_for_model(session, record.model_id)
    totals = service.totals_for_model(session, record.model_id)

    assert (totals.known_grams, totals.known_duration_s, totals.complete) == (
        Decimal("32.5"),
        5400,
        True,
    )
    assert [c.grams for c in plates[1].channels] == [Decimal(15), Decimal(5)]
    assert not plates[1].conflicts


def test_a_total_that_disagrees_with_its_materials_is_kept_for_review(
    importer: Importer, session: Session, tmp_path: Path
) -> None:
    """D3, "Two totals": both stay visible, and neither counts."""
    info = samples.slice_info({"1": samples.estimate("30.00", 600, ["12.00"])})
    source = samples.one_object_project(tmp_path / "a.3mf", {"Metadata/slice_info.config": info})
    parsed = parse_document(source, source.name, tmp_path, ParseLimits())
    record = importer.one("a.3mf", b"a", parsed)

    (only,) = service.plates_for_model(session, record.model_id)

    assert (only.total_grams, [one.grams for one in only.channels]) == (None, [None])
    [conflict] = only.conflicts
    assert [value.amount for value in conflict.values] == [Decimal(30), Decimal(12)]
    assert only.state is not None and only.state.state is EstimateState.INCOMPLETE


def test_an_unreadable_file_keeps_its_record_and_others_continue(
    importer: Importer, library_notes: LibraryNotes, session: Session
) -> None:
    broken, fine = importer.add(
        {
            "notes.3mf": (b"just text", ParseRefused("not_a_zip", "This is not a 3MF file.")),
            "good.3mf": (b"good", project(plate("1"))),
        }
    )

    assert importer.record(broken).status == ImportStatus.FAILED
    assert importer.record(broken).reason == "This is not a 3MF file."
    assert importer.record(broken).model_id is not None
    assert importer.record(fine).status == ImportStatus.DONE
    assert library_notes.problems == ["This is not a 3MF file."]


def test_a_reader_that_crashes_is_given_up_after_two_tries(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    record_id = importer.add({"bad.3mf": (b"bad", RuntimeError("boom"))})[0]

    with session_factory() as session, session.begin():
        job = session.scalars(select(Job)).one()
        assert job.status == JobStatus.QUEUED
        job.run_after = job.created_at

    importer.run()

    assert importer.record(record_id).status == ImportStatus.FAILED


def test_a_job_delivered_twice_makes_one_model(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    importer.add({"a.3mf": (b"a", project(plate("1", grams="5")))})

    with session_factory() as session, session.begin():
        job = session.scalars(select(Job)).one()
        job.status = JobStatus.QUEUED

    importer.run()

    with session_factory() as session:
        assert count(session, library_models.Model) == 1
        assert count(session, SlicerProject) == 1


def test_the_same_bytes_are_stored_once_and_the_owner_chooses(
    importer: Importer, session: Session, session_factory: sessionmaker[Session]
) -> None:
    parsed = project(plate("1", grams="5", seconds=60))
    first = importer.one("a.3mf", b"same", parsed)
    again = importer.one("a.3mf", b"same", None)

    assert again.status == ImportStatus.DUPLICATE
    assert again.duplicate_of_id == first.id
    assert count(session, library_models.StoredFile) == 1
    assert count(session, library_models.Model) == 1

    with session_factory() as writer, writer.begin():
        intake.keep_duplicate(writer, OWNER, writer.get_one(ImportRecord, again.id))

    importer.run()

    session.expire_all()
    assert importer.record(again.id).model_id != first.model_id
    assert count(session, library_models.StoredFile) == 1
    # Plates belong to the reference, so the second model has its own.
    assert len(service.plates_for_model(session, first.model_id)) == 1
    assert len(service.plates_for_model(session, importer.record(again.id).model_id)) == 1


def test_cancelling_a_duplicate_leaves_the_first_import_alone(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    first = importer.one("a.3mf", b"same", project(plate("1")))
    again = importer.one("a.3mf", b"same", None)

    for _ in range(2):
        with session_factory() as writer, writer.begin():
            intake.cancel_duplicate(writer, OWNER, writer.get_one(ImportRecord, again.id))

    assert importer.record(again.id).status == ImportStatus.CANCELLED
    assert importer.record(first.id).status == ImportStatus.DONE


def test_attachments_are_not_read_and_join_the_new_model(
    importer: Importer, fake_reader: FakeReader
) -> None:
    picture, model_file = importer.add(
        {
            "photo.png": (b"\x89PNG-synthetic", None),
            "a.3mf": (b"a", project(plate("1"))),
        }
    )

    assert importer.record(picture).status == ImportStatus.DONE
    assert importer.record(picture).model_id == importer.record(model_file).model_id


def test_an_export_without_meshes_asks_and_joins_the_project_dropped_with_it(
    importer: Importer, session: Session, session_factory: sessionmaker[Session]
) -> None:
    project_id, export_id = importer.add(
        {
            "bracket.3mf": (b"project", project(plate("1", "Left"), plate("2", "Right"))),
            "bracket.gcode.3mf": (
                b"export",
                export(
                    plate("1", "Left", grams="4", seconds=100, has_slice=True),
                    plate("2", "Right", grams="6", seconds=200, has_slice=True),
                ),
            ),
        }
    )
    waiting = importer.record(export_id)
    owner = importer.record(project_id)

    assert waiting.question == {"kind": QuestionKind.BELONGS_TO, "model_id": None}
    assert waiting.model_id is None

    with session_factory() as writer, writer.begin():
        candidate = writer.scalars(select(SlicerProject)).one()
        decisions.choose_owner_of_file(
            writer, OWNER, export_id, waiting.version, project_id=candidate.id
        )

    plates = service.plates_for_model(session, owner.model_id)

    assert [p.total_grams for p in plates] == [Decimal(4), Decimal(6)]
    assert count(session, library_models.Model) == 1


def test_exporting_one_plate_of_twelve_brings_figures_to_only_that_plate(
    importer: Importer, session: Session
) -> None:
    all_plates = [
        plate(f"{n:02}", f"Plate {n}", grams="10", seconds=100, has_slice=True)
        for n in range(1, 13)
    ]
    record = importer.one("nas.3mf", b"nas", project(*all_plates))
    one_sliced = [
        plate(p.slicer_plate_id, p.name, grams="11", seconds=110, has_slice=True)
        if p.slicer_plate_id == "04"
        else plate(p.slicer_plate_id, p.name)
        for p in all_plates
    ]

    importer.one("nas.gcode.3mf", b"nas-04", export(*one_sliced), into_model(record.model_id))

    plates = service.plates_for_model(session, record.model_id)

    # D3, chain 66: the file has no shape, so its figures wait beside the ones that count.
    assert [p.total_grams for p in plates] == [Decimal(10)] * 12
    assert [len(p.beside) for p in plates] == [int(n == 4) for n in range(1, 13)]
    assert count(session, Slice) == 13


def test_reslicing_the_same_shape_keeps_the_revision_and_adds_a_slice(
    importer: Importer, session: Session
) -> None:
    first = importer.one(
        "a.3mf", b"one", project(plate("1", grams="5", objects=["a"], has_slice=True))
    )
    (before,) = service.plates_for_model(session, first.model_id)
    importer.one(
        "a.3mf",
        b"two",
        project(plate("1", grams="7", objects=["a"], has_slice=True)),
        into_model(first.model_id),
    )
    session.expire_all()
    (after,) = service.plates_for_model(session, first.model_id)

    assert after.plate_id == before.plate_id
    assert after.total_grams == Decimal(7)
    assert after.contents == before.contents
    assert after.slice_id != before.slice_id
    assert count(session, library_models.Revision) == 1


def test_a_changed_shape_waits_for_the_owner_before_a_new_revision(
    importer: Importer, session: Session, session_factory: sessionmaker[Session]
) -> None:
    first = importer.one("a.3mf", b"one", project(plate("1", grams="5", objects=["a"])))
    changed = importer.one(
        "a.3mf",
        b"two",
        project(plate("1", grams="6", objects=["a"]), shape="shape-2"),
        into_model(first.model_id),
    )

    assert changed.question["kind"] == QuestionKind.NEW_REVISION
    assert count(session, library_models.Revision) == 1

    for _ in range(2):
        with session_factory() as writer, writer.begin():
            decisions.decide_revision(
                writer,
                OWNER,
                changed.id,
                changed.version,
                decisions.RevisionAction.NEW_REVISION,
                part_ids=[UUID(part_id) for part_id in changed.question["part_ids"]],
            )

    session.expire_all()
    (only,) = service.plates_for_model(session, first.model_id)
    newest = session.scalars(
        select(library_models.Revision).order_by(library_models.Revision.id.desc())
    ).first()

    assert count(session, library_models.Revision) == 2
    assert newest is not None
    assert [c.revision_id for c in only.contents] == [newest.id]
    assert only.total_grams == Decimal(6)


def test_a_gcode_without_figures_is_stored_with_nulls(
    importer: Importer, session: Session, session_factory: sessionmaker[Session]
) -> None:
    parsed = ParsedFile(kind=ImportKind.GCODE, plates=(plate("1", has_slice=True),))
    record = importer.one("a.gcode", b"; no comments", parsed)

    with session_factory() as writer, writer.begin():
        decisions.choose_owner_of_file(writer, OWNER, record.id, record.version)

    (only,) = service.plates_for_model(session, importer.record(record.id).model_id)

    assert (only.total_grams, only.duration_s) == (None, None)
    assert only.readiness is PlateReadiness.NO_ESTIMATE


def test_an_upload_target_must_exist(importer: Importer) -> None:
    missing = ImportTarget(ImportTargetKind.REVISION, revision_id=uuid4())

    with pytest.raises(Exception, match="revision"):
        importer.add({"a.3mf": (b"a", project())}, missing)


def test_tags_are_suggested_by_rule_with_a_stable_proposal(
    importer: Importer, library_notes: LibraryNotes
) -> None:
    two_colours = [channel("1"), channel("1", colour="#EEEEEE", number=2)]
    record = importer.one(
        "a.3mf", b"a", project(plate("1", grams="2", channels=two_colours), plate("2"))
    )
    importer.one("b.3mf", b"b", project(plate("1")), into_model(record.model_id))
    first_run = {(s.tag, s.proposal_id) for s in library_notes.tags[:4]}

    assert {tag for tag, _ in first_run} == {"small", "petg", "multi-colour", "multi-plate"}
    assert first_run <= {(s.tag, s.proposal_id) for s in library_notes.tags[4:]}


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("problems", "state"),
    [
        ((), PreviewState.NO_PREVIEW),
        ((ParseProblem(code="thumbnail_failed", message="No thumbnail."),), PreviewState.FAILED),
    ],
)
def test_a_read_without_a_picture_leaves_nothing_to_wait_for(
    importer: Importer,
    session_factory: sessionmaker[Session],
    problems: tuple[ParseProblem, ...],
    state: PreviewState,
) -> None:
    parsed = project(plate("1", grams="5", seconds=60)).model_copy(update={"problems": problems})

    record = importer.one("a.3mf", b"same", parsed)

    with session_factory() as session:
        [summary] = library.model_summaries(session, [record.model_id])

    assert summary.preview_state == state
