"""Shared helpers for the imports tests: a fake reader in front of the real library.

Files are told apart by their bytes, so a test declares what the reader "finds" in each content.
"""

import io
import itertools
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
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
    ParsedMoment,
    ParsedObject,
    ParsedPlate,
    ParsedPlateObject,
    ParseRefused,
)
from filamentry.library import service as library
from filamentry.library.contracts import TagSuggestion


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
    seconds: int | None = 3600,
    channels: Sequence[ParsedChannel] | None = None,
    objects: Sequence[str] = (),
    has_slice: bool = False,
    printable: bool = False,
    digest: str | None = None,
    settings: dict[str, str] | None = None,
) -> ParsedPlate:
    """``seconds`` only counts for a plate with grams: figures without a time are incomplete."""
    if channels is None:
        channels = [channel(grams)] if grams is not None else []

    return ParsedPlate(
        slicer_plate_id=plate_id,
        name=name,
        object_names=tuple(objects),
        objects=tuple(
            ParsedPlateObject(key=key, copies=copies) for key, copies in Counter(objects).items()
        ),
        has_slice=has_slice,
        channels=tuple(channels),
        total_grams=None if grams is None else Decimal(grams),
        duration_s=seconds if channels or grams is not None else None,
        has_printable_payload=printable,
        payload_sha256=digest,
        settings=settings or {},
    )


# Each project is saved later than the one before, so its save date says that it is the newest.
_save_times = itertools.count()
_FIRST_SAVE = datetime(2026, 1, 1, tzinfo=UTC)


def later_save() -> ParsedMoment:
    at = _FIRST_SAVE + timedelta(seconds=next(_save_times))

    return ParsedMoment(day=at.date(), at=at)


def project(*plates: ParsedPlate, shape: str = "shape-1", **details: Any) -> ParsedFile:
    details.setdefault("saved_at", later_save())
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


def described(*plates: Mapping[str, tuple[str, str | None]], shape: str = "shape-1") -> ParsedFile:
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
        self, path: Path, original_name: str, output_dir: Path, limits: Any = None, **_: Any
    ) -> ParsedFile:
        result = self.results.get(path.read_bytes())

        if result is None:
            raise ParseRefused("unreadable", "Couldn't read this file.")

        if isinstance(result, Exception):
            raise result

        return result


@dataclass
class LibraryNotes:
    tags: list[TagSuggestion] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    missing: dict[UUID, bool] = field(default_factory=dict)


@pytest.fixture
def library_notes(monkeypatch: pytest.MonkeyPatch) -> LibraryNotes:
    """The real library, which also notes what the imports module told it."""
    fake = LibraryNotes()
    suggest_tag = library.suggest_tag
    record_parse_problem = library.record_parse_problem
    mark_file_missing = library.mark_file_missing

    def noted_tag(session: Session, suggestion: TagSuggestion) -> bool:
        fake.tags.append(suggestion)

        return suggest_tag(session, suggestion)

    def noted_problem(session: Session, stored_file_id: UUID, message: str) -> None:
        fake.problems.append(message)
        record_parse_problem(session, stored_file_id, message)

    def noted_missing(
        session: Session, model_file_id: UUID, missing: bool, *, record_event: bool = True
    ) -> None:
        fake.missing[model_file_id] = missing
        mark_file_missing(session, model_file_id, missing, record_event=record_event)

    monkeypatch.setattr(library, "suggest_tag", noted_tag)
    monkeypatch.setattr(library, "record_parse_problem", noted_problem)
    monkeypatch.setattr(library, "mark_file_missing", noted_missing)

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
    session_factory: sessionmaker[Session], fake_reader: FakeReader, library_notes: LibraryNotes
) -> Importer:
    return Importer(session_factory, fake_reader)


def into_model(model_id: UUID) -> ImportTarget:
    return ImportTarget(ImportTargetKind.MODEL, model_id=model_id)
