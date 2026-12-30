"""Hiding a print that was logged by hand, and putting it back (D6, "Remove from history").

Nothing is erased: the history keeps it, and what it had said is kept with it for putting it back.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import NO_UNDO, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError
from filamentry.printer import (
    completion,
    facts,
    filament_use,
    history,
    history_record_text,
    matching,
    releasing,
    waiting,
)
from filamentry.printer.attempts import for_edit, get_attempt
from filamentry.printer.contracts import AttemptOrigin, WaitingBecause
from filamentry.printer.history import About
from filamentry.printer.history_reservations import Reservations
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt
from filamentry.printer.print_acts import Done
from filamentry.printer.results import is_by_hand, is_counted, outcome_of
from filamentry.printer.saved_form import (
    WaitingForm,
    as_usage,
    drop_form,
    keep_form,
    saved_form,
    waiting_form,
)
from filamentry.printer.undo_steps import UndoKind, undoable
from filamentry.spools import service as spools
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT
from filamentry.spools.print_contracts import ReturnReservation, VoidReason


def remove(
    session: Session, actor: Actor, attempt_id: UUID, version: int, request_key: str
) -> Done:
    """Its grams go back, its pieces and fit stop counting and its plate is to be printed again."""
    attempt = for_edit(session, attempt_id, version)

    if not is_by_hand(attempt):
        is_imported = attempt.origin == AttemptOrigin.IMPORTED

        raise ConflictError(
            "Only prints you logged by hand can be removed."
            if is_imported
            else "This print can't be removed, the printer reported it.",
            code="imported_print" if is_imported else "printer_reported_it",
        )

    same_ids = filament_use.hold_same_prints(session, attempt)
    filament_use.lock_spools(session, attempt.planned_run_id)
    subject = subject_of(session, attempt)
    was_running = attempt.ended_by is None
    logged_at = attempt.logged_on_recording_at if attempt.simulated else None
    logged_at = (logged_at or attempt.created_at).astimezone(local_timezone())

    with undoable(session, UndoKind.REMOVED, [attempt]) as act:
        was_counted = is_counted(attempt)
        run_id = attempt.planned_run_id
        reserved = history.reserved_for(session, run_id)
        went_back = went_back_on(session, attempt)
        hide(
            session,
            actor,
            attempt,
            f"remove:{request_key}",
            VoidReason.REMOVED,
            ReturnReservation.IF_IT_FITS if was_counted else ReturnReservation.ALWAYS,
        )
        filament_use.report_same_prints(session, same_ids)

        returned = Reservations(
            returned=history.came_back(
                [] if was_counted else reserved, history.reserved_for(session, run_id)
            )
            if not was_running
            else ()
        )
        words = history_record_text.print_removed(actor, subject, logged_at, went_back, returned)
        act.event_id = history.log(
            session,
            actor,
            "attempt.removed",
            attempt,
            About(
                subject,
                (*returned.spools, *(spool for _, spool in went_back)),
                history.run_items(session, run_id),
            ),
            words,
            changes={"removed": change(False, True)},
            undo=NO_UNDO,
            ends_undo=history.changed(
                *history.everything_about(attempt.id), spools.usage_value(attempt.id)
            ),
        )

    return Done(attempt, act.undo_id)


def hide(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    request_key: str,
    because: VoidReason,
    reservation: ReturnReservation,
) -> None:
    """Nothing of it counts any more, and what it had said is kept with it for putting it back.

    Requires the locks on the print, its planned run and every spool.
    """
    kept, was_counted = saved_form(session, attempt, editable=True), is_counted(attempt)
    waited_because = attempt.waiting_because
    run_id = attempt.planned_run_id
    completion.take_back(session, actor, attempt, request_key, because)
    attempt.removed_at = utc_now()
    attempt.removed_from_run_id = run_id

    if kept is not None:
        # Without a reason: it was counted, and is booked again when it is put back.
        still_waits = (
            None if was_counted or waited_because is None else WaitingBecause(waited_because)
        )
        keep_form(attempt, kept, still_waits)

    # The print holds nothing any more before the plate asks what is left for it.
    filament_use.report(session, attempt)
    matching.unlink_run(session, attempt, reservation)


def went_back_on(session: Session, attempt: Attempt) -> list[tuple[Decimal, LinkedItem]]:
    """What taking back this print gives to each spool. A spool that was weighed since is left out:
    that weighing already has it. Asked before it is taken back."""
    if not attempt.usage_confirmed:
        return []

    named = {line.spool_id for line in as_usage(attempt.usage_lines) if line.spool_id is not None}
    items = history.spool_items(session, named)
    booked = spools.free_filament(session, named)

    with session.begin_nested() as tried:
        spools.void_usage(session, attempt.id, f"{attempt.id}:what-if", because=VoidReason.REMOVED)
        after = spools.free_filament(session, named)
        tried.rollback()

    session.expire_all()

    return [
        (after_g - before_g, items[spool_id])
        for spool_id in sorted(named & items.keys())
        if (before_g := booked[spool_id].net_g) is not None
        and (after_g := after[spool_id].net_g) is not None
        and after_g > before_g
    ]


def put_back(
    session: Session, actor: Actor, attempt_id: UUID, version: int | None, request_key: str
) -> Attempt:
    """Counts as saving it last: when it may be the same as a print that is counted by now, it books
    nothing until the owner says so. ``version`` None: an undo right after."""
    if version is None:
        attempt = get_attempt(session, attempt_id, lock=True)
    else:
        attempt = for_edit(session, attempt_id, version, is_removed=True)

    if attempt.removed_at is None:
        raise ConflictError("This print isn't removed.", code="not_removed")

    run_id = attempt.removed_from_run_id
    form, because = waiting_form(attempt, editable=True), attempt.waiting_because
    attempt.removed_at = None
    attempt.removed_from_run_id = None
    drop_form(attempt)
    session.flush()
    # Prints are locked before spools.
    same_ids = filament_use.hold_same_prints(session, attempt)
    filament_use.lock_spools(session, run_id)
    filament_use.report(session, attempt)

    # A plate that another print filled meanwhile stays with that one.
    if run_id is not None and matching.is_free_run(session, attempt, run_id):
        matching.link_run(session, attempt, run_id)

    if form is not None:
        _give_back(session, actor, attempt, form, because, request_key)

    if attempt.origin == AttemptOrigin.IMPORTED:
        # History from before the app books nothing, but the library counts it.
        facts.lock_models(session, [attempt])
        facts.sync(session, actor, attempt)

    filament_use.report(session, attempt)
    filament_use.report_same_prints(session, same_ids)
    attempt.updated_at = utc_now()
    _record_put_back(session, actor, attempt)

    return attempt


def _give_back(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: WaitingForm,
    because: str | None,
    request_key: str,
) -> None:
    has_to_wait = form.result is not None and waiting.has_to_wait(session, attempt)
    waited_because = None if because is None else WaitingBecause(because)

    if has_to_wait:
        # First the form itself: its lines say which spools the print has, and without them it would
        # look as if a spool was changed.
        keep_form(attempt, form, waited_because)
        needs_owner = waiting.only_owner_can_book(session, attempt, form, because)
        waiting.keep_waiting(
            session, attempt, form, WaitingBecause.SAME_PRINT, needs_owner=needs_owner
        )
    elif form.result is None or because is not None:
        # It wasn't counted before either: still printing, or it waited for an answer.
        keep_form(attempt, form, waited_because)
        releasing.release(session, actor, attempt, f"put-back:{request_key}")
    else:
        releasing.book_kept_form(session, actor, attempt, form, f"put-back:{request_key}")


def _record_put_back(session: Session, actor: Actor, attempt: Attempt) -> None:
    subject = subject_of(session, attempt)
    used = history.used(session, attempt)
    entry_facts: dict[str, Any] = {}

    if attempt.usage_confirmed:
        entry_facts[SETTLEMENT_NUMBER_FACT] = attempt.settlement_number

    if attempt.owner_result is not None:
        entry_facts[history.RESULT_FACT] = outcome_of(attempt).value

    history.log(
        session,
        actor,
        "attempt.put_back",
        attempt,
        About(
            subject, history.used_spools(session, attempt), history.planned_run(session, attempt)
        ),
        history_record_text.print_put_back(
            actor,
            subject,
            used,
            history_record_text.why_not_counted(attempt.waiting_because),
        ),
        changes={"removed": change(True, False)},
        facts=entry_facts,
        ends_undo=history.changed(
            *history.everything_about(attempt.id), spools.usage_value(attempt.id)
        ),
    )
