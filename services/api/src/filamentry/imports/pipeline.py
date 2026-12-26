"""The parsing job: read a stored file in isolation, then file what it holds."""

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import APP, OWNER, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import (
    Job,
    JobCancelled,
    JobContext,
    JobReleased,
    JobStatus,
    enqueue,
    is_lost_run,
)
from filamentry.core.settings import get_settings
from filamentry.imports import attaching, filing, history, history_changes, history_text, references
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.history_format import found_in
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind

logger = logging.getLogger(__name__)

PARSE_JOB = "imports.parse"
# Pictures only, for a file whose facts are known already, such as a sample file.
PICTURES_JOB = "imports.pictures"
# What the reader says when it couldn't draw a file that has a shape.
PICTURE_PROBLEMS = frozenset({"preview_failed", "thumbnail_failed", "too_complex_to_preview"})
# A file that fails twice is given up on. Runs that end with the worker do not count.
MAX_ATTEMPTS = 2
UNREADABLE = "Couldn't read this file. It is stored unchanged."
# A reader that crashed or hung gets one more try; other refusals say what is wrong with the file.
RETRIED_REFUSALS = frozenset({"reader_crashed", "took_too_long"})

# The reason code for a read that never got to its end, because the worker stopped or the database
# went away each time; nothing is known to be wrong with the file.
WORKER_STOPPED = "worker_stopped"
WORKER_STOPPED_MESSAGE = (
    "The app was interrupted each time it read this file. It is stored unchanged. Try again."
)


def queue_parsing(session: Session, record: ImportRecord, *, is_again: bool = False) -> None:
    """``is_again``: the owner asked for another try, so the history says that they read it."""
    record.status = ImportStatus.QUEUED
    record.reason = None
    record.reason_code = None
    record.finished_at = None
    record.job_id = enqueue(
        session,
        PARSE_JOB,
        {"record_id": str(record.id), "is_again": is_again},
        max_attempts=MAX_ATTEMPTS,
    )


def queue_pictures(session: Session, stored_file_id: UUID, file_name: str) -> None:
    """Does nothing when the file was drawn, or found to have no picture, or is waiting for it."""
    for kind in (DerivativeKind.THUMBNAIL, DerivativeKind.NO_THUMBNAIL):
        if library.get_derivative(session, stored_file_id, kind) is not None:
            return

    enqueue(
        session,
        PICTURES_JOB,
        {"stored_file_id": str(stored_file_id), "file_name": file_name},
        dedupe_key=f"{PICTURES_JOB}:{stored_file_id}",
        max_attempts=MAX_ATTEMPTS,
    )


def pictures_job(context: JobContext, payload: dict[str, Any]) -> None:
    stored_file_id = UUID(payload["stored_file_id"])

    try:
        with unit_of_work(context.session_factory) as session:
            path = library.stored_file_path(session, stored_file_id)

        parsed = _read(context, stored_file_id, path, payload["file_name"])

        with unit_of_work(context.session_factory) as session:
            _record_derivatives(session, stored_file_id, parsed, _folder(stored_file_id))
    except JobCancelled, JobReleased:
        raise
    except Exception as error:
        if is_lost_run(error) or context.attempt < MAX_ATTEMPTS:
            raise

        logger.exception("No pictures of stored file %s", stored_file_id)

        with unit_of_work(context.session_factory) as session:
            _record_no_thumbnail(session, stored_file_id, _folder(stored_file_id), failed=True)


def _folder(stored_file_id: UUID) -> str:
    """Where the derived files of a stored file are, below the derived folder."""
    return f"imports/{stored_file_id}"


def _read(context: JobContext, stored_file_id: UUID, path: Path, file_name: str) -> ParsedFile:
    output_dir = get_settings().derived_dir / _folder(stored_file_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    limits = ParseLimits(max_file_bytes=get_settings().max_upload_bytes)
    parsed = reader.read_file(
        path, file_name, output_dir, limits, while_waiting=context.report_progress
    )
    context.checkpoint()

    return parsed


def parse_job(context: JobContext, payload: dict[str, Any]) -> None:
    record_id = UUID(payload["record_id"])

    try:
        _parse_and_file(context, record_id)
    except JobCancelled, JobReleased:
        # The worker ends the run in the right state; this is not a failure of the file.
        raise
    except ParseRefused as refusal:
        if refusal.code in RETRIED_REFUSALS and context.attempt < MAX_ATTEMPTS:
            raise

        _fail(context.session_factory, record_id, refusal.code, refusal.message)
    except Exception as error:
        if is_lost_run(error) or context.attempt < MAX_ATTEMPTS:
            raise

        logger.exception("Import %s could not be read", record_id)
        _fail(context.session_factory, record_id, "unreadable", UNREADABLE)


def _parse_and_file(context: JobContext, record_id: UUID) -> None:
    with unit_of_work(context.session_factory) as session:
        record = session.get(ImportRecord, record_id, with_for_update=True)

        # A second delivery of a finished job changes nothing.
        if record is None or record.status not in (ImportStatus.QUEUED, ImportStatus.PARSING):
            return

        record.status = ImportStatus.PARSING
        path = library.stored_file_path(session, record.stored_file_id)
        file_name = record.file_name
        stored_file_id = record.stored_file_id

    parsed = _read(context, stored_file_id, path, file_name)

    with unit_of_work(context.session_factory) as session:
        record = session.get(ImportRecord, record_id, with_for_update=True)

        if record is None or record.status != ImportStatus.PARSING:
            return

        record.found = parsed.model_dump(mode="json")
        _record_derivatives(session, stored_file_id, parsed, _folder(stored_file_id))
        before = history_changes.state_of(session, _known_model_id(session, record))
        filing.file_parsed(session, record, parsed)
        record.finished_at = utc_now()
        actor = attaching.handed_in_by(record)
        attaching.finish_record(session, record, actor)
        _record_filed(session, record, found_in(parsed), before)


def _record_filed(
    session: Session,
    record: ImportRecord,
    result: str,
    before: history_changes.ModelState,
) -> None:
    """The read, and what the file changed about plates that the model had already."""
    # Still waiting for an answer, which then says what it changed.
    if record.model_id is None:
        _record_read(session, record, result)
        return

    found = history_changes.difference(session, record.model_id, before)
    is_told = history_changes.has_own_entry(session, record, found)
    # Without an entry about what changed, this one ends the undo of older ones.
    _record_read(session, record, result, changed_values=() if is_told else found.changed_values)
    # The file found its place by itself.
    history_changes.record_file_changes(session, APP, record, found)


def _known_model_id(session: Session, record: ImportRecord) -> UUID | None:
    """The model the file was meant for before it was read."""
    if record.target_revision_id is not None:
        return attaching.revision_ref(session, record.target_revision_id).model_id

    return record.model_id or record.target_model_id


def _record_read(
    session: Session,
    record: ImportRecord,
    result: str,
    *,
    changed_values: Sequence[str] = (),
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> None:
    """One entry per read, at its end. ``result`` is what was found, or the reason it failed.

    Without a model the file still waits for an answer; what that answer adds has its own entries.
    """
    model = history.model_item(session, record.model_id) if record.model_id else None
    job = session.get(Job, record.job_id) if record.job_id else None

    if job is not None and job.payload.get("is_again"):
        actor = OWNER
        action = "import.retried"
        words = history_text.file_read_again(actor, model, record.file_name, result)
    elif outcome is ActivityOutcome.FAILED:
        actor = APP
        action = "import.failed"
        words = history_text.file_not_read(actor, model, record.file_name, result)
    else:
        actor = APP
        action = "import.read"
        words = history_text.file_read(actor, model, record.file_name, result)

    history.log(
        session,
        actor,
        action,
        words.sentence,
        words.detail,
        target=history.import_item(record),
        items=[*words.items, *history.file_items(record)],
        facts={"reason_code": record.reason_code} if record.reason_code else {},
        changed_values=changed_values,
        outcome=outcome,
    )


def _record_derivatives(
    session: Session, stored_file_id: UUID, parsed: ParsedFile, folder: str
) -> None:
    if parsed.preview_file:
        library.record_derivative(
            session,
            stored_file_id,
            DerivativeKind.PREVIEW_MESH,
            f"{folder}/{parsed.preview_file}",
            "model/gltf-binary",
            {"simplified": parsed.preview_simplified},
        )

    if parsed.thumbnail_file:
        library.record_derivative(
            session,
            stored_file_id,
            DerivativeKind.THUMBNAIL,
            f"{folder}/{parsed.thumbnail_file}",
            "image/webp",
        )
    else:
        failed = any(problem.code in PICTURE_PROBLEMS for problem in parsed.problems)
        _record_no_thumbnail(session, stored_file_id, folder, failed=failed)


def _record_no_thumbnail(
    session: Session, stored_file_id: UUID, folder: str, *, failed: bool
) -> None:
    """So that nobody waits for a picture that will not come."""
    library.record_derivative(
        session,
        stored_file_id,
        DerivativeKind.NO_THUMBNAIL,
        f"{folder}/no-thumbnail",
        "text/plain",
        {"failed": failed},
    )


def _fail(factory: sessionmaker[Session], record_id: UUID, code: str, message: str) -> None:
    with unit_of_work(factory) as session:
        record = session.get(ImportRecord, record_id, with_for_update=True)

        if record is None or record.status not in (ImportStatus.QUEUED, ImportStatus.PARSING):
            return

        fail_record(session, record, code, message)


def fail_record(session: Session, record: ImportRecord, code: str, message: str) -> None:
    """The file stays in the library, marked as not read, so nothing handed in gets lost."""
    record.status = ImportStatus.FAILED
    record.reason_code = code
    record.reason = message
    record.finished_at = utc_now()
    actor = attaching.handed_in_by(record)

    if record.target_kind == ImportTargetKind.REVISION and record.target_revision_id:
        ref = attaching.revision_ref(session, record.target_revision_id)
        references.attach_reference(session, record, ref.model_id, record.target_revision_id, actor)
    elif model_id := record.model_id or record.target_model_id:
        references.attach_reference(session, record, model_id, None, actor)
    else:
        attaching.attach_to_new_model(session, record, None, actor)

    library.record_parse_problem(session, record.stored_file_id, message)

    if record.model_id is not None:
        attaching.attach_waiting(session, record.batch_id, record.model_id, actor)

    # The sentence already says that it couldn't be read.
    reason = message.removeprefix("Couldn't read this file. ")
    _record_read(session, record, reason, outcome=ActivityOutcome.FAILED)


def fail_abandoned(factory: sessionmaker[Session]) -> None:
    """Records whose job ended without saying so, for example because the worker was killed."""
    active = (JobStatus.QUEUED, JobStatus.RUNNING)

    with unit_of_work(factory) as session:
        stuck = session.execute(
            select(ImportRecord, Job)
            .join(Job, Job.id == ImportRecord.job_id)
            .where(
                ImportRecord.status.in_([ImportStatus.QUEUED, ImportStatus.PARSING]),
                Job.status.not_in(active),
            )
            .with_for_update(of=ImportRecord, skip_locked=True)
        ).all()

        for record, job in stuck:
            if job.ended_by_worker_stops:
                fail_record(session, record, WORKER_STOPPED, WORKER_STOPPED_MESSAGE)
            else:
                fail_record(session, record, "unreadable", UNREADABLE)
