"""The history entry of a settlement: one per act of the owner, whatever the number of spools."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import NO_UNDO, ActivityEvent, Actor, ActorType
from filamentry.activity.sentences import change
from filamentry.core.quantities import format_decimal
from filamentry.spools import history, history_print_text
from filamentry.spools.books import load_books
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT, Settlement, UsageLine
from filamentry.spools.history_print_text import SettledPrint, UsedFilament
from filamentry.spools.models import AttemptUsage, ReservationRow, Spool
from filamentry.spools.print_facts import CONFIRMED_AMOUNTS
from filamentry.spools.reservation_rows import held_filament


@dataclass(frozen=True)
class RunReservations:
    """What the settlement meant for the reservations of the planned run."""

    released: Sequence[ReservationRow] = ()
    # Still open, because it is unknown what the print used.
    kept: Sequence[ReservationRow] = ()


def left_on(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, Decimal | None]:
    return {spool_id: book.free.net_g for spool_id, book in load_books(session, spool_ids).items()}


def describe_print(
    session: Session,
    attempt: AttemptUsage,
    settlement: Settlement,
    used_before: Sequence[UsageLine] | None,
    left_before: dict[UUID, Decimal | None],
    reservations: RunReservations,
) -> SettledPrint:
    """Everything the history says about it. Lines that stay the same are told too."""
    lines = [*(used_before or ()), *settlement.lines]
    named = {line.spool_id for line in lines if line.spool_id is not None}
    spools = {
        spool.id: spool for spool in session.scalars(select(Spool).where(Spool.id.in_(named)))
    }

    def told(usage: Sequence[UsageLine]) -> list[UsedFilament]:
        return [
            UsedFilament(
                None if line.spool_id is None else spools[line.spool_id],
                line.grams,
                estimated=line.provenance not in CONFIRMED_AMOUNTS,
                # Zero after a weighing says nothing about the whole print.
                at_least_g=(line.after_weigh_in_g or None) if line.grams is None else None,
            )
            for line in usage
        ]

    moved_lines = [
        line
        for line in used_before or ()
        if any(move.takes(line.spool_id, line.channel) for move in settlement.moved)
    ]
    moved_to = {move.to_spool_id for move in settlement.moved}

    # The spools of lines that stayed the same were not locked, and their balance is the same.
    left_after = left_on(session, named | left_before.keys())

    return SettledPrint(
        attempt_id=attempt.attempt_id,
        label=attempt.label,
        also=settlement.also,
        used_before=None if used_before is None else told(used_before),
        used_after=told(settlement.lines),
        left_before={**left_after, **left_before},
        left_after=left_after,
        released=held_filament(session, reservations.released),
        kept=held_filament(session, reservations.kept),
        # The sentence has room for one spool that got it all.
        moved_to=spools[moved_to.pop()] if len(moved_to) == 1 else None,
        moved_lines=told(moved_lines),
    )


def record_settlement(
    session: Session,
    actor: Actor,
    attempt: AttemptUsage,
    settled: SettledPrint,
    *,
    is_complete: bool,
    usage_only: bool = False,
) -> UUID:
    """One event per settlement, whatever the number of spools, with what the caller changed."""
    number = attempt.settlement_number
    is_first = settled.used_before is None
    action = "ledger.consumed" if is_first else "ledger.corrected"
    usage = history.usage(attempt.attempt_id)
    words = history_print_text.print_settled(
        actor, settled, usage_only=usage_only or bool(settled.also.facts.get("filament_only"))
    )
    corrected = None

    if not is_first:
        corrected = history.entry_of_settlement(session, attempt.attempt_id, number - 1)

    changes = {
        "settlement_number": change(None if is_first else number - 1, number),
        "used": change(_loggable_usage(settled.used_before), _loggable_usage(settled.used_after)),
        "net_g": change(
            _loggable_balances(session, settled.left_before),
            _loggable_balances(session, settled.left_after),
            "g",
        ),
    }
    facts = {
        SETTLEMENT_NUMBER_FACT: number,
        "complete": is_complete,
        "simulated": attempt.simulated,
    }

    if usage_only:
        facts["usage_only"] = True

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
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
            # Combined results are undone on the print, never just their grams.
            undo=history.while_unchanged(usage) if usage_only or words.can_be_undone else NO_UNDO,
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
