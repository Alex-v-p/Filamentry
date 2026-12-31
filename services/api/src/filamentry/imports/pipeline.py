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
from filamentry.core.errors import DiskFullError, NotFoundError
from filamentry.core.heic import HEIC_HEADER_BYTES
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
from filamentry.imports import (
    attaching,
    automatic,
    filing,
    gate,
    history,
    history_changes,
    history_text,
    locks,
    pairing,
    references,
    shape_matches,
)
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.history_format import found_in
from filamentry.imports.models import ImportRecord
from filamentry.imports.open_questions import lock_model_to_file
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind, FileRole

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

        with path.open("rb") as source:
            is_photo = gate.is_picture(source.read(HEIC_HEADER_BYTES))

        output_dir = get_settings().derived_dir / _folder(stored_file_id)

        with reader.working_folder(output_dir) as staging:
            if is_photo:
                thumbnail = _make_photo_thumbnail(context, path, staging)

                with unit_of_work(context.session_factory) as session:
                    library.stored_file_path(session, stored_file_id, lock=True)
                    _record_photo_thumbnail(session, stored_file_id, thumbnail)
                    if thumbnail is not None:
                        reader.publish(staging, output_dir, (thumbnail,))

                return

            parsed = _read(context, path, payload["file_name"], staging)

            with unit_of_work(context.session_factory) as session:
                library.stored_file_path(session, stored_file_id, lock=True)
                _record_derivatives(session, stored_file_id, parsed, _folder(stored_file_id))
                reader.publish(staging, output_dir)
    except JobCancelled, JobReleased:
        raise
    except DiskFullError:
        # The storage loop queues another rebuild once there is room.
        return
    except NotFoundError as error:
        raise JobCancelled from error
    except Exception as error:
        if is_lost_run(error):
            raise

        with unit_of_work(context.session_factory) as session:
            try:
                library.stored_file_path(session, stored_file_id, lock=True)
            except NotFoundError as removed:
                raise JobCancelled from removed

            if context.attempt < MAX_ATTEMPTS:
                raise

            logger.exception("No pictures of stored file %s", stored_file_id)
            _record_no_thumbnail(session, stored_file_id, _folder(stored_file_id), failed=True)


def _folder(stored_file_id: UUID) -> str:
    """Where the derived files of a stored file are, below the derived folder."""
    return f"imports/{stored_file_id}"


def _read(context: JobContext, path: Path, file_name: str, output_dir: Path) -> ParsedFile:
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

        _fail(context, record_id, refusal.code, refusal.message)
    except Exception as error:
        if is_lost_run(error) or context.attempt < MAX_ATTEMPTS:
            raise

        logger.exception("Import %s could not be read", record_id)
        _fail(context, record_id, "unreadable", UNREADABLE)

    # Take the whole drop before any model locks, in its own transaction.
    with unit_of_work(context.session_factory) as session:
        record = session.get(ImportRecord, record_id)

        if record is not None and record.automatic and record.drop_id is not None:
            automatic.associate_drop(session, record.drop_id)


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

        is_photo = record.role == FileRole.IMAGE

    if is_photo:
        _draw_photo(context, record_id, stored_file_id, path)
        return

    output_dir = get_settings().derived_dir / _folder(stored_file_id)
    parsed = _read(context, path, file_name, output_dir)

    with unit_of_work(context.session_factory) as session:
        shape_matches.note_shapes(session, parsed, stored_file_id, file_name)
        to_compare = shape_matches.candidates(session, parsed, stored_file_id)

    # Outside a transaction, because it takes a while.
    matches = shape_matches.compare(path, to_compare, while_waiting=context.report_progress)

    with unit_of_work(context.session_factory) as session:
        locks.lock_drop(session, record_id)
        record = session.get(ImportRecord, record_id, with_for_update=True)

        # Discarded, or given another file, while it was read: the result is thrown away.
        if (
            record is None
            or record.status != ImportStatus.PARSING
            or record.stored_file_id != stored_file_id
        ):
            return

        record.found = parsed.model_dump(mode="json")
        record.shape_matches = shape_matches.to_json(matches)
        shape_matches.link_same(session, matches)
        _record_derivatives(session, stored_file_id, parsed, _folder(stored_file_id))

        if record.waits_for_owner:
            _wait_for_owner(session, record, ImportStatus.READY)
            _record_read(session, record, found_in(parsed))
            return

        model_id = _known_model_id(session, record)

        if model_id is not None:
            lock_model_to_file(session, model_id, record)

        before = history_changes.state_of(session, model_id)
        actor = attaching.handed_in_by(record)

        if record.automatic:
            if not automatic.enrich(session, record, parsed, actor):
                record.status = ImportStatus.FAILED
                record.reason_code = automatic.MODEL_CHANGED
                record.reason = automatic.MODEL_CHANGED_DETAIL
                record.finished_at = utc_now()
                _record_read(session, record, record.reason)
                return

            record.status = ImportStatus.DONE
        else:
            filing.file_parsed(session, record, parsed)
            attaching.finish_record(session, record, actor)

        record.finished_at = utc_now()
        _record_filed(session, record, found_in(parsed), before)


def _draw_photo(context: JobContext, record_id: UUID, stored_file_id: UUID, path: Path) -> None:
    """The small copy of a photo. A photo that can't be used is still kept."""
    skipped = False
    output_dir = get_settings().derived_dir / _folder(stored_file_id)

    try:
        thumbnail = _make_photo_thumbnail(context, path, output_dir)
    except DiskFullError:
        thumbnail = None
        skipped = True

    with unit_of_work(context.session_factory) as session:
        locks.lock_drop(session, record_id)
        record = session.get(ImportRecord, record_id, with_for_update=True)

        if (
            record is None
            or record.status != ImportStatus.PARSING
            or record.stored_file_id != stored_file_id
        ):
            return

        if not skipped:
            _record_photo_thumbnail(session, stored_file_id, thumbnail)

        if record.automatic:
            record.status = ImportStatus.DONE
            record.finished_at = utc_now()
        else:
            _wait_for_owner(session, record, ImportStatus.READY)


def _make_photo_thumbnail(context: JobContext, path: Path, output_dir: Path) -> str | None:
    limits = ParseLimits(max_file_bytes=get_settings().max_upload_bytes)

    try:
        return reader.draw_photo(path, output_dir, limits, while_waiting=context.report_progress)
    except ParseRefused:
        return None


def _record_photo_thumbnail(session: Session, stored_file_id: UUID, thumbnail: str | None) -> None:
    folder = _folder(stored_file_id)

    if thumbnail is None:
        _record_no_thumbnail(session, stored_file_id, folder, failed=True)
        return

    library.record_derivative(
        session,
        stored_file_id,
        DerivativeKind.THUMBNAIL,
        f"{folder}/{thumbnail}",
        "image/jpeg" if thumbnail == reader.JPEG_THUMBNAIL_NAME else "image/webp",
    )


def _wait_for_owner(session: Session, record: ImportRecord, status: ImportStatus) -> None:
    """The file was read, or can't be. Nothing of it joins the library before the owner says so."""
    record.status = status
    record.finished_at = utc_now()
    after_reading(session, record)


def after_reading(session: Session, record: ImportRecord) -> None:
    session.flush()

    if record.model_draft_id is None:
        pairing.pair(session, record)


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


def _fail(context: JobContext, record_id: UUID, code: str, message: str) -> None:
    with unit_of_work(context.session_factory) as session:
        locks.lock_drop(session, record_id)
        record = session.get(ImportRecord, record_id, with_for_update=True)

        if record is None or record.status not in (ImportStatus.QUEUED, ImportStatus.PARSING):
            return

        # It got another file meanwhile, which a job of its own reads.
        if record.job_id != context.job_id:
            return

        fail_record(session, record, code, message)


def fail_record(session: Session, record: ImportRecord, code: str, message: str) -> None:
    """The file stays in the library, marked as not read, so nothing handed in gets lost."""
    record.status = ImportStatus.FAILED
    record.reason_code = code
    record.reason = message
    record.finished_at = utc_now()

    if record.automatic:
        record.problem_limit = _limit_of(code)
        library.record_parse_problem(session, record.stored_file_id, message)
        _record_read(session, record, _reason_in_words(message), outcome=ActivityOutcome.FAILED)
        return

    if record.waits_for_owner:
        record.problem_limit = _limit_of(code)
        library.record_parse_problem(session, record.stored_file_id, message)
        _wait_for_owner(session, record, ImportStatus.FAILED)
        _record_read(session, record, _reason_in_words(message), outcome=ActivityOutcome.FAILED)
        return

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

    _record_read(session, record, _reason_in_words(message), outcome=ActivityOutcome.FAILED)


def _reason_in_words(message: str) -> str:
    """The sentence already says that it couldn't be read."""
    return message.removeprefix("Couldn't read this file. ")


def _limit_of(code: str) -> int | None:
    """The limit of this installation that stopped the reading. What the file needs isn't known:
    more than this."""
    limits = ParseLimits()

    return {
        "too_large_unpacked": limits.max_total_bytes,
        "too_many_parts": limits.max_entries,
        "took_too_long": limits.timeout_s,
        "out_of_memory": limits.memory_bytes,
    }.get(code)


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
