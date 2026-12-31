"""Taking back one act of the owner, for all the prints it was about or for none (D6, "Undo").

Everything comes from the step that the act kept. Filament goes back and is booked again through the
ledger, so a spool that was weighed since stays right.
"""

from collections.abc import Collection, Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEntry,
    ActivityEvent,
    Actor,
    LinkedItem,
    Sentence,
    UndoAvailability,
)
from filamentry.activity.sentences import amount, moment
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.undo import UndoEffect, UndoRegistry
from filamentry.printer import (
    alerting,
    completion,
    facts,
    filament_use,
    history,
    matching,
    print_entries,
    removing,
    same_print,
    start_estimates,
    waiting,
)
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, AttemptJob, UndoStep
from filamentry.printer.saved_form import as_usage
from filamentry.printer.undo_steps import (
    ALSO_LATER,
    OF_THE_PRINTER,
    Snapshot,
    UndoKind,
    left_behind,
    restore,
    still_applies,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import Settlement
from filamentry.spools.print_contracts import ReturnReservation, VoidReason

# The message offers it for 10 seconds. A slow answer and a second try fit in this; after it the
# print itself is where a result is changed.
OFFERED_FOR = timedelta(minutes=1)

# Of a merge of two observed prints, the first one keeps its own start.
_OF_THE_END = ("state", "ended_after", "ended_by", "observed_job_id")


def register(registry: UndoRegistry) -> None:
    registry.print_undos = _available_steps
    registry.preview_print_undo = _preview


def _piece_counts(prints: Sequence[Snapshot]) -> tuple[int, int]:
    contents = [row for snapshot in prints for row in snapshot["contents"]]
    return (sum(row["good"] or 0 for row in contents), sum(row["failed"] or 0 for row in contents))


def _preview(session: Session, step_id: UUID) -> UndoEffect:
    """Activity owns the rollback. Run the same guarded undo, including later weighings."""
    step = session.get_one(UndoStep, step_id)
    current = _piece_counts(list(step.after["prints"].values()))
    restored = _piece_counts(step.before)
    words = [
        "Remove this print."
        if step.kind == UndoKind.LOGGED
        else "Restore the previous print answers."
    ]
    for count, back, kind in zip(current, restored, ("good", "failed"), strict=True):
        if count != back:
            change = back - count
            verb = "Add" if change > 0 else "Remove"
            unit = "piece" if abs(change) == 1 else "pieces"
            words.append(f"{verb} {abs(change)} {kind} {unit}.")
    before = spools.free_filament(session)
    stock = {one.spool_id: one for one in spools.list_stock(session)}
    undo(session, OWNER, step_id)
    session.flush()
    after = spools.free_filament(session, before)
    for spool_id, was in before.items():
        now = after[spool_id]
        label = stock[spool_id].label
        if (now.net_g, now.is_upper_bound) != (was.net_g, was.is_upper_bound):
            if now.net_g is None:
                words.append(f"{label} goes back to an unknown amount.")
            else:
                qualifier = "at most " if now.is_upper_bound else ""
                words.append(f"{label} goes back to {qualifier}{amount(now.net_g)}.")
        if now.listed_g != was.listed_g or (now.free_g != was.free_g and now.net_g == was.net_g):
            free = "unknown" if now.free_g is None else amount(now.free_g)
            words.append(f"{label} will have {amount(now.listed_g)} reserved. {free} free.")
        if now.short_g and (now.short_g, now.short_is_at_least) != (
            was.short_g,
            was.short_is_at_least,
        ):
            minimum = "at least " if now.short_is_at_least else ""
            words.append(f"{label} will be {minimum}{amount(now.short_g)} short.")
    return UndoEffect(None, {}, {"detail": " ".join(words)})


def _available_steps(session: Session, events: Collection[UUID]) -> dict[UUID, UUID]:
    """Offer the same guarded action as the print itself, including on older entries."""
    if not events:
        return {}
    steps = list(
        session.scalars(
            select(UndoStep).where(
                UndoStep.event_id.in_(events),
                UndoStep.undone_at.is_(None),
                UndoStep.kind.in_((UndoKind.LOGGED, UndoKind.CONFIRMED)),
            )
        )
    )
    if not steps:
        return {}
    ids = {UUID(key) for step in steps for key in step.after["prints"]}
    current = {
        str(row.id): row
        for row in session.scalars(
            select(Attempt).where(
                Attempt.id.in_(ids), Attempt.removed_at.is_(None), Attempt.merged_into_id.is_(None)
            )
        )
    }
    return {
        step.event_id: step.id
        for step in steps
        if step.event_id
        and step.after["prints"]
        and all(
            key in current and still_applies(session, current[key], snapshot)
            for key, snapshot in step.after["prints"].items()
        )
    }


def undo(session: Session, actor: Actor, undo_id: UUID) -> list[UUID]:
    """Puts back every print of this act. Raises ConflictError: ``already_undone``, or
    ``cannot_be_undone`` with the reason ``too_late`` or ``changed_since``; then nothing changed.
    """
    step = session.get(UndoStep, undo_id, with_for_update=True)

    if step is None:
        raise NotFoundError("This change does not exist.")

    if step.undone_at is not None:
        raise ConflictError("This was already undone.", code="already_undone")

    if step.kind not in ALSO_LATER and utc_now() - step.created_at > OFFERED_FOR:
        raise _refusal("too_late")

    after: dict[str, Snapshot] = step.after["prints"]

    if step.kind == UndoKind.REMOVED:
        # Putting it back looks again whether it may be a print that is counted by now.
        step.undone_at = utc_now()

        return [
            removing.put_back(session, actor, UUID(one), None, str(undo_id)).id for one in after
        ]

    attempts = [
        session.get_one(Attempt, attempt_id, with_for_update=True, populate_existing=True)
        for attempt_id in sorted(map(UUID, after))
    ]

    if any(not still_applies(session, attempt, after[str(attempt.id)]) for attempt in attempts):
        raise _refusal(CHANGED_SINCE)

    filament_use.lock_spools(session, *_runs_of(attempts, step.before))

    if step.kind == UndoKind.LOGGED:
        for attempt in attempts:
            removing.hide(
                session,
                actor,
                attempt,
                f"undo:{undo_id}",
                VoidReason.UNDONE,
                ReturnReservation.ALWAYS,
            )
    else:
        _put_all_back(session, actor, step, attempts)

    step.undone_at = utc_now()
    _record(session, actor, step, attempts)

    return [attempt.id for attempt in attempts]


def _put_all_back(
    session: Session, actor: Actor, step: UndoStep, attempts: Sequence[Attempt]
) -> None:
    before = {UUID(one["id"]): one for one in step.before}

    for attempt in attempts:
        _let_go(session, attempt, before[attempt.id], step.id)

    _restore_all(session, actor, step, attempts, before)

    # Another print that may be the same one can be counted since. Every spool is locked, so no
    # request can count one after this.
    if any(
        _was_counted(before[attempt.id]) and waiting.has_to_wait(session, attempt)
        for attempt in attempts
    ):
        raise _refusal(CHANGED_SINCE)

    rebooked = {}
    for attempt in attempts:
        prior = before[attempt.id]
        _book_as_before(session, actor, attempt, prior, step.id)
        old_number = prior["settlement_number"]
        number = attempt.settlement_number
        if (
            old_number is not None
            and number is not None
            and old_number < number
            and prior["usage_lines"] == attempt.usage_lines
        ):
            rebooked[str(attempt.id)] = {"from": old_number, "to": number}

    if rebooked:
        step.after = {**step.after, "rebooked": rebooked}

    facts.lock_models(session, attempts)

    for attempt in attempts:
        facts.sync(session, actor, attempt)

        result_before = step.after["prints"][str(attempt.id)]["owner_result"]
        alerting.print_result_undone(session, actor, attempt, result_before=result_before)


def _was_counted(before: Snapshot) -> bool:
    return before["owner_result"] is not None or before["usage_confirmed"]


def _refusal(reason: str) -> ConflictError:
    return ConflictError(
        "This can't be undone any more.", code="cannot_be_undone", context={"reason": reason}
    )


def _runs_of(attempts: Sequence[Attempt], before: Sequence[Snapshot]) -> list[UUID]:
    runs = {attempt.planned_run_id for attempt in attempts if attempt.planned_run_id is not None}
    runs |= {UUID(one["planned_run_id"]) for one in before if one["planned_run_id"] is not None}

    return sorted(runs)


def _let_go(session: Session, attempt: Attempt, before: Snapshot, undo_id: UUID) -> None:
    """Takes back what the act booked, and the plate it linked."""
    has_other_usage = (
        attempt.settlement_number != before["settlement_number"]
        or attempt.usage_confirmed != before["usage_confirmed"]
    )

    if has_other_usage:
        completion.take_back_usage(session, attempt, f"undo:{undo_id}", VoidReason.UNDONE)

    run_before = before["planned_run_id"]

    if attempt.planned_run_id is not None and str(attempt.planned_run_id) != run_before:
        matching.unlink_run(session, attempt, ReturnReservation.ALWAYS)


def _restore_all(
    session: Session,
    actor: Actor,
    step: UndoStep,
    attempts: Sequence[Attempt],
    before: dict[UUID, Snapshot],
) -> None:
    if "pair" in step.after:
        first_id, second_id = map(UUID, step.after["pair"])
        same_print.ask_again(session, first_id, second_id)

    live = _live_values(attempts, before)
    facts.lock_models(session, attempts)

    # The verdicts of the act go; those from before it are given again below.
    with_other_pieces = [
        attempt
        for attempt in attempts
        if before[attempt.id]["contents"] != left_behind(session, attempt)["contents"]
    ]

    for attempt in with_other_pieces:
        facts.take_back(session, actor, attempt)

    # A print has its planned print and its job alone: first nobody has them.
    for attempt in attempts:
        attempt.planned_run_id = None
        attempt.observed_job_id = None

    session.flush()

    for attempt in attempts:
        restore(session, attempt, {**before[attempt.id], "planned_run_id": None})
        # After a merge of two observed prints, its own job was kept as the earlier one.
        session.execute(
            delete(AttemptJob).where(
                AttemptJob.attempt_id == attempt.id,
                AttemptJob.job_id == attempt.observed_job_id,
            )
        )

        for name, value in live.get(attempt.id, {}).items():
            setattr(attempt, name, value)

    session.flush()

    for attempt in with_other_pieces:
        facts.give_fits_again(session, actor, attempt)


def _live_values(
    attempts: Sequence[Attempt], before: dict[UUID, Snapshot]
) -> dict[UUID, dict[str, object]]:
    """What the printer said since the act stays, with the print that has its job again."""
    followed = {
        str(attempt.observed_job_id): attempt
        for attempt in attempts
        if attempt.observed_job_id is not None
    }
    live: dict[UUID, dict[str, object]] = {}

    for attempt_id, one in before.items():
        source = followed.get(one["observed_job_id"] or "")

        if source is None:
            continue

        names = OF_THE_PRINTER if source.id == attempt_id else _OF_THE_END
        live[attempt_id] = {name: getattr(source, name) for name in names}

    return live


def _book_as_before(
    session: Session, actor: Actor, attempt: Attempt, before: Snapshot, undo_id: UUID
) -> None:
    filament_use.report(session, attempt)

    if before["planned_run_id"] is not None:
        matching.link_run(session, attempt, UUID(before["planned_run_id"]))

    if before["usage_confirmed"] and not attempt.usage_confirmed:
        lines = as_usage(before["usage_lines"])
        settled = spools.settle_again(
            session,
            actor,
            Settlement(
                attempt_id=attempt.id,
                planned_run_id=attempt.planned_run_id,
                times=filament_use.times_of(attempt),
                lines=start_estimates.with_estimates(session, attempt, lines),
                request_key=f"{attempt.id}:booked-again:{undo_id}",
                simulated=attempt.simulated,
                label=attempt.label,
                record_event=False,
            ),
        )
        attempt.usage_confirmed = True
        attempt.settlement_complete = settled.complete
        attempt.settlement_number = settled.number
        attempt.usage_lines = print_entries.retain(
            before["usage_lines"], [filament_use.stored_line(line) for line in settled.lines]
        )

    elif before["usage_confirmed"]:
        # A change to the split alone never moved stock. Keep the current ledger rows.
        rows = [
            {key: value for key, value in row.items() if key != "entries"}
            for row in attempt.usage_lines
        ]
        attempt.usage_lines = print_entries.retain(before["usage_lines"], rows)

    has_ended = attempt.state != AttemptState.RUNNING

    if attempt.planned_run_id is not None and has_ended and not attempt.usage_confirmed:
        spools.await_settlement(session, attempt.planned_run_id, filament_use.times_of(attempt))

    filament_use.report(session, attempt)


# --- History --------------------------------------------------------------------------------------


def _record(session: Session, actor: Actor, step: UndoStep, attempts: Sequence[Attempt]) -> None:
    if step.event_id is None:
        return

    entry = activity.get_event(session, step.event_id)

    if entry.undo.availability is UndoAvailability.POSSIBLE:
        words = activity.undo_text(session, entry.id)
        activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action="attempt.undone",
                target_type="attempt",
                target_id=entry.target_id,
                target_label=entry.target_label,
                sentence=words.sentence,
                detail=words.detail,
                undoes_event_id=entry.id,
            ),
        )
        return

    _record_beside(session, actor, entry, attempts)


def _record_beside(
    session: Session, actor: Actor, entry: ActivityEntry, attempts: Sequence[Attempt]
) -> None:
    """D9 gives a confirmed print no undo in the history, so its entry can't be marked as undone:
    the entry of the undo names it (``history.UNDOES_FACT``)."""
    ended = [
        value
        for attempt in attempts
        for value in (*history.everything_about(attempt.id), spools.usage_value(attempt.id))
    ]
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.undone",
            target_type="attempt",
            target_id=entry.target_id,
            target_label=entry.target_label,
            sentence=t"Undid: {Sentence(entry.sentence)}",
            detail=f"Undoes the entry of {moment(entry.occurred_at)}.",
            items=tuple(LinkedItem(one.kind, one.id, one.name, one.code) for one in entry.items),
            facts={history.UNDOES_FACT: str(entry.id)},
            ends_undo=history.changed(*ended),
        ),
    )
