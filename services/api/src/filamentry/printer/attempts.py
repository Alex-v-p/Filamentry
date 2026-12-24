"""What the owner does with attempts: logging by hand, editing, merging and listing."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.text import visible_text
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer import facts, filament_use, history, history_text, matching, service
from filamentry.printer.answers import answers_of, contents_changes
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contents import contents_of, known_plate, replace_contents, used_channels
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_results import Answers
from filamentry.printer.history_subject import part_item, subject_of
from filamentry.printer.history_text import PlateHeld
from filamentry.printer.models import Attempt
from filamentry.printer.schemas import MAX_ELAPSED_S
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind

# The name under which the library keeps photos of prints, so they never count as unused.
PHOTO_HOLDER = "attempt_photo"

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

    # A mistyped year, for example. A running print is measured up to now.
    ended_at = new.ended_at or (utc_now() if new.state is AttemptState.RUNNING else None)

    if new.started_at and ended_at and (ended_at - new.started_at).total_seconds() > MAX_ELAPSED_S:
        raise InvalidInputError("Check the times: that print would have taken over a month.")


def log(session: Session, actor: Actor, new: NewAttempt) -> Attempt:
    """Records a print by hand. A later observation of it is proposed for merging, not merged."""
    running = new.state is AttemptState.RUNNING

    if new.plate_id is None and visible_text(new.name) is None:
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
        label=visible_text(new.name) or (visible_text(plate.name) if plate else None),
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
    same_ids = filament_use.hold_same_prints(session, attempt)

    if new.planned_run_id is not None:
        # Before the first report, which can lock spools: planned runs go before those.
        filament_use.lock_spools(session, new.planned_run_id)

    filament_use.report(session, attempt)

    if plate is not None:
        matching.apply_match(
            session,
            actor,
            attempt,
            plate_id=plate.plate_id,
            method=matching.BY_OWNER,
            record_event=False,
        )

    if new.planned_run_id is not None:
        matching.link_run(session, attempt, new.planned_run_id)

    filament_use.report_same_prints(session, same_ids)

    if new.imported:
        facts.report(session, attempt)

    _record_logged(session, actor, attempt)

    return attempt


def _record_logged(session: Session, actor: Actor, attempt: Attempt) -> None:
    """One entry for the print, its link and its planned print, which were given in one form."""
    subject = subject_of(session, attempt)
    planned = history.planned_run(session, attempt)
    changes = {"state": change(None, str(attempt.state))}
    undo = NO_UNDO

    if attempt.notes is not None:
        changes["notes"] = change(None, attempt.notes)

    if attempt.elapsed_s is not None:
        changes["elapsed_s"] = change(None, attempt.elapsed_s, "s")

    if attempt.state == AttemptState.RUNNING:
        assert attempt.started_at is not None  # noqa: S101 - set for every running print
        loaded = _spools_of_plate(session, attempt, attempt.started_at)
        about = About(subject, loaded, planned)
        words = history_text.print_marked_started(actor, subject, attempt.started_at, loaded)
        # Until it has a result.
        undo = history.while_unchanged(history.outcome(attempt.id))
    else:
        reservations = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))
        about = About(subject, reservations.spools, planned)
        words = history_text.print_logged(
            actor,
            subject,
            Answers(AttemptState(attempt.state)),
            attempt.history_grams,
            reservations,
        )

    history.log(
        session,
        actor,
        "attempt.logged",
        attempt,
        about,
        words,
        changes=changes,
        facts={"origin": str(attempt.origin)},
        undo=undo,
    )


def _spools_of_plate(session: Session, attempt: Attempt, at: datetime) -> tuple[LinkedItem, ...]:
    """What was in the slots that the plate uses. Nothing when that is not known for all of them."""
    plate = known_plate(session, attempt.plate_id)

    if plate is None or attempt.printer_id is None:
        return ()

    loaded = {
        slot.channel: slot.spool_id
        for slot in spools.slots_at(session, attempt.printer_id, at)
        if slot.slot_kind is SlotKind.FEEDER
    }
    wanted = [loaded.get(channel.channel) for channel in used_channels(plate)]

    if None in wanted:
        return ()

    return tuple(history.spool_items(session, {one for one in wanted if one}).values())


def _is_complete(
    session: Session, attempt: Attempt, before: dict[UUID, int], copies: dict[UUID, int]
) -> bool:
    """Whether these copies are all that was on the plate, when the owner did not say so."""
    if not copies:
        # Nothing on the plate is "not set", except for a print that has nothing of the library.
        match = matching.active_match(session, attempt.id)

        return match is not None and match.method == matching.NOT_IN_LIBRARY

    if attempt.contents_known:
        return True

    # Another number for a known part says nothing about the parts that are not known.
    if before:
        return False

    plate = known_plate(session, attempt.plate_id)

    return plate is None or not plate.unassigned_objects


def edit_contents(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    copies: dict[UUID, int],
    *,
    is_everything: bool = False,
) -> Attempt:
    """``is_everything``: the owner says that nothing else was on the plate."""
    attempt = for_edit(session, attempt_id, version)
    existing = library.revision_refs(session, list(copies))

    if set(existing) != set(copies):
        raise InvalidInputError("One of these part versions does not exist.")

    before = {row.revision_id: row.copies for row in contents_of(session, attempt.id)}
    known = (is_everything and bool(copies)) or _is_complete(session, attempt, before, copies)
    known_before = attempt.contents_known

    if before == copies and known_before == known:
        return attempt

    answers_before = answers_of(session, attempt)
    replace_contents(session, attempt, copies, known=known, keep_results=True)
    attempt.updated_at = utc_now()
    facts.report_again(session, attempt)

    subject = subject_of(session, attempt)
    refs = library.revision_refs(session, [*before, *copies])
    words = history_text.contents_changed(
        actor, subject, _plate_held(refs, before, known_before), _plate_held(refs, copies, known)
    )
    # Also found from the parts that turned out not to be on it.
    taken_off = [part_item(refs[revision]) for revision in before if revision in refs]
    history.log(
        session,
        actor,
        "attempt.contents_changed",
        attempt,
        About(subject, history.used_spools(session, attempt), tuple(taken_off)),
        words,
        changes=contents_changes(answers_before, answers_of(session, attempt)),
        undo=history.while_unchanged(history.contents(attempt.id)),
        ends_undo=history.changed(history.contents(attempt.id), history.pieces(attempt.id)),
    )

    return attempt


def _plate_held(
    refs: Mapping[UUID, RevisionRef], copies: Mapping[UUID, int], is_everything: bool
) -> PlateHeld:
    held = [
        (part_item(refs[revision]), refs[revision].revision_label, number)
        for revision, number in copies.items()
        if revision in refs
    ]

    return PlateHeld(held, is_everything)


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

    previous = attempt.photo_file_id
    attempt.photo_file_id = stored.id
    attempt.photo_media_type = media_type
    library.hold_file(session, stored.id, PHOTO_HOLDER, attempt.id)
    subject = subject_of(session, attempt)
    history.log(
        session,
        actor,
        "attempt.photo_added",
        attempt,
        About(subject),
        history_text.photo_added(actor, subject),
        changes={"photo_file_id": change(previous and str(previous), str(stored.id))},
        undo=history.while_unchanged(history.photo(attempt.id)),
        ends_undo=history.changed(history.photo(attempt.id)),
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
