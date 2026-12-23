"""Confirmed usage per attempt: settling, correcting and linking to a planned run.

An attempt's usage is counted once. Repeated requests change nothing, and a correction replaces
single lines with compensating entries at the time the print ended.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import NO_UNDO, ActivityEvent, Actor, ActorType
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.idempotency import run_once
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.spools import history, history_print_text, run_outcomes
from filamentry.spools.administration import EntryKind
from filamentry.spools.attempts import active_lines, entries_of, is_complete, lock_attempt
from filamentry.spools.contracts import (
    SETTLEMENT_NUMBER_FACT,
    ReservationNote,
    ReservationState,
    Settlement,
    SettlementResult,
    UsageLine,
)
from filamentry.spools.history_print_text import SettledPrint, UsedFilament
from filamentry.spools.inputs import not_negative_grams
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    ReservationRow,
    SettlementLine,
    SettlementRow,
    Spool,
    WeighIn,
)
from filamentry.spools.placement import place_usage
from filamentry.spools.reservation_rows import held_filament
from filamentry.spools.run_links import close_linked_run, close_run, link
from filamentry.spools.settlement_result import describe_settlement
from filamentry.spools.stock import latest_readings, load_books, lock_spools, mark_stock_changed


class _Receipt(BaseModel):
    """What is stored per request key."""

    number: int


# --- Settling -----------------------------------------------------------------------------------


def settle_attempt(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """Records the usage, updates balances and closes the run's reservation, in one step.

    The result describes the settlement that counts now, also when this was a repeat.

    Raises ConflictError with code ``already_settled`` (different lines without ``corrects``) or
    ``weigh_in_during_print`` (the order of a weigh-in and the usage is unclear: ask the owner).
    """
    _check_lines(settlement.lines)
    changed = False
    reservation_note = ReservationNote()

    def settle_once() -> _Receipt:
        nonlocal changed, reservation_note
        changed, reservation_note = _settle(session, actor, settlement)

        return _Receipt(number=lock_attempt(session, settlement.attempt_id).settlement_number)

    with session.begin_nested():
        run_once(
            session,
            scope=f"spools.settle:{settlement.attempt_id}",
            key=settlement.request_key,
            request=_fingerprint(settlement),
            result_type=_Receipt,
            operation=settle_once,
        )

    described = describe_settlement(session, settlement.attempt_id, changed)

    return replace(described, reservations=reservation_note)


def _check_lines(lines: Sequence[UsageLine]) -> None:
    if not lines:
        raise InvalidInputError("Say what the print used. Nothing at all is 0 g.")

    if len({(line.spool_id, line.channel) for line in lines}) != len(lines):
        raise InvalidInputError(
            "The same spool and channel is listed twice. Add the amounts together.",
            code="duplicate_line",
        )

    for line in lines:
        if line.grams is not None:
            not_negative_grams(line.grams, "used amount")
        if line.after_weigh_in_g is None:
            continue

        not_negative_grams(line.after_weigh_in_g, "amount used after the weighing")

        if line.grams is None or line.after_weigh_in_g > line.grams:
            raise InvalidInputError(
                "The amount used after the weighing cannot be more than the whole usage."
            )


def _fingerprint(settlement: Settlement) -> dict[str, object]:
    """The part of a request that must be equal when its key is used again."""
    lines = sorted(
        [
            str(line.spool_id),
            str(line.channel),
            None if line.grams is None else format_decimal(line.grams),
            line.provenance.value,
            None if line.after_weigh_in_g is None else format_decimal(line.after_weigh_in_g),
        ]
        for line in settlement.lines
    )

    return {"lines": lines, "corrects": settlement.corrects, "simulated": settlement.simulated}


def _settle(session: Session, actor: Actor, settlement: Settlement) -> tuple[bool, ReservationNote]:
    """False when the attempt already has this usage; then the note is for the caller's entry."""
    attempt = lock_attempt(session, settlement.attempt_id)
    linked_now = link(session, attempt, settlement.planned_run_id)
    current = active_lines(session, attempt.attempt_id)
    is_first = attempt.settlement_number == 0

    if not is_first and {_as_usage(line) for line in current} == set(settlement.lines):
        # The same usage, but the owner now also said which planned run it was.
        note = close_linked_run(session, attempt) if linked_now else ReservationNote()

        return False, note

    _check_correction(attempt, settlement)
    kept = _unchanged_lines(current, settlement.lines)

    if is_first:
        attempt.simulated = settlement.simulated
        attempt.started_at = settlement.times.started_at
        attempt.ended_after = settlement.times.ended_after
        # Without a known end, the print is certainly over by now.
        attempt.effective_at = settlement.times.ended_by or utc_now()

    replaced = [line for line in current if line.id not in kept]
    kept_keys = {(line.spool_id, line.channel) for line in current if line.id in kept}
    added = [line for line in settlement.lines if (line.spool_id, line.channel) not in kept_keys]

    named_spools = {line.spool_id for line in replaced} | {line.spool_id for line in added}
    touched = {spool_id for spool_id in named_spools if spool_id is not None}
    run_id = attempt.planned_run_id
    run_spools = set() if run_id is None else run_outcomes.spools_of_run(session, run_id)
    spools = lock_spools(session, touched | run_spools)

    used_before = None if is_first else [_as_usage(line) for line in current]
    left_before = _left_on(session, spools)

    attempt.settlement_number += 1
    numbered = SettlementRow(attempt_id=attempt.attempt_id, number=attempt.settlement_number)
    session.add(numbered)
    session.flush()

    _replace_lines(session, replaced, numbered)
    _add_lines(session, attempt, numbered, added, spools)

    reservations = _RunReservations()

    if not attempt.simulated:
        mark_stock_changed(session, touched)
        reservations = _close_reservations(session, attempt)

    if settlement.record_event:
        settled = _describe(session, attempt, settlement, used_before, left_before, reservations)
        _record_settlement(session, actor, attempt, settled)

    return True, ReservationNote()


@dataclass(frozen=True)
class _RunReservations:
    """What the settlement meant for the reservations of the planned run."""

    released: Sequence[ReservationRow] = ()
    # Still open because it is unknown what the print used: they stayed, or were closed before.
    kept: Sequence[ReservationRow] = ()
    reopened: Sequence[ReservationRow] = ()


def _close_reservations(session: Session, attempt: AttemptUsage) -> _RunReservations:
    run_id = attempt.planned_run_id

    if run_id is None:
        return _RunReservations()

    open_before = {row.id for row in run_outcomes.open_reservations(session, run_id)}
    changed = close_run(session, attempt)
    open_after = run_outcomes.open_reservations(session, run_id)

    return _RunReservations(
        released=[row for row in changed if row.state == ReservationState.RELEASED],
        kept=[row for row in open_after if row.id in open_before],
        reopened=[row for row in open_after if row.id not in open_before],
    )


def _check_correction(attempt: AttemptUsage, settlement: Settlement) -> None:
    current_number = attempt.settlement_number
    context = {"current_number": current_number}

    if current_number == 0:
        if settlement.corrects is not None:
            raise ConflictError(
                "There is no confirmed usage to correct yet.", code="nothing_to_correct"
            )
        return

    if settlement.corrects is None:
        raise ConflictError(
            "The usage of this print is already confirmed. Correct it instead.",
            code="already_settled",
            context=context,
        )

    if settlement.corrects != current_number:
        raise ConflictError(
            "This usage was corrected in the meantime. Reload and try again.",
            code="settlement_outdated",
            context=context,
        )

    if settlement.simulated != attempt.simulated:
        raise ConflictError(
            "A simulated print cannot become a real one, or the other way around.",
            code="simulation_mismatch",
        )


def _unchanged_lines(current: Sequence[SettlementLine], wanted: Sequence[UsageLine]) -> set[UUID]:
    return {line.id for line in current if _as_usage(line) in wanted}


def _as_usage(line: SettlementLine) -> UsageLine:
    return UsageLine(
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
        after_weigh_in_g=line.after_weigh_in_g,
    )


def _replace_lines(
    session: Session, replaced: Sequence[SettlementLine], correction: SettlementRow
) -> None:
    """Takes lines out with compensating entries. Nothing that was recorded is changed or lost."""
    for line in replaced:
        line.superseded_by_id = correction.id

        for entry in entries_of(session, [line.id]):
            session.add(
                LedgerEntry(
                    spool_id=entry.spool_id,
                    kind=EntryKind.USAGE,
                    grams=-entry.grams,
                    occurred_at=entry.occurred_at,
                    provenance=entry.provenance,
                    settlement_line_id=line.id,
                    reverses_id=entry.id,
                )
            )

    # The old lines must be out of the unique index before the new ones go in.
    session.flush()


def _add_lines(
    session: Session,
    attempt: AttemptUsage,
    numbered: SettlementRow,
    added: Sequence[UsageLine],
    spools: dict[UUID, Spool],
) -> None:
    readings = latest_readings(session, spools)

    for usage in added:
        line = SettlementLine(
            attempt_id=attempt.attempt_id,
            settlement_id=numbered.id,
            spool_id=usage.spool_id,
            channel=usage.channel,
            grams=usage.grams,
            provenance=usage.provenance,
            after_weigh_in_g=usage.after_weigh_in_g,
        )
        session.add(line)
        session.flush()

        if usage.spool_id is not None and not attempt.simulated:
            assert attempt.effective_at is not None  # noqa: S101 - set at the first settlement
            placed = place_usage(
                usage,
                started_at=attempt.started_at,
                effective_at=attempt.effective_at,
                weighed_at=_measured_at(readings.get(usage.spool_id)),
                spool_label=spools[usage.spool_id].label,
            )
            session.add_all(
                LedgerEntry(
                    spool_id=usage.spool_id,
                    kind=EntryKind.USAGE,
                    grams=-part.grams,
                    occurred_at=part.occurred_at,
                    provenance=usage.provenance,
                    settlement_line_id=line.id,
                )
                for part in placed
            )
            session.flush()


def _measured_at(reading: WeighIn | None) -> datetime | None:
    return None if reading is None else reading.measured_at


# --- History --------------------------------------------------------------------------------------


def _left_on(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, Decimal | None]:
    return {
        spool_id: book.balance.net_g for spool_id, book in load_books(session, spool_ids).items()
    }


def _describe(
    session: Session,
    attempt: AttemptUsage,
    settlement: Settlement,
    used_before: Sequence[UsageLine] | None,
    left_before: dict[UUID, Decimal | None],
    reservations: _RunReservations,
) -> SettledPrint:
    """Everything the history says about it. Lines that stay the same are told too."""
    lines = [*(used_before or ()), *settlement.lines]
    named = {line.spool_id for line in lines if line.spool_id is not None}
    spools = {
        spool.id: spool for spool in session.scalars(select(Spool).where(Spool.id.in_(named)))
    }

    def told(usage: Sequence[UsageLine]) -> list[UsedFilament]:
        return [
            UsedFilament(None if line.spool_id is None else spools[line.spool_id], line.grams)
            for line in usage
        ]

    # The spools of lines that stayed the same were not locked, and their balance is the same.
    left_after = _left_on(session, named | left_before.keys())

    return SettledPrint(
        attempt_id=attempt.attempt_id,
        label=settlement.label,
        also=settlement.also,
        used_before=None if used_before is None else told(used_before),
        used_after=told(settlement.lines),
        left_before={**left_after, **left_before},
        left_after=left_after,
        released=held_filament(session, reservations.released),
        kept=held_filament(session, reservations.kept),
        reopened=held_filament(session, reservations.reopened),
    )


def _record_settlement(
    session: Session, actor: Actor, attempt: AttemptUsage, settled: SettledPrint
) -> None:
    """One event per settlement, whatever the number of spools, with what the caller changed."""
    number = attempt.settlement_number
    action = "ledger.consumed" if number == 1 else "ledger.corrected"
    usage = history.usage(attempt.attempt_id)
    words = history_print_text.print_settled(actor, settled)
    corrected = None

    if number > 1:
        corrected = history.entry_of_settlement(session, attempt.attempt_id, number - 1)

    changes = {
        "settlement_number": change(number - 1 or None, number),
        "used": change(_loggable_usage(settled.used_before), _loggable_usage(settled.used_after)),
        "net_g": change(
            _loggable_balances(session, settled.left_before),
            _loggable_balances(session, settled.left_after),
            "g",
        ),
    }
    facts = {
        SETTLEMENT_NUMBER_FACT: number,
        "complete": is_complete(active_lines(session, attempt.attempt_id)),
        "simulated": attempt.simulated,
    }

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ledger.simulated" if attempt.simulated else action,
            target_type="attempt",
            target_id=attempt.attempt_id,
            target_label=settled.label,
            sentence=words.sentence,
            detail=words.detail,
            items=words.items,
            changes=_together(changes, settled.also.changes),
            facts=_together(facts, settled.also.facts),
            corrects_event_id=corrected.id if corrected else None,
            # What the owner does is never a sample, also not on a recorded print.
            sample=attempt.simulated and actor.type is not ActorType.OWNER,
            # Only moving grams to another spool is undone here; the rest is changed on the print.
            undo=history.while_unchanged(usage) if words.can_be_undone else NO_UNDO,
            ends_undo={**settled.also.ends_undo, **history.changed(usage)},
        ),
    )


def _together(own: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    if twice := own.keys() & given.keys():
        raise ValueError(f"The settlement records {', '.join(sorted(twice))} itself.")

    return {**own, **given}


def _loggable_usage(used: Sequence[UsedFilament] | None) -> list[dict[str, str | None]] | None:
    if used is None:
        return None

    return [
        {
            "spool_id": None if line.spool is None else str(line.spool.id),
            "grams": None if line.grams is None else format_decimal(line.grams),
        }
        for line in used
    ]


def _loggable_balances(
    session: Session, left: Mapping[UUID, Decimal | None]
) -> dict[str, str | None]:
    """By the code on the spool."""
    return {
        session.get_one(Spool, spool_id).code: None if grams is None else format_decimal(grams)
        for spool_id, grams in left.items()
    }
