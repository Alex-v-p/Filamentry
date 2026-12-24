"""What the owner does with attempts: logging by hand, editing, merging and listing."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, BinaryIO
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount, change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.core.text import visible_text
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer import (
    completion,
    facts,
    filament_use,
    history,
    history_record_text,
    history_text,
    matching,
    photos,
    print_kind,
    print_times,
    service,
    slots_reported,
    undo_steps,
)
from filamentry.printer.answers import answers_of, contents_changes
from filamentry.printer.contents import contents_of, known_plate, replace_contents, used_channels
from filamentry.printer.contracts import AttemptOrigin, AttemptState, SourceKind
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import part_item, subject_of
from filamentry.printer.history_text import PlateHeld
from filamentry.printer.models import Attempt
from filamentry.printer.results import outcome_of
from filamentry.printer.saved_form import Confirmation, PrintTimes, WaitingForm, keep_form
from filamentry.spools import service as spools
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, SlotKind, UsageLine


@dataclass(frozen=True)
class NewAttempt:
    """A print logged by hand: a name, a plate, or copies of a revision.

    ``form`` is what the result form says; without one the print waits for confirmation. With
    ``state`` RUNNING its lines only say which spool is in use.
    """

    state: AttemptState
    name: str | None = None
    plate_id: UUID | None = None
    revision_id: UUID | None = None
    copies: int = 1
    printer_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    planned_run_id: UUID | None = None
    notes: str | None = None
    form: Confirmation | None = None
    # History from before the app: kept for the record, never deducted from a spool.
    imported: bool = False
    history_grams: Decimal | None = None


# --- Finding one ----------------------------------------------------------------------------------


def present_id(session: Session, attempt_id: UUID) -> UUID:
    """The address of a print that was merged leads to the one it is part of now."""
    attempt = session.get(Attempt, attempt_id)

    while attempt is not None and attempt.merged_into_id is not None:
        attempt = session.get_one(Attempt, attempt.merged_into_id)

    if attempt is None:
        raise NotFoundError("This print does not exist.")

    return attempt.id


def get_attempt(session: Session, attempt_id: UUID, *, lock: bool = False) -> Attempt:
    """For a change of it. Refused for a print that is part of another one now."""
    attempt = session.get(Attempt, attempt_id, with_for_update=lock or None, populate_existing=lock)

    if attempt is None:
        raise NotFoundError("This print does not exist.")

    if attempt.merged_into_id is not None:
        raise ConflictError(
            "This print was merged with another one.",
            code="merged",
            context={"attempt_id": str(present_id(session, attempt_id))},
        )

    return attempt


def for_edit(
    session: Session, attempt_id: UUID, version: int, *, is_removed: bool = False
) -> Attempt:
    """``is_removed``: a removed print is wanted, to put it back. Else it can't be changed."""
    attempt = get_attempt(session, attempt_id, lock=True)

    if (attempt.removed_at is not None) != is_removed:
        raise ConflictError(
            "This print isn't removed." if is_removed else "This print was removed.",
            code="not_removed" if is_removed else "removed",
        )

    attempt.check_version(version)

    return attempt


# --- Logging --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Logged:
    attempt: Attempt
    undo_id: UUID | None


def log(session: Session, actor: Actor, new: NewAttempt, request_key: str = "log") -> Logged:
    """Records a print by hand, with its result in the same step.

    A print that overlaps it is proposed for merging, never merged; when that one is counted
    already, this one isn't until the owner answers.
    """
    _check_new(new)
    plate = None if new.plate_id is None else matching.plate_of(session, new.plate_id)
    revision = None if new.revision_id is None else _revision(session, new.revision_id)
    model_id = plate.model_id if plate else None if revision is None else revision.model_id
    attempt = _new_record(session, new, model_id)
    attempt.label = (
        visible_text(new.name)
        or (visible_text(plate.name) if plate else None)
        or (None if revision is None else revision.part_name or revision.model_name)
    )
    session.add(attempt)
    session.flush()
    same_ids = filament_use.hold_same_prints(session, attempt)

    if new.planned_run_id is not None or new.form is not None:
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
    elif revision is not None:
        replace_contents(session, attempt, {revision.revision_id: new.copies}, known=True)

    if new.planned_run_id is not None:
        matching.link_run(session, attempt, new.planned_run_id)

    _save_form(session, actor, attempt, new, request_key)
    filament_use.report_same_prints(session, same_ids)

    if new.imported:
        facts.report(session, attempt)

    event_id = _record_logged(session, actor, attempt)
    # Undoing it hides the print again, as if it was never logged.
    act = undo_steps.Act(undo_steps.UndoKind.LOGGED, event_id=event_id)
    undo_steps.keep_step(session, act, [attempt])

    return Logged(attempt, act.undo_id)


def _check_new(new: NewAttempt) -> None:
    if new.plate_id is None and new.revision_id is None and visible_text(new.name) is None:
        raise InvalidInputError("Give the print a name.", code="name_missing")

    if new.plate_id is not None and new.revision_id is not None:
        raise InvalidInputError("Choose a plate or a part, not both.")

    is_running = new.state is AttemptState.RUNNING

    if new.imported and (is_running or new.planned_run_id is not None):
        raise InvalidInputError("Imported history is finished and belongs to no plan.")

    if new.imported and new.form is not None:
        raise InvalidInputError("Imported history never changes a spool.")

    if new.history_grams is not None and not new.imported:
        raise InvalidInputError("Enter the grams when you confirm the print.")

    if is_running and new.ended_at is not None:
        raise InvalidInputError("A print that is still going on has no end yet.")


def _revision(session: Session, revision_id: UUID) -> RevisionRef:
    revision = library.revision_refs(session, [revision_id]).get(revision_id)

    if revision is None:
        raise InvalidInputError("One of these part versions does not exist.")

    return revision


def _new_record(session: Session, new: NewAttempt, model_id: UUID | None) -> Attempt:
    """With its kind, which it keeps for good, and the times on the clock of that kind."""
    is_demo = print_kind.is_demo_when_logged(session, model_id)
    followed = service.followed_by(session, is_demo=is_demo)
    printer = followed if new.printer_id is None else service.get_printer(session, new.printer_id)

    # History from before the app was printed somewhere, but not on the printer that is on now.
    if new.imported and new.printer_id is None:
        printer = None

    now = print_times.present_for(session, is_demo=is_demo, printer=printer)
    is_running = new.state is AttemptState.RUNNING
    times = PrintTimes(new.started_at, new.ended_at)
    print_times.check(times, now, is_running=is_running)

    return Attempt(
        printer_id=None if printer is None else printer.id,
        origin=AttemptOrigin.IMPORTED if new.imported else AttemptOrigin.MANUAL,
        state=new.state,
        simulated=is_demo,
        logged_on_recording_at=_moment_of_recording(session),
        started_at=new.started_at,
        ended_after=new.ended_at,
        # Logged without an end, it ended at the latest now.
        ended_by=None if is_running else new.ended_at or (None if new.imported else now),
        elapsed_s=None if is_running else print_times.length_of(times),
        notes=new.notes,
        history_grams=new.history_grams,
        usage_lines=[],
    )


def _moment_of_recording(session: Session) -> datetime | None:
    if service.source_state(session).kind is not SourceKind.DEMO:
        return None

    return slots_reported.demo_moment(session)


def _save_form(
    session: Session, actor: Actor, attempt: Attempt, new: NewAttempt, request_key: str
) -> None:
    if new.form is None:
        return

    if new.state is not AttemptState.RUNNING:
        completion.confirm(session, actor, attempt, new.form, request_key, record_event=False)
        return

    # "Still printing" only says which spool is in use.
    if new.form.notes is not None:
        attempt.notes = new.form.notes if new.form.notes.strip() else None

    if new.form.lines:
        lines = tuple(
            UsageLine(line.spool_id, line.channel, None, Provenance.MANUAL)
            for line in new.form.lines
        )
        keep_form(attempt, WaitingForm(result=None, lines=lines), because=None)
        filament_use.report(session, attempt)


def _record_logged(session: Session, actor: Actor, attempt: Attempt) -> UUID:
    """One entry for the print, its result, its link and its planned print, given in one form."""
    subject = subject_of(session, attempt)
    planned = history.planned_run(session, attempt)
    changes: dict[str, Any] = {"state": change(None, str(attempt.state))}
    entry_facts: dict[str, Any] = {"origin": str(attempt.origin)}
    ends_undo: dict[str, str] = {}
    undo = NO_UNDO

    if attempt.notes is not None:
        changes["notes"] = change(None, attempt.notes)

    if attempt.elapsed_s is not None:
        changes["elapsed_s"] = change(None, attempt.elapsed_s, "s")

    if attempt.usage_confirmed:
        changes["used"] = change(None, attempt.usage_lines)
        entry_facts[SETTLEMENT_NUMBER_FACT] = attempt.settlement_number
        ends_undo |= history.changed(spools.usage_value(attempt.id))

    if attempt.owner_result is not None:
        entry_facts[history.RESULT_FACT] = outcome_of(attempt).value

    if attempt.state == AttemptState.RUNNING:
        loaded = _spools_of_plate(session, attempt, attempt.started_at)
        about = About(subject, loaded, planned)
        words = history_text.print_marked_started(actor, subject, attempt.started_at, loaded)
        # Until it has a result.
        undo = history.while_unchanged(history.outcome(attempt.id))
    else:
        reservations = Reservations(kept=history.reserved_for(session, attempt.planned_run_id))
        spools_named = (*reservations.spools, *history.used_spools(session, attempt))
        about = About(subject, spools_named, planned)
        words = history_record_text.print_logged(
            actor,
            subject,
            answers_of(session, attempt),
            _used_in_words(session, attempt),
            reservations,
        )

    return history.log(
        session,
        actor,
        "attempt.logged",
        attempt,
        about,
        words,
        changes=changes,
        facts=entry_facts,
        undo=undo,
        ends_undo=ends_undo,
    )


def _used_in_words(session: Session, attempt: Attempt) -> Wording:
    not_counted = history_record_text.why_not_counted(attempt.waiting_because)
    used = history_record_text.used_line(history.used(session, attempt))

    if attempt.history_grams is not None:
        used = f"{amount(attempt.history_grams)}."

    return not_counted or used or "Grams unknown."


def _spools_of_plate(
    session: Session, attempt: Attempt, at: datetime | None
) -> tuple[LinkedItem, ...]:
    """What was in the slots that the plate uses. Nothing when that is not known for all of them."""
    plate = known_plate(session, attempt.plate_id)

    if plate is None or attempt.printer_id is None or at is None:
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

    for model_id in {ref.model_id for ref in existing.values()}:
        print_kind.refuse_other_kind(session, attempt, model_id)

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


def add_photo(
    session: Session, actor: Actor, attempt_id: UUID, version: int, stream: BinaryIO
) -> Attempt:
    attempt = for_edit(session, attempt_id, version)
    previous = attempt.photo_file_id
    photo = photos.store_photo(session, stream)

    if not photos.attach_photo(session, attempt, photo):
        return attempt

    subject = subject_of(session, attempt)
    history.log(
        session,
        actor,
        "attempt.photo_added",
        attempt,
        About(subject),
        history_text.photo_added(actor, subject),
        changes={"photo_file_id": change(previous and str(previous), str(photo.file_id))},
        undo=history.while_unchanged(history.photo(attempt.id)),
        ends_undo=history.changed(history.photo(attempt.id)),
    )

    return attempt


def listing(*, state: AttemptState | None, printer_id: UUID | None) -> Select[Attempt]:
    query = select(Attempt).where(Attempt.merged_into_id.is_(None), Attempt.removed_at.is_(None))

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
