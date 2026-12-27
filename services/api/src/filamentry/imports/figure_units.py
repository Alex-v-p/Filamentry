"""E23 of docs/design/D3.md: another unit for an STL, read in the background.

The owner says what the numbers of the file mean, or takes that back. Until the shape was read in
that unit every plate stays as it was. Each run looks for itself which unit counts, so it doesn't
matter in which order the jobs run, or how often.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.jobs import JobCancelled, JobContext, JobReleased, is_lost_run
from filamentry.core.settings import get_settings
from filamentry.imports import (
    figure_facts,
    figure_files,
    figure_unit_queue,
    figure_unit_reading,
    locks,
    shape_matches,
    shapes,
)
from filamentry.imports.adding import UNDO_S
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.figure_unit_queue import MAX_ATTEMPTS
from filamentry.imports.figure_unit_reading import KnownShape, ShapeInUnit
from filamentry.imports.figures.facts import PlateObject
from filamentry.imports.models import ImportRecord, Shape
from filamentry.imports.parsing.types import (
    ParsedFile,
    ParsedObject,
    ParseLimits,
    ParseRefused,
)
from filamentry.imports.shape_matches import Candidate, Match
from filamentry.library import service as library
from filamentry.library.contracts import SizeUnit
from filamentry.library.units import unit_choices

logger = logging.getLogger(__name__)

# Nothing may change while "Undo" stands in the message right after adding: it would be refused.
_AFTER_ADDING = timedelta(seconds=UNDO_S + 2)


@dataclass(frozen=True)
class _Stl:
    """The file that gave a revision its shape, and the unit that counts for it."""

    model_id: UUID
    model_file_id: UUID
    stored_file_id: UUID
    file_name: str
    parsed: ParsedFile
    unit: SizeUnit | None

    @property
    def is_read_as_mm(self) -> bool:
        """The shape of the first read counts: "I don't know" is compared as mm too."""
        return self.unit in (None, SizeUnit.MM, SizeUnit.UNKNOWN)


def read_in_unit_job(context: JobContext, payload: Mapping[str, Any]) -> None:
    revision_id = UUID(payload["revision_id"])

    with unit_of_work(context.session_factory) as session:
        stl = _stl_of(session, revision_id)

        if stl is None or _waits_for_undo(session, stl, revision_id):
            return

    found = None if stl.is_read_as_mm else _read(context, stl)

    with unit_of_work(context.session_factory) as session:
        try:
            locks.lock_model(session, stl.model_id)
        except ConflictError, NotFoundError:
            # Deleted since.
            return

        # Another unit or another file has a job of its own.
        if _stl_of(session, revision_id) != stl or _waits_for_undo(session, stl, revision_id):
            return

        figure_files.shape_in_unit(
            session, APP, revision_id, stl.model_file_id, _objects(session, stl, found)
        )


def _stl_of(session: Session, revision_id: UUID) -> _Stl | None:
    model_file_id = shapes.giving_file(session, revision_id)
    record = figure_files.record_of(session, model_file_id) if model_file_id else None

    if model_file_id is None or record is None or record.model_id is None:
        return None

    parsed = ParsedFile.model_validate(record.found)

    if not figure_unit_queue.names_no_unit(parsed) or len(parsed.objects) != 1:
        return None

    return _Stl(
        record.model_id,
        model_file_id,
        record.stored_file_id,
        record.file_name,
        parsed,
        unit_choices(session, [revision_id]).get(revision_id),
    )


def _waits_for_undo(session: Session, stl: _Stl, revision_id: UUID) -> bool:
    """Comes back when adding a file to the model can't be undone any more."""
    added_at: datetime | None = session.scalar(
        select(ImportRecord.added_at)
        .where(ImportRecord.model_id == stl.model_id, ImportRecord.added_before.is_not(None))
        .order_by(ImportRecord.added_at.desc())
        .limit(1)
    )

    if added_at is None or added_at + _AFTER_ADDING <= utc_now():
        return False

    figure_unit_queue.read_in_unit_later(session, [revision_id], run_after=added_at + _AFTER_ADDING)

    return True


# --- Reading --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Found:
    """``shape`` None: it couldn't be read, so nobody knows its size."""

    shape: ShapeInUnit | None
    others: tuple[Candidate, ...] = ()


def _read(context: JobContext, stl: _Stl) -> _Found:
    try:
        with unit_of_work(context.session_factory) as session:
            path = library.stored_file_path(session, stl.stored_file_id)
            others = _shapes_of_that_size(session, stl)

        return _Found(_read_shape(context, stl, path, others), others)
    except JobCancelled, JobReleased:
        raise
    except Exception as error:
        if is_lost_run(error) or context.attempt < MAX_ATTEMPTS:
            raise

        if not isinstance(error, ParseRefused | NotFoundError):
            logger.exception("File %s could not be read in another unit", stl.model_file_id)

        # Never the size from before: that would keep figures current that don't fit.
        return _Found(None)


def _read_shape(
    context: JobContext, stl: _Stl, path: Path, others: tuple[Candidate, ...]
) -> ShapeInUnit:
    found = figure_unit_reading.read_in_unit(
        path,
        (stl.unit or SizeUnit.MM).value,
        [KnownShape(path=one.path, fingerprint=one.fingerprint) for one in others],
        ParseLimits(max_file_bytes=get_settings().max_upload_bytes),
        while_waiting=context.report_progress,
    )
    context.checkpoint()

    return found


def _shapes_of_that_size(session: Session, stl: _Stl) -> tuple[Candidate, ...]:
    """Known shapes that this one can be the same as, by its size in the new unit."""
    found = shape_matches.candidates(session, _parsed_in_unit(stl), stl.stored_file_id)

    return tuple(one for of_shape in found.values() for one in of_shape)


def _objects(session: Session, stl: _Stl, found: _Found | None) -> tuple[PlateObject, ...]:
    [entry] = stl.parsed.objects

    if found is None:
        as_mm = figure_facts.shape_of_object(entry)

        return (replace(as_mm, is_size_unknown=stl.unit is SizeUnit.UNKNOWN),)

    if found.shape is None:
        unread = entry.model_copy(update={"fingerprint": None, "mesh_fingerprint": None})

        return (
            figure_facts.shape_of_object(unread, unread_in=f"{stl.stored_file_id} in {stl.unit}"),
        )

    fingerprint = found.shape.fingerprint
    in_unit = entry.model_copy(update={"fingerprint": fingerprint, "mesh_fingerprint": fingerprint})
    _note_shape(session, stl, in_unit)
    shape_matches.link_same(
        session,
        [
            Match(fingerprint, one.fingerprint, result)
            for one, result in zip(found.others, found.shape.matches, strict=True)
            if result is ShapeMatch.SAME
        ],
    )

    return (figure_facts.shape_of_object(in_unit),)


def _note_shape(session: Session, stl: _Stl, entry: ParsedObject) -> None:
    """With its size in that unit and its file, so that a file that comes later is compared with
    it. Another file that holds the shape stays the one to compare with."""
    fingerprint = entry.fingerprint

    session.execute(
        insert(Shape).values(fingerprint=fingerprint, same_as=None).on_conflict_do_nothing()
    )
    noted_file = session.scalar(
        select(Shape.stored_file_id).where(Shape.fingerprint == fingerprint)
    )

    if noted_file is None:
        in_unit = _parsed_in_unit(stl).model_copy(update={"objects": (entry,)})
        shape_matches.note_shapes(session, in_unit, stl.stored_file_id, stl.file_name)


def _parsed_in_unit(stl: _Stl) -> ParsedFile:
    """The numbers of the file with the unit that the owner gave."""
    if stl.parsed.geometry is None or stl.unit is None:
        return stl.parsed

    geometry = stl.parsed.geometry.model_copy(update={"unit": stl.unit.value})

    return stl.parsed.model_copy(update={"geometry": geometry})
