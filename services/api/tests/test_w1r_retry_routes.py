"""A failed first read leaves no trace in where a file ends up (I420).

Every route of a file into the library runs with and without failed reads before the good one, and
has to end with the same files in the same places.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions, intake, service
from filamentry.imports.contracts import ImportTarget, ImportTargetKind
from filamentry.imports.linking import PartChoice
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.parsing.types import ParsedFile, ParseRefused
from filamentry.library import service as library
from tests.test_imports_reslice import gcode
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
from tests.test_imports_watched import Folder, folder

pytestmark = pytest.mark.postgres
__all__ = ["fake_reader", "folder", "importer", "library_notes"]

Factory = sessionmaker[Session]

REFUSED = ParseRefused("unreadable", "Couldn't read this file.")
FILE_NAME = "wide.3mf"
WHOLE_MODEL = "whole model"

# What a file holds. ``run`` keeps the shapes of two runs apart, so neither knows the other's.
CONTENTS: dict[str, Callable[[str], ParsedFile]] = {
    "one part": lambda run: project(plate("1", grams="5"), shape=f"{run}-wide"),
    "two parts": lambda run: described(
        {"1": ("lid", f"{run}-lid-2"), "2": ("base", f"{run}-base")}, shape=f"{run}-both"
    ),
    "a known and a new part": lambda run: described(
        {"1": ("lid", f"{run}-lid"), "2": ("hook", f"{run}-hook")}, shape=f"{run}-other"
    ),
    "a loose slice": lambda run: gcode(),
}


@dataclass(frozen=True)
class Route:
    """How a file comes in, what it holds, and what the owner answers, in this order."""

    # "new model", "model" or "version"; the last two are of the kit that is there already.
    target: str
    content: str
    answers: tuple[str, ...]
    place: str  # where the file has to end up

    # "one part", "two parts" (a lid and a base) or "two plates"
    kit: str = "one part"

    def __str__(self) -> str:
        return " - ".join([self.target, f"kit of {self.kit}", self.content, *self.answers])


UPLOADS = [
    Route("new model", "one part", (), "v1"),
    Route("new model", "two parts", (), WHOLE_MODEL),
    Route("new model", "two parts", ("is one part",), WHOLE_MODEL),
    Route("new model", "two parts", ("are these parts",), WHOLE_MODEL),
    *(
        Route(target, content, answers, place)
        for target in ("model", "version")
        for content, answers, place in [
            ("one part", ("new version",), "v2"),
            ("one part", ("new part",), "Extra v1"),
            ("one part", ("same version",), "v1"),
            ("two parts", ("new version",), WHOLE_MODEL),
            ("two parts", ("new version", "is one part"), WHOLE_MODEL),
            ("two parts", ("new version", "are these parts"), WHOLE_MODEL),
            ("two parts", ("new part",), WHOLE_MODEL),
            ("two parts", ("new part", "are these parts"), WHOLE_MODEL),
            ("two parts", ("same version",), WHOLE_MODEL),
            ("two parts", ("same version", "is one part"), WHOLE_MODEL),
        ]
    ),
    *(
        Route(target, "two parts", (answer,), WHOLE_MODEL, kit="two parts")
        for target in ("model", "version")
        for answer in ("new version", "new part", "same version")
    ),
    *(
        # Goes into the version without a question about its shape.
        Route("version", "a known and a new part", answers, WHOLE_MODEL, kit="two parts")
        for answers in [(), ("are these parts",)]
    ),
    Route("version", "a loose slice", ("this plate",), "v1", kit="two plates"),
    Route("model", "a loose slice", ("this plate",), "v1", kit="two plates"),
    Route("model", "a loose slice", ("other model",), "v1", kit="two plates"),
    Route("model", "a loose slice", ("another new model",), "v1", kit="two plates"),
]

# The watched folder knows no versions: a changed file belongs to the model of its path.
WATCHED = [route for route in UPLOADS if route.target != "version"]


@dataclass
class Library:
    """One run of a route, with models of its own."""

    client: TestClient
    importer: Importer
    folder: Folder
    session_factory: Factory
    run: str

    def upload(self, name: str, found: ParsedFile, target: ImportTarget | None = None) -> Any:
        content = f"{self.run} {name}".encode()

        if target is None:
            return self.importer.one(name, content, found)

        return self.importer.one(name, content, found, target)

    def kit_content(self, kit: str) -> ParsedFile:
        if kit == "two parts":
            return described(
                {"1": ("lid", f"{self.run}-lid"), "2": ("base", f"{self.run}-base")},
                shape=f"{self.run}-kit",
            )

        plates = [plate("1"), plate("2")] if kit == "two plates" else [plate("1")]

        return project(*plates, shape=f"{self.run}-kit")

    def retry(self, record_id: UUID) -> Any:
        with unit_of_work(self.session_factory) as session:
            intake.retry(session, OWNER, decisions.load_record(session, record_id))

        self.importer.run()

        return self.importer.record(record_id)

    def newest_record(self) -> Any:
        with self.session_factory() as session:
            return session.scalars(
                select(ImportRecord).order_by(ImportRecord.id.desc()).limit(1)
            ).one()

    def places(self, model_id: UUID) -> dict[str, list[tuple[str, str]]]:
        """Per place in the model its files, as ID and name."""
        model = self.client.get(f"/api/v1/library/models/{model_id}").json()
        places = {WHOLE_MODEL: model["files"]}

        for part in model["parts"]:
            for revision in part["revisions"]:
                places[f"{part['name'] or ''} {revision['label']}".strip()] = revision["files"]

        return {
            place: sorted((file["id"], file["display_name"]) for file in files)
            for place, files in places.items()
        }

    def answer(self, record: Any, answer: str, other_model_id: UUID) -> None:
        with unit_of_work(self.session_factory) as session:
            if answer in REVISION_ANSWERS:
                self._answer_revision(session, record, answer)
            elif answer in ("is one part", "are these parts"):
                self._answer_parts(session, record, is_one_part=answer == "is one part")
            else:
                self._answer_owner(session, record, answer, other_model_id)

    def _answer_revision(self, session: Session, record: Any, answer: str) -> None:
        assert record.question["kind"] == "new_revision"
        parts = library.parts_of(session, UUID(record.question["model_id"]))
        changed = record.question["part_ids"] or [parts[0].part_id]
        decisions.decide_revision(
            session,
            OWNER,
            record.id,
            record.version,
            REVISION_ANSWERS[answer],
            part_ids=[UUID(str(part_id)) for part_id in changed],
            part_name="Extra",
            existing_part_name="First",
        )

    def _answer_parts(self, session: Session, record: Any, *, is_one_part: bool) -> None:
        assert record.question["kind"] == "parts"
        # Two new parts, whatever was proposed.
        choices = [
            PartChoice(f"Piece {key}", 1, None, (key,))
            for proposed in record.question["parts"]
            for key in proposed["object_keys"]
        ]
        decisions.confirm_parts(
            session,
            OWNER,
            record.id,
            record.version,
            () if is_one_part else choices,
            one_part=is_one_part,
        )

    def _answer_owner(
        self, session: Session, record: Any, answer: str, other_model_id: UUID
    ) -> None:
        assert record.question["kind"] == "belongs_to"
        plate_id = None

        if answer == "this plate":
            [first, _] = service.plates_for_model(session, UUID(record.question["model_id"]))
            plate_id = first.plate_id

        decisions.choose_owner_of_file(
            session,
            OWNER,
            record.id,
            record.version,
            plate_id=plate_id,
            model_id=other_model_id if answer == "other model" else None,
        )


REVISION_ANSWERS = {
    "new version": decisions.RevisionAction.NEW_REVISION,
    "new part": decisions.RevisionAction.NEW_PART,
    "same version": decisions.RevisionAction.SAME,
}


@dataclass(frozen=True)
class Outcome:
    files: Counter[tuple[str, str, str]]  # model, place and file name of every file
    place: str  # of the file that came in
    question: str | None  # what is still open


def _follow(lib: Library, route: Route, *, is_watched: bool, failed_reads: int) -> Outcome:
    path = f"{lib.run}/{FILE_NAME}"
    other = lib.upload("hood.3mf", project(plate("1"), shape=f"{lib.run}-hood"))
    models = {"other": other.model_id}

    if route.target != "new model":
        found = lib.kit_content(route.kit)

        if is_watched:
            lib.folder.write(path, f"{lib.run} kit".encode())
            lib.importer.reader.results[f"{lib.run} kit".encode()] = found
            lib.folder.settle()
            kit = lib.newest_record()
        else:
            kit = lib.upload("kit.3mf", found)

        if route.kit == "two parts":
            _name_lid_and_base(lib, kit)

        models["kit"] = kit.model_id

    content = f"{lib.run} incoming".encode()
    found = CONTENTS[route.content](lib.run)
    first_result = REFUSED if failed_reads else found

    if is_watched:
        lib.folder.write(path, content)
        lib.importer.reader.results[content] = first_result
        lib.folder.settle()
        record = lib.newest_record()
    else:
        target = ImportTarget(ImportTargetKind.NEW_MODEL)

        if route.target == "model":
            target = into_model(models["kit"])
        elif route.target == "version":
            target = ImportTarget(
                ImportTargetKind.REVISION, revision_id=_first_version(lib, models["kit"])
            )

        record = lib.importer.one(FILE_NAME, content, first_result, target)

    failed_file_id = record.model_file_id

    for number in range(1, failed_reads + 1):
        assert record.status == "failed"
        lib.importer.reader.results[content] = found if number == failed_reads else REFUSED
        record = lib.retry(record.id)

    for answer in route.answers:
        lib.answer(record, answer, other.model_id)
        record = lib.importer.record(record.id)

    assert record.status == "done"

    if failed_reads:
        assert record.model_file_id == failed_file_id

    return _outcome(lib, record, models, is_watched=is_watched)


def _name_lid_and_base(lib: Library, kit: Any) -> None:
    with unit_of_work(lib.session_factory) as session:
        choices = [PartChoice("Lid", 1, None, ("1",)), PartChoice("Base", 1, None, ("2",))]
        decisions.confirm_parts(session, OWNER, kit.id, kit.version, choices)


def _first_version(lib: Library, model_id: UUID) -> UUID:
    model = lib.client.get(f"/api/v1/library/models/{model_id}").json()
    [first] = [part for part in model["parts"] if part["name"] in (None, "Lid")]

    return UUID(first["revisions"][0]["id"])


def _outcome(lib: Library, record: Any, models: dict[str, UUID], *, is_watched: bool) -> Outcome:
    if record.model_id not in models.values():
        models["new"] = record.model_id

    files: Counter[tuple[str, str, str]] = Counter()
    own_places = []

    for name, model_id in models.items():
        for place, in_place in lib.places(model_id).items():
            files.update((name, place, file_name) for _, file_name in in_place)
            own_places += [place for file_id, _ in in_place if file_id == str(record.model_file_id)]

    [own_place] = own_places

    if is_watched:
        with lib.session_factory() as session:
            path = f"{lib.run}/{FILE_NAME}"
            row = session.scalars(select(WatchedFile).where(WatchedFile.path == path)).one()
            assert (row.model_id, row.model_file_id) == (record.model_id, record.model_file_id)

    return Outcome(files, own_place, record.question["kind"] if record.question else None)


@pytest.mark.parametrize(
    ("route", "is_watched"),
    [
        *(pytest.param(route, False, id=f"upload - {route}") for route in UPLOADS),
        *(pytest.param(route, True, id=f"watched - {route}") for route in WATCHED),
    ],
)
def test_failed_reads_change_nothing_about_where_the_files_end_up(
    client: TestClient,
    importer: Importer,
    folder: Folder,
    session_factory: Factory,
    route: Route,
    is_watched: bool,
) -> None:
    if is_watched:
        # From here on the folder takes new files in without a preview.
        folder.write("keep.3mf", b"keep", shape="keep")
        folder.settle()
        folder.accept_all()

    # Both numbers without a run of each per route: every route costs seconds.
    number_of_failures = 2 if is_watched else 1
    smooth, failed = [
        _follow(
            Library(client, importer, folder, session_factory, run),
            route,
            is_watched=is_watched,
            failed_reads=failed_reads,
        )
        for run, failed_reads in (("smooth", 0), ("failed", number_of_failures))
    ]

    assert smooth.place == route.place
    assert failed == smooth


def test_a_reference_that_another_hand_in_uses_stays_when_a_retried_copy_moves(
    client: TestClient, importer: Importer, folder: Folder, session_factory: Factory
) -> None:
    lib = Library(client, importer, folder, session_factory, "copy")
    kit = lib.upload("kit.3mf", lib.kit_content("two plates"))
    other = lib.upload("hood.3mf", project(plate("1"), shape="hood"))
    target = into_model(kit.model_id)
    first = importer.one("part.gcode", b"slice", REFUSED, target)
    [copy_id] = importer.add({"part.gcode": (b"slice", None)}, target, keep_duplicates=True)
    assert importer.record(copy_id).model_file_id == first.model_file_id

    importer.reader.results[b"slice"] = gcode()
    lib.answer(lib.retry(copy_id), "other model", other.model_id)
    copy = importer.record(copy_id)

    assert copy.model_file_id != first.model_file_id
    assert (str(first.model_file_id), "part.gcode") in lib.places(kit.model_id)[WHOLE_MODEL]
    assert [file for files in lib.places(other.model_id).values() for file in files].count(
        (str(copy.model_file_id), "part.gcode")
    ) == 1
