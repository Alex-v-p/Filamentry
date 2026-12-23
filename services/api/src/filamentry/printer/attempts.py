"""What the owner does with attempts: logging by hand, editing, merging and listing."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.library import service as library
from filamentry.printer import facts, matching, service
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools

_PHOTO_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"RIFF": "image/webp",
}


@dataclass(frozen=True)
class NewAttempt:
    """A print logged by hand. A plate or a name is enough."""

    state: AttemptState
    name: str | None = None
    plate_id: UUID | None = None
    printer_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    planned_run_id: UUID | None = None
    notes: str | None = None
    # History from before the app: kept for the record, never deducted from a spool.
    imported: bool = False
    history_grams: Decimal | None = None


def get_attempt(session: Session, attempt_id: UUID, *, lock: bool = False) -> Attempt:
    attempt = session.get(Attempt, attempt_id, with_for_update=lock or None)

    if attempt is None or attempt.merged_into_id is not None:
        raise NotFoundError("This print does not exist.")

    return attempt


def for_edit(session: Session, attempt_id: UUID, version: int) -> Attempt:
    attempt = get_attempt(session, attempt_id, lock=True)
    attempt.check_version(version)

    return attempt


def _check_times(new: NewAttempt) -> None:
    latest = utc_now() + timedelta(minutes=5)

    if any(at is not None and at > latest for at in (new.started_at, new.ended_at)):
        raise InvalidInputError("A print cannot be logged in the future.")

    if new.started_at and new.ended_at and new.ended_at < new.started_at:
        raise InvalidInputError("The print cannot end before it started.")


def log(session: Session, actor: Actor, new: NewAttempt) -> Attempt:
    """Records a print by hand. A later observation of it is proposed for merging, not merged."""
    running = new.state is AttemptState.RUNNING

    if new.plate_id is None and not (new.name and new.name.strip()):
        raise InvalidInputError("Give a plate or a name.")

    if new.imported and (running or new.planned_run_id is not None):
        raise InvalidInputError("Imported history is finished and belongs to no plan.")

    if new.history_grams is not None and not new.imported:
        raise InvalidInputError("Enter the grams when you confirm the print.")

    _check_times(new)
    simulated = False

    if new.printer_id is not None:
        printer = service.get_printer(session, new.printer_id, lock=True)
        simulated = printer.simulated
        busy = session.scalar(
            select(func.count(Attempt.id)).where(
                Attempt.printer_id == printer.id,
                Attempt.state == AttemptState.RUNNING,
                Attempt.merged_into_id.is_(None),
            )
        )

        if running and busy:
            raise ConflictError("This printer already has a running print.", code="printer_busy")

    plate = None if new.plate_id is None else matching.plate_of(session, new.plate_id)
    now = utc_now()
    ended_by = None if running else new.ended_at or (None if new.imported else now)
    elapsed_s = None

    if new.started_at and new.ended_at and not running:
        elapsed_s = int((new.ended_at - new.started_at).total_seconds())

    attempt = Attempt(
        printer_id=new.printer_id,
        origin=AttemptOrigin.IMPORTED if new.imported else AttemptOrigin.MANUAL,
        state=new.state,
        label=(new.name or "").strip() or (plate.name if plate else None),
        simulated=simulated,
        started_at=new.started_at or (now if running else None),
        ended_after=None if running else new.ended_at,
        ended_by=ended_by,
        elapsed_s=elapsed_s,
        notes=new.notes,
        history_grams=new.history_grams,
    )
    session.add(attempt)
    session.flush()
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.logged",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary=f"Logged a print by hand: {attempt.label}.",
        ),
    )

    if plate is not None:
        matching.apply_match(
            session, actor, attempt, plate_id=plate.plate_id, method=matching.BY_OWNER
        )

    if new.planned_run_id is not None:
        matching.link_run(session, attempt, new.planned_run_id)

    if new.imported:
        facts.report(session, attempt)

    return attempt


def edit_contents(
    session: Session, actor: Actor, attempt_id: UUID, version: int, copies: dict[UUID, int]
) -> Attempt:
    attempt = for_edit(session, attempt_id, version)
    known = library.revision_refs(session, list(copies))

    if set(known) != set(copies):
        raise InvalidInputError("One of these part versions does not exist.")

    before = {row.revision_id: row.copies for row in contents_of(session, attempt.id)}

    if before == copies:
        return attempt

    replace_contents(session, attempt.id, copies, keep_results=True)
    attempt.updated_at = utc_now()
    facts.report_again(session, attempt)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.contents_changed",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary="Changed what was on the plate of a print.",
            changes={
                "contents": {
                    "from": {str(key): value for key, value in before.items()},
                    "to": {str(key): value for key, value in copies.items()},
                }
            },
        ),
    )

    return attempt


def _interval(attempt: Attempt) -> tuple[datetime, datetime] | None:
    start = attempt.started_at or attempt.ended_after or attempt.ended_by

    if start is None:
        return None

    return start, attempt.ended_by or utc_now()


def _may_be_one_print(first: Attempt, second: Attempt) -> bool:
    origins = {first.origin, second.origin}
    observed = [item for item in (first, second) if item.observed_job_id is not None]

    if origins - {AttemptOrigin.OBSERVED, AttemptOrigin.MANUAL} or len(observed) != 1:
        return False

    if first.simulated != second.simulated:
        return False

    for name in ("printer_id", "plate_id", "planned_run_id"):
        values = {getattr(first, name), getattr(second, name)} - {None}

        if len(values) > 1:
            return False

    if first.usage_confirmed and second.usage_confirmed:
        return False

    times = _interval(first)
    other = _interval(second)

    if times is None or other is None:
        return False

    return times[0] <= other[1] and other[0] <= times[1]


def merge_candidates(session: Session, attempt: Attempt) -> list[UUID]:
    """Attempts that may describe the same print. Only the owner merges them."""
    opposite = (
        Attempt.observed_job_id.is_(None)
        if attempt.observed_job_id is not None
        else Attempt.observed_job_id.is_not(None)
    )
    others = session.scalars(
        select(Attempt).where(
            opposite,
            Attempt.id != attempt.id,
            Attempt.merged_into_id.is_(None),
            Attempt.origin != AttemptOrigin.IMPORTED,
            or_(Attempt.printer_id == attempt.printer_id, Attempt.printer_id.is_(None))
            if attempt.printer_id is not None
            else Attempt.id.is_not(None),
        )
    )

    return [other.id for other in others if _may_be_one_print(attempt, other)]


def merge(
    session: Session, actor: Actor, attempt_id: UUID, other_id: UUID, version: int
) -> Attempt:
    """Makes one attempt of a hand-logged and an observed one. The confirmed one survives."""
    attempt = for_edit(session, attempt_id, version)
    other = get_attempt(session, other_id, lock=True)

    if not _may_be_one_print(attempt, other):
        raise ConflictError("These two cannot be the same print.", code="cannot_merge")

    observed, manual = (attempt, other) if attempt.observed_job_id is not None else (other, attempt)
    survivor, absorbed = (manual, observed) if manual.usage_confirmed else (observed, manual)
    job_id = observed.observed_job_id
    run_id = absorbed.planned_run_id
    match = matching.active_match(session, absorbed.id)
    contents = {row.revision_id: row.copies for row in contents_of(session, absorbed.id)}

    observed_running = observed.state == AttemptState.RUNNING
    observed_times = (observed.ended_after, observed.ended_by, observed.elapsed_s)

    matching.unlink_run(session, absorbed)
    absorbed.merged_into_id = survivor.id
    absorbed.observed_job_id = None
    session.flush()

    survivor.observed_job_id = job_id
    survivor.printer_id = observed.printer_id
    survivor.started_at = observed.started_at or manual.started_at
    survivor.notes = survivor.notes or absorbed.notes

    # What the printer reported wins, unless it never saw the end and the owner did.
    ended_unseen = survivor is observed and observed.state == AttemptState.ENDED_UNKNOWN

    if ended_unseen and manual.state != AttemptState.RUNNING:
        survivor.state = manual.state

    if not observed_running:
        survivor.ended_after, survivor.ended_by, survivor.elapsed_s = observed_times
    elif survivor.state != AttemptState.RUNNING:
        # The owner already said how it ended: the printer still showing it adds no second print.
        survivor.closed_by_owner = True

    if survivor.plate_id is None and match is not None and match.plate_id is not None:
        matching.apply_match(
            session, actor, survivor, plate_id=match.plate_id, method=matching.BY_OWNER
        )
        replace_contents(session, survivor.id, contents)

    if run_id is not None and survivor.planned_run_id is None:
        matching.link_run(session, survivor, run_id)

    survivor.updated_at = utc_now()

    holds_filament = survivor.state != AttemptState.RUNNING and not survivor.usage_confirmed

    if survivor.planned_run_id is not None and holds_filament:
        spools.await_settlement(session, survivor.planned_run_id, matching.times_of(survivor))

    facts.take_back(session, absorbed)
    facts.report_again(session, survivor)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.merged",
            target_type="attempt",
            target_id=survivor.id,
            target_label=survivor.label,
            summary="Merged a print logged by hand with the one the printer reported.",
            changes={"merged": {"from": str(absorbed.id), "to": str(survivor.id)}},
        ),
    )

    return survivor


def attach_photo(
    session: Session, actor: Actor, attempt_id: UUID, version: int, stream: BinaryIO
) -> Attempt:
    attempt = for_edit(session, attempt_id, version)
    head = stream.read(12)
    stream.seek(0)
    media_type = next(
        (kind for start, kind in _PHOTO_SIGNATURES.items() if head.startswith(start)), None
    )

    if media_type is None or (media_type == "image/webp" and head[8:12] != b"WEBP"):
        raise InvalidInputError("Choose a JPEG, PNG or WebP photo.")

    stored = library.store_file(session, stream, get_printer_settings().max_photo_bytes)

    if attempt.photo_file_id == stored.id:
        return attempt

    attempt.photo_file_id = stored.id
    attempt.photo_media_type = media_type
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.photo_added",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary="Added a photo to a print.",
        ),
    )

    return attempt


def listing(*, state: AttemptState | None, printer_id: UUID | None) -> Select[Attempt]:
    query = select(Attempt).where(Attempt.merged_into_id.is_(None))

    if state is not None:
        query = query.where(Attempt.state == state)

    if printer_id is not None:
        query = query.where(Attempt.printer_id == printer_id)

    return query


def page(
    session: Session, query: Select[Attempt], *, limit: int, offset: int
) -> tuple[list[Attempt], int]:
    """Newest first."""
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    newest_first = query.order_by(Attempt.created_at.desc(), Attempt.id.desc())

    return list(session.scalars(newest_first.limit(limit).offset(offset))), total
