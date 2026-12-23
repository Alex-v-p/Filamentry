"""Shared helpers for the imports tests: a fake reader and stand-ins for unfinished library calls.

Files are told apart by their bytes, so a test declares what the reader "finds" in each content.
"""

import io
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.jobs import JobRegistry, Lane, run_next_job
from filamentry.imports import intake, jobs
from filamentry.imports.contracts import ImportTarget, ImportTargetKind
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import (
    ImportKind,
    ParsedChannel,
    ParsedFile,
    ParsedGeometry,
    ParsedObject,
    ParsedPlate,
    ParsedPlateObject,
    ParseRefused,
)
from filamentry.library import models as library_models
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitResult,
    ModelContext,
    PartContext,
    PartInfo,
    PartKind,
    RevisionContext,
    RevisionRef,
    TagSuggestion,
)


def channel(
    grams: str | None, material: str = "PETG", colour: str = "#111111", number: int = 1
) -> ParsedChannel:
    return ParsedChannel(
        channel=number,
        material=material,
        colour_hex=colour,
        grams=None if grams is None else Decimal(grams),
    )


def plate(
    plate_id: str,
    name: str | None = None,
    *,
    grams: str | None = None,
    seconds: int | None = None,
    channels: Sequence[ParsedChannel] | None = None,
    objects: Sequence[str] = (),
    has_slice: bool = False,
    printable: bool = False,
    digest: str | None = None,
) -> ParsedPlate:
    if channels is None:
        channels = [channel(grams)] if grams is not None else []

    return ParsedPlate(
        slicer_plate_id=plate_id,
        name=name,
        object_names=tuple(objects),
        has_slice=has_slice,
        channels=tuple(channels),
        total_grams=None if grams is None else Decimal(grams),
        duration_s=seconds,
        has_printable_payload=printable,
        payload_sha256=digest,
    )


def project(*plates: ParsedPlate, shape: str = "shape-1", **details: Any) -> ParsedFile:
    geometry = ParsedGeometry(
        size_x=Decimal(25),
        size_y=Decimal(27),
        size_z=Decimal(18),
        unit="mm",
        triangle_count=4,
        component_names=(),
        fingerprint=shape,
    )

    return ParsedFile(kind=ImportKind.PROJECT, geometry=geometry, plates=plates, **details)


def described(*plates: dict[str, tuple[str, str | None]], shape: str = "shape-1") -> ParsedFile:
    """A project whose plates hold objects, given per plate as key -> (name, shape).

    A key may end in ``*N`` for N copies on that plate.
    """
    objects: dict[str, ParsedObject] = {}
    parsed_plates = []

    for number, contents in enumerate(plates, start=1):
        on_plate = []

        for entry, (name, fingerprint) in contents.items():
            key, _, copies = entry.partition("*")
            objects[key] = ParsedObject(key=key, name=name, fingerprint=fingerprint)
            on_plate.append(ParsedPlateObject(key=key, copies=int(copies or 1)))

        parsed_plates.append(
            ParsedPlate(
                slicer_plate_id=str(number), name=f"Plate {number}", objects=tuple(on_plate)
            )
        )

    return project(*parsed_plates, shape=shape, objects=tuple(objects.values()))


def export(*plates: ParsedPlate, **details: Any) -> ParsedFile:
    return ParsedFile(kind=ImportKind.SLICED_EXPORT, plates=plates, **details)


@dataclass
class FakeReader:
    """What ``read_file`` returns per file content."""

    results: dict[bytes, ParsedFile | Exception] = field(default_factory=dict)

    def __call__(
        self, path: Path, original_name: str, output_dir: Path, limits: Any = None
    ) -> ParsedFile:
        result = self.results.get(path.read_bytes())

        if result is None:
            raise ParseRefused("unreadable", "Couldn't read this file.")

        if isinstance(result, Exception):
            raise result

        return result


@dataclass
class FakeLibrary:
    tags: list[TagSuggestion] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    missing: dict[UUID, bool] = field(default_factory=dict)


def _ref(session: Session, revision: library_models.Revision) -> RevisionRef:
    return library.revision_refs(session, [revision.id])[revision.id]


def _revisions(session: Session, part_id: UUID) -> list[library_models.Revision]:
    return list(
        session.scalars(
            select(library_models.Revision)
            .where(library_models.Revision.part_id == part_id)
            .order_by(library_models.Revision.id)
        )
    )


def _parts_of(session: Session, model_id: UUID) -> list[PartInfo]:
    parts = session.scalars(
        select(library_models.Part)
        .where(library_models.Part.model_id == model_id)
        .order_by(library_models.Part.position)
    )
    result = []

    for part in parts:
        revisions = _revisions(session, part.id)
        # As in the library: a confirmed fit outranks a newer revision.
        fitting = [r for r in revisions if r.fit == FitResult.FIT_CONFIRMED]
        best = _ref(session, (fitting or revisions)[-1]) if revisions else None
        result.append(
            PartInfo(part.id, model_id, part.name, part.quantity, PartKind(part.kind), best)
        )

    return result


def _model_context(session: Session, model_id: UUID) -> ModelContext:
    model = session.get_one(library_models.Model, model_id)
    parts = tuple(
        PartContext(
            part.part_id,
            part.name,
            part.quantity,
            part.kind,
            tuple(
                RevisionContext(_ref(session, revision), None, (), (), ())
                for revision in _revisions(session, part.part_id)
            ),
        )
        for part in _parts_of(session, model_id)
    )

    return ModelContext(model_id, model.name, None, None, None, None, None, None, (), (), (), parts)


def _rename_part(session: Session, actor: Any, part_id: UUID, name: str) -> None:
    session.get_one(library_models.Part, part_id).name = name
    session.flush()


@pytest.fixture
def fake_library(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    fake = FakeLibrary()
    replacements = {
        "parts_of": _parts_of,
        "model_context": _model_context,
        "rename_part": _rename_part,
        "record_geometry": lambda session, stored_file_id, facts: None,
        "record_parse_problem": lambda session, stored_file_id, message: fake.problems.append(
            message
        ),
        "suggest_tag": lambda session, suggestion: fake.tags.append(suggestion),
        "mark_file_missing": lambda session, model_file_id, missing: fake.missing.update(
            {model_file_id: missing}
        ),
    }

    for name, replacement in replacements.items():
        monkeypatch.setattr(library, name, replacement)

    return fake


@pytest.fixture
def fake_reader(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeReader]:
    fake = FakeReader()
    monkeypatch.setattr(reader, "read_file", fake)
    yield fake


@dataclass
class Importer:
    """Hands files in and runs the worker's parsing lane, the way the app does."""

    session_factory: sessionmaker[Session]
    reader: FakeReader

    def add(
        self,
        files: dict[str, tuple[bytes, ParsedFile | Exception | None]],
        target: ImportTarget = ImportTarget(ImportTargetKind.NEW_MODEL),
        *,
        keep_duplicates: bool = False,
    ) -> list[UUID]:
        with self.session_factory() as session, session.begin():
            handed = []

            for name, (content, parsed) in files.items():
                if parsed is not None:
                    self.reader.results[content] = parsed

                stored = library.store_file(session, io.BytesIO(content))
                handed.append(intake.HandedFile(name, stored))

            records = intake.accept_files(
                session, OWNER, handed, target, keep_duplicates=keep_duplicates
            )
            record_ids = [record.id for record in records]

        self.run()

        return record_ids

    def one(
        self,
        name: str,
        content: bytes,
        parsed: ParsedFile | Exception | None,
        target: ImportTarget = ImportTarget(ImportTargetKind.NEW_MODEL),
    ) -> Any:
        """The record as ``Any``: tests read columns that may be null in general."""
        return self.record(self.add({name: (content, parsed)}, target)[0])

    def run(self) -> None:
        registry = JobRegistry()
        jobs.register(registry)

        while run_next_job(self.session_factory, registry, Lane.PARSING):
            pass

    def record(self, record_id: UUID) -> Any:
        with self.session_factory() as session:
            return session.get_one(ImportRecord, record_id)


@pytest.fixture
def importer(
    session_factory: sessionmaker[Session], fake_reader: FakeReader, fake_library: FakeLibrary
) -> Importer:
    return Importer(session_factory, fake_reader)


def into_model(model_id: UUID) -> ImportTarget:
    return ImportTarget(ImportTargetKind.MODEL, model_id=model_id)
