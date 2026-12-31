"""Throwing files away before they are added, with an undo of 10 seconds, and cleaning up.

The rows and holds go first, and ``library.remove_unused`` lets a job remove the bytes after that is
stored. Nothing here touches a watched folder.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.jobs import request_cancel
from filamentry.imports import adding, history, history_text, receiving, stored_bytes
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.models import ImportRecord, ModelDraft, TurnedDownFile
from filamentry.imports.schemas_adding import DiscardedOut
from filamentry.library import service as library

UNDO_S = 10
# After the undo of the page has gone, so that a late answer still finds the bytes.
KEEP_DISCARDED_S = 30
# ASSUMPTION(import-days): 90 days, without a setting to change it yet.
KEEP_WAITING = timedelta(days=90)
KEEP_MODEL_DRAFT = timedelta(hours=24)
_BATCH = 100


def discard(session: Session, actor: Actor, import_ids: Sequence[UUID]) -> DiscardedOut:
    """Takes the rows out of the list. A model that was added stays; a file that is being read
    stops, and what was found is thrown away."""
    now = utc_now()
    records = _locked(session, import_ids)
    turned_down = session.scalars(
        select(TurnedDownFile).where(TurnedDownFile.id.in_(import_ids)).with_for_update()
    ).all()

    if not records and not turned_down:
        raise NotFoundError("These imports do not exist.")

    for row in turned_down:
        row.gone_at = row.gone_at or now

    for record in records:
        if record.gone_at is not None:
            continue

        record.gone_at = now

        if record.status == ImportStatus.DONE:
            continue

        if record.status in receiving.BEING_READ:
            record.status = ImportStatus.CANCELLED

            if record.job_id is not None:
                request_cancel(session, record.job_id)
        else:
            record.status = ImportStatus.DISCARDED

        if record.goes_with_id is None:
            _record_left_out(session, actor, record)

    return DiscardedOut(
        ids=[*(row.id for row in records), *(row.id for row in turned_down)],
        undo_until=now + timedelta(seconds=UNDO_S),
    )


def _record_left_out(session: Session, actor: Actor, record: ImportRecord) -> None:
    words = history_text.file_left_out(record.file_name)
    history.log(
        session,
        actor,
        "import.cancelled",
        words.sentence,
        words.detail,
        target=history.import_item(record),
    )


def _locked(session: Session, import_ids: Iterable[UUID]) -> list[ImportRecord]:
    """The imports and the files that go with them, in one order."""
    session.flush()

    return list(
        session.scalars(
            select(ImportRecord)
            .where(
                ImportRecord.waits_for_owner,
                ImportRecord.model_draft_id.is_(None),
                or_(ImportRecord.id.in_(import_ids), ImportRecord.goes_with_id.in_(import_ids)),
            )
            .order_by(ImportRecord.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def put_back(session: Session, import_ids: Sequence[UUID]) -> None:
    """A file that was still being read is queued again; the others wait as they did."""
    session.execute(
        update(TurnedDownFile).where(TurnedDownFile.id.in_(import_ids)).values(gone_at=None)
    )
    records = _locked(session, import_ids)
    known = set(session.scalars(select(TurnedDownFile.id).where(TurnedDownFile.id.in_(import_ids))))

    if not {record.id for record in records} | known >= set(import_ids):
        raise ConflictError("The file is gone. Add it again.", code="too_late")

    for record in records:
        if record.gone_at is None:
            continue

        record.gone_at = None

        if record.status == ImportStatus.CANCELLED:
            receiving.queue_reading(session, record)
        elif record.status == ImportStatus.DISCARDED:
            is_unread = record.found is None and record.reason_code is not None
            record.status = ImportStatus.FAILED if is_unread else ImportStatus.READY


# --- Cleaning up ----------------------------------------------------------------------------------


def clean_up(factory: sessionmaker[Session]) -> None:
    """Every minute. Each step is a transaction of its own and is safe to run twice."""
    now = utc_now()

    while _remove_gone(factory, now - timedelta(seconds=KEEP_DISCARDED_S)):
        pass

    with unit_of_work(factory) as session:
        _forget_replaced(session, now - timedelta(seconds=KEEP_DISCARDED_S))

    with unit_of_work(factory) as session:
        adding.forget_undo(session)

    with unit_of_work(factory) as session:
        _end_old_rows(session, now)

    with unit_of_work(factory) as session:
        _drop_old_model_drafts(session, now - KEEP_MODEL_DRAFT)


def _remove_gone(factory: sessionmaker[Session], before: datetime) -> bool:
    """Discarded files and their bytes. Rows of added files stay, out of the list."""
    with unit_of_work(factory) as session:
        records = session.scalars(
            select(ImportRecord)
            .where(
                ImportRecord.gone_at < before,
                ImportRecord.waits_for_owner,
                ImportRecord.status.in_([ImportStatus.CANCELLED, ImportStatus.DISCARDED]),
            )
            # A file that goes with another one refers to it, so it is removed first.
            .order_by(ImportRecord.goes_with_id.nulls_last(), ImportRecord.id)
            .limit(_BATCH)
            .with_for_update(skip_locked=True)
        ).all()
        session.execute(delete(TurnedDownFile).where(TurnedDownFile.gone_at < before))
        remove_records(session, records)

        return len(records) == _BATCH


def remove_records(session: Session, records: Sequence[ImportRecord]) -> None:
    """The rows first; their bytes go only when nothing else uses them."""
    ids = [record.id for record in records]
    stored = {record.stored_file_id for record in records}

    for record in records:
        if record.replaced_file:
            stored.add(UUID(record.replaced_file["stored_file_id"]))

        library.release_file(session, receiving.HOLDER, record.id)
        library.release_file(session, receiving.REPLACED_HOLDER, record.id)

    for column in (ImportRecord.goes_with_id, ImportRecord.duplicate_of_id):
        session.execute(update(ImportRecord).where(column.in_(ids)).values({column: None}))

    session.execute(delete(ImportRecord).where(ImportRecord.id.in_(ids)))
    stored_bytes.remove_unused(session, stored)


def _forget_replaced(session: Session, before: datetime) -> None:
    records = session.scalars(
        select(ImportRecord)
        .where(
            ImportRecord.replaced_file.is_not(None),
            ImportRecord.replaced_file["at"].as_string() < before.isoformat(),
        )
        .order_by(ImportRecord.id)
        .limit(_BATCH)
        .with_for_update(skip_locked=True)
    ).all()
    stored = []

    for record in records:
        stored.append(UUID((record.replaced_file or {})["stored_file_id"]))
        record.replaced_file = None
        library.release_file(session, receiving.REPLACED_HOLDER, record.id)

    stored_bytes.remove_unused(session, stored)


def _end_old_rows(session: Session, now: datetime) -> None:
    """Imports that nobody added, and turned-down rows, 90 days after their last change."""
    session.execute(delete(TurnedDownFile).where(TurnedDownFile.created_at < now - KEEP_WAITING))
    partner = ImportRecord.__table__.alias("partner")
    changed_since = (
        select(func.count())
        .select_from(partner)
        .where(
            partner.c.goes_with_id == ImportRecord.id, partner.c.updated_at >= now - KEEP_WAITING
        )
        .scalar_subquery()
    )
    old = session.scalars(
        select(ImportRecord.id).where(
            and_(
                ImportRecord.waits_for_owner,
                ImportRecord.model_draft_id.is_(None),
                ImportRecord.goes_with_id.is_(None),
                ImportRecord.gone_at.is_(None),
                ImportRecord.status.in_(receiving.WAITING),
                ImportRecord.updated_at < now - KEEP_WAITING,
                changed_since == 0,
            )
        )
    ).all()

    records = _locked(session, old)
    # Whoever had them locked can have added or changed them.
    still_old = {
        record.id
        for record in records
        if record.status in receiving.WAITING
        and record.gone_at is None
        and record.goes_with_id is None
        and record.updated_at < now - KEEP_WAITING
    }

    for record in records:
        if (record.goes_with_id or record.id) in still_old:
            record.gone_at = now
            record.status = ImportStatus.DISCARDED


def _drop_old_model_drafts(session: Session, before: datetime) -> None:
    left_behind = (
        select(ImportRecord.id)
        .where(
            ImportRecord.model_draft_id == ModelDraft.id, ImportRecord.status != ImportStatus.DONE
        )
        .exists()
    )
    drafts = session.scalars(
        select(ModelDraft)
        .where(ModelDraft.updated_at < before, or_(ModelDraft.saved_at.is_(None), left_behind))
        .order_by(ModelDraft.id)
        .limit(_BATCH)
        .with_for_update(skip_locked=True)
    ).all()

    for draft in drafts:
        drop_model_draft(session, draft)


def drop_model_draft(session: Session, draft: ModelDraft) -> None:
    """The form was closed or forgotten. Files that were saved stay with their model, and so does
    a saved draft: it is what keeps them out of "All imports"."""
    records = session.scalars(
        select(ImportRecord)
        .where(ImportRecord.model_draft_id == draft.id, ImportRecord.status != ImportStatus.DONE)
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()
    remove_records(session, records)

    if draft.saved_at is None:
        session.delete(draft)
