"""What the files of many models say at once, which estimate counts, and removing a model."""

import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import (
    ChannelRequirement,
    EstimateState,
    ImportStatus,
    ModelFileFacts,
    NewPlate,
    PlateContent,
)
from filamentry.imports.models import (
    Estimate,
    ImportRecord,
    Plate,
    ProjectObject,
    Slice,
    SlicerProject,
    WatchedFile,
    WatchedFolder,
)
from filamentry.imports.parsing.geometry import is_closed
from filamentry.imports.parsing.scene import Instance, build_mesh
from filamentry.imports.parsing.types import ImportKind, ParsedFile
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import NewModel, NewRevision
from tests.test_imports_support import (
    Importer,
    channel,
    export,
    fake_reader,
    importer,
    into_model,
    later_save,
    library_notes,
    plate,
    project,
)

__all__ = ["fake_reader", "importer", "library_notes"]

NOW = datetime(2026, 1, 15, 17, 16, tzinfo=UTC)


def add_model(session: Session, name: str = "Bracket") -> tuple[UUID, UUID]:
    """(model, revision)"""
    created = library.create_model(session, OWNER, NewModel(name))
    revision_id = library.add_revision(session, OWNER, NewRevision(created.part_id, "1"))

    return created.model_id, revision_id


def add_plate(
    session: Session, model_id: UUID, revision_id: UUID, grams: str = "12.5", number: str = "1"
) -> UUID:
    return imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name=f"Plate {number}",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(grams)),),
            duration_s=3600,
            slicer_plate_id=number,
        ),
    )


def facts_of(session: Session, model_id: UUID) -> ModelFileFacts:
    return imports.model_facts(session, [model_id])[model_id]


# --- What the library's filters are told --------------------------------------------------------


def filaments_of(session: Session, model_id: UUID) -> list[tuple[str | None, str | None]]:
    [summary] = library.model_summaries(session, [model_id])

    return [(one.material, one.colour_name) for one in summary.filaments]


@pytest.mark.postgres
def test_the_library_is_told_what_the_slicer_files_need(session: Session) -> None:
    model_id, revision_id = add_model(session)
    imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name="Plate 1",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(12)),),
            slicer_plate_id="1",
            provenance=Provenance.SLICER,
        ),
    )
    imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name="Plate 2",
            contents=(PlateContent(revision_id, 1),),
            channels=(
                # A colour code gets the name of the nearest swatch; 0 g isn't used.
                ChannelRequirement(1, "PLA", None, "#FFFFFF", Decimal(5)),
                ChannelRequirement(2, "TPU", "Red", None, Decimal(0)),
            ),
            slicer_plate_id="2",
            provenance=Provenance.SLICER,
        ),
    )

    assert filaments_of(session, model_id) == [("PETG", "Black"), ("PLA", "White")]


@pytest.mark.postgres
def test_grams_that_the_owner_typed_are_not_what_a_file_said(session: Session) -> None:
    model_id, revision_id = add_model(session)
    imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model_id,
            name="Plate 1",
            contents=(PlateContent(revision_id, 1),),
            channels=(ChannelRequirement(1, "PETG", "Black", None, Decimal(10)),),
            provenance=Provenance.MANUAL,
        ),
    )

    assert filaments_of(session, model_id) == []


# --- Which estimate counts ----------------------------------------------------------------------


GCODE = ParsedFile(
    kind=ImportKind.GCODE,
    plates=(plate("1", grams="20", seconds=60, has_slice=True, digest="a" * 64),),
)
TWO_COLOURS = ParsedFile(
    kind=ImportKind.GCODE,
    plates=(
        plate(
            "1",
            channels=[channel("15"), channel("5", colour="#FFFFFF", number=2)],
            has_slice=True,
        ).model_copy(update={"colour_change_waste": "probably_missing"}),
    ),
)


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("file_name", "found", "state", "waste_missing"),
    [
        (
            "sliced.3mf",
            project(plate("1", grams="20", has_slice=True)),
            EstimateState.CURRENT,
            False,
        ),
        ("project.3mf", project(plate("1", grams="20")), EstimateState.CURRENT, False),
        # C37: nothing in these files says which shape was sliced.
        ("part.gcode", GCODE, EstimateState.NOT_CONFIRMED, False),
        (
            "part.gcode.3mf",
            export(plate("1", grams="20", has_slice=True)),
            EstimateState.NOT_CONFIRMED,
            False,
        ),
        ("two.gcode", TWO_COLOURS, EstimateState.NOT_CONFIRMED, True),
        ("no-figures.3mf", project(plate("1")), None, False),
    ],
)
def test_the_file_decides_whether_its_estimate_counts(
    importer: Importer,
    session: Session,
    file_name: str,
    found: ParsedFile,
    state: EstimateState | None,
    waste_missing: bool,
) -> None:
    # A file without a shape needs a plate that it can be about.
    model_id = importer.one("part.3mf", b"project", project(plate("1"))).model_id
    found = found.model_copy(update={"saved_at": later_save()})
    importer.one(file_name, b"content", found, into_model(model_id))

    [read] = facts_of(session, model_id).plates

    assert (read.estimate_state, read.waste_missing) == (state, waste_missing)
    assert imports.estimate_states(session, [read.plate_id]) == {read.plate_id: state}


@pytest.mark.postgres
def test_an_estimate_stays_current_without_the_record_of_its_file(
    importer: Importer, session: Session
) -> None:
    found = project(plate("1", grams="20", has_slice=True))
    model_id = importer.one("sliced.3mf", b"content", found).model_id
    [read] = facts_of(session, model_id).plates
    session.execute(update(ImportRecord).values(found=None))

    # D3, E15: what the figures were made for is kept with the plate.
    assert imports.estimate_states(session, [read.plate_id]) == {
        read.plate_id: EstimateState.CURRENT
    }


@pytest.mark.postgres
def test_an_estimate_from_before_a_change_is_old_and_one_by_hand_is_current(
    session: Session,
) -> None:
    model_id, revision_id = add_model(session)
    plate_id = add_plate(session, model_id, revision_id)
    [by_hand] = facts_of(session, model_id).plates
    assert by_hand.estimate_state is EstimateState.CURRENT
    assert by_hand.estimate_provenance is Provenance.MANUAL

    part_id = library.revision_refs(session, [revision_id])[revision_id].part_id
    library.add_revision(session, OWNER, NewRevision(part_id, "2"))

    assert imports.estimate_states(session, [plate_id]) == {plate_id: EstimateState.OLD}


# --- Many models at once ------------------------------------------------------------------------


@pytest.fixture
def queries(session: Session) -> Callable[[Callable[[], Any]], int]:
    """How many statements a call sends."""

    def count(call: Callable[[], Any]) -> int:
        sent: list[str] = []

        def note(connection: Any, cursor: Any, statement: str, *_: Any) -> None:
            sent.append(statement)

        engine = session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        call()
        event.remove(engine, "before_cursor_execute", note)

        return len(sent)

    return count


@pytest.mark.postgres
def test_the_number_of_queries_does_not_grow_with_the_models(
    session: Session, queries: Callable[[Callable[[], Any]], int]
) -> None:
    model_ids = []

    for number in range(12):
        model_id, revision_id = add_model(session, f"Model {number}")
        add_plate(session, model_id, revision_id)
        model_ids.append(model_id)

    session.expire_all()
    for_one = queries(lambda: imports.model_facts(session, model_ids[:1]))
    session.expire_all()
    for_all = queries(lambda: imports.model_facts(session, model_ids))

    assert for_all == for_one <= 16


@pytest.mark.postgres
def test_a_model_without_files_has_an_answer_too(session: Session) -> None:
    model_id, _ = add_model(session)

    assert facts_of(session, model_id) == ModelFileFacts((), None, False)


@pytest.mark.postgres
def test_only_models_from_the_folder_say_that_it_is_offline(session: Session) -> None:
    from_folder, _ = add_model(session, "From the folder")
    by_hand, _ = add_model(session, "By hand")
    folder = WatchedFolder(id=1, state=FolderState.UNAVAILABLE, state_since=NOW, skipped=[])
    session.add_all([folder, watched_file(from_folder)])
    session.flush()

    assert facts_of(session, from_folder).folder_offline_since == NOW
    assert facts_of(session, by_hand).folder_offline_since is None

    folder.state = FolderState.AVAILABLE
    session.flush()
    assert facts_of(session, from_folder).folder_offline_since is None


def watched_file(
    model_id: UUID | None, path: str = "rail.3mf", state: FileState = FileState.IMPORTED
) -> WatchedFile:
    return WatchedFile(
        path=path,
        size_bytes=1,
        mtime_ns=1,
        unchanged_since=NOW,
        state=state,
        model_id=model_id,
        model_file_id=uuid4() if model_id else None,
    )


def record(
    status: ImportStatus, created_s: int, finished_s: int | None = None, **values: Any
) -> ImportRecord:
    return ImportRecord(
        batch_id=uuid4(),
        source=values.pop("source", "watched"),
        file_name="rail.3mf",
        stored_file_id=uuid4(),
        size_bytes=1,
        role="model",
        status=status,
        target_kind="new_model",
        created_at=NOW + timedelta(seconds=created_s),
        finished_at=None if finished_s is None else NOW + timedelta(seconds=finished_s),
        **values,
    )


@pytest.mark.postgres
def test_a_model_is_being_added_until_its_file_was_read(session: Session) -> None:
    model_id, _ = add_model(session)
    reading = record(ImportStatus.QUEUED, 0, target_model_id=model_id)
    session.add(reading)
    session.flush()
    assert facts_of(session, model_id).is_being_added

    reading.status = ImportStatus.DONE
    session.flush()
    assert not facts_of(session, model_id).is_being_added


@pytest.mark.postgres
def test_the_progress_of_the_folder_counts_one_run(session: Session, client: TestClient) -> None:
    url = "/api/v1/imports/progress"
    assert client.get(url).json() is None

    session.add_all(
        [
            # An earlier run: nothing was being read between it and this one.
            record(ImportStatus.DONE, 0, 10),
            record(ImportStatus.DONE, 100, 120),
            record(ImportStatus.FAILED, 110, 150),
            record(ImportStatus.PARSING, 140),
            record(ImportStatus.QUEUED, 140),
            record(ImportStatus.QUEUED, 145, source="upload"),
            watched_file(None, "next.3mf", FileState.ACCEPTED),
        ]
    )
    session.commit()

    assert client.get(url).json() == {"done": 2, "total": 5}


# --- Deleting for good --------------------------------------------------------------------------


@pytest.mark.postgres
def test_removing_a_model_takes_only_what_is_its_own(
    importer: Importer, session_factory: sessionmaker[Session]
) -> None:
    gone = importer.one("rail.3mf", b"rail", project(plate("1", grams="5", has_slice=True)))
    importer.one("rail-2.gcode", b"again", GCODE, into_model(gone.model_id))
    stays = importer.one("hook.3mf", b"hook", project(plate("1", grams="7"), shape="other"))
    waiting = importer.one("copy.3mf", b"rail", None)
    assert waiting.status == ImportStatus.DUPLICATE

    with closing(session_factory()) as session:
        session.add(watched_file(gone.model_id))
        session.flush()

        # The copy still waits for an answer, so its bytes are needed.
        assert gone.stored_file_id in imports.files_still_used(session, gone.model_id)

        imports.remove_model(session, gone.model_id, [])
        session.flush()

        assert set(session.scalars(select(Plate.model_id))) == {stays.model_id}
        assert set(session.scalars(select(SlicerProject.model_id))) == {stays.model_id}
        assert set(session.scalars(select(ImportRecord.id))) == {stays.id, waiting.id}
        assert session.get_one(ImportRecord, waiting.id).duplicate_of_id is None
        # The file is offered again at the next check.
        assert session.scalar(select(func.count()).select_from(WatchedFile)) == 0
        assert len(session.scalars(select(Estimate)).all()) == 1
        assert not session.scalars(select(Slice)).all()
        assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0


@pytest.mark.postgres
def test_a_model_that_is_still_being_read_is_not_removed(session: Session) -> None:
    model_id, _ = add_model(session)
    session.add(record(ImportStatus.PARSING, 0, target_model_id=model_id))
    session.flush()

    with pytest.raises(ConflictError) as refused:
        imports.remove_model(session, model_id, [])

    assert refused.value.code == "being_added"


# --- Holes in a mesh ----------------------------------------------------------------------------


_CORNERS = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
_CUBE = [
    *[(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5)],
    *[(0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6)],
    *[(0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)],
]


def cube(faces: list[tuple[int, int, int]] = _CUBE, noise: float = 0) -> Instance:
    """As in an STL: every triangle has its own three corners."""
    points = np.array([_CORNERS[corner] for face in faces for corner in face], dtype=np.float32)
    points = points * 33.3 + np.random.default_rng(1).uniform(-noise, noise, points.shape)
    indices = np.arange(len(points))

    return Instance(build_mesh(points, indices), np.eye(4), group=0, name="cube")


def test_a_cube_is_closed_and_without_one_triangle_it_has_a_hole() -> None:
    assert is_closed([cube()]) is True
    assert is_closed([cube(_CUBE[1:])]) is False
    assert is_closed([cube(), cube(_CUBE[1:])]) is False


def test_corners_that_were_rounded_apart_are_still_one() -> None:
    assert is_closed([cube(noise=1e-6)]) is True


def test_a_triangle_without_a_surface_is_no_hole() -> None:
    assert is_closed([cube([*_CUBE, (0, 0, 1)])]) is True


def test_a_mesh_that_is_not_checked_says_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert is_closed([]) is None

    monkeypatch.setattr("filamentry.imports.parsing.geometry.MAX_TRIANGLES_FOR_HOLES", 11)
    assert is_closed([cube()]) is None


def test_a_large_mesh_is_checked_quickly() -> None:
    """A sheet of 720,000 triangles that is folded shut."""
    size = 600
    x, y = np.meshgrid(np.arange(size), np.arange(size), indexing="ij")
    top = np.stack([x, y, np.ones_like(x)], axis=-1).reshape(-1, 3).astype(np.float64)
    corner = (x * size + y)[:-1, :-1].reshape(-1)
    faces = np.concatenate(
        [
            np.stack([corner, corner + 1, corner + size], axis=1),
            np.stack([corner + 1, corner + size + 1, corner + size], axis=1),
        ]
    )
    sheet = build_mesh(top, faces)
    began = time.monotonic()

    assert is_closed([Instance(sheet, np.eye(4), group=0, name="sheet")]) is False
    assert time.monotonic() - began < 5
