"""Confirmed usage per attempt: settling, correcting and linking to a planned run.

An attempt's usage is counted once. Repeated requests change nothing, and a correction replaces
single lines with compensating entries at the time the print ended.
"""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.idempotency import run_once
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.spools import run_outcomes
from filamentry.spools.administration import EntryKind
from filamentry.spools.attempts import active_lines, entries_of, lock_attempt
from filamentry.spools.contracts import (
    ReservationNote,
    ReservationState,
    Settlement,
    SettlementResult,
    UsageLine,
)
from filamentry.spools.forms_shown import (
    PROVISIONAL_START_FACT,
    note_booked_again,
    note_form,
    note_slot_line_origins,
)
from filamentry.spools.inputs import not_negative_grams
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    RepeatedConfirmation,
    SettlementLine,
    SettlementRow,
    Spool,
)
from filamentry.spools.placement import PlacedLine, load_placement
from filamentry.spools.print_contracts import VoidReason
from filamentry.spools.run_links import close_linked_run, close_run, link
from filamentry.spools.settlement_history import (
    RunReservations,
    describe_print,
    left_on,
    record_settlement,
)
from filamentry.spools.settlement_result import describe_settlement, is_complete
from filamentry.spools.stock import lock_spools, mark_stock_changed, refuse_other_kind


class _Receipt(BaseModel):
    """What is stored per request key."""

    number: int


# --- Settling -----------------------------------------------------------------------------------


def settle_attempt(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """Records the usage, updates balances and closes the run's reservation, in one step.

    The result describes the settlement that counts now, also when this was a repeat. The lines are
    booked as they are: an unknown spool that nobody has an answer for is a line without grams.

    Raises ConflictError with code ``already_settled`` (different lines without ``corrects``),
    ``weigh_in_during_print`` (the order of a weigh-in and the usage is unclear: ask the owner) or
    ``weigh_in_not_during_print`` (grams "after the weighing" without a weigh-in during the print).
    """
    check_lines(settlement.lines)
    changed = False
    reservation_note = ReservationNote()

    def settle_once() -> _Receipt:
        nonlocal changed, reservation_note
        changed, reservation_note = settle_now(session, actor, settlement)
        number = lock_attempt(session, settlement.attempt_id).settlement_number

        if settlement.form_showed is not None:
            note_form(session, settlement.attempt_id, number, settlement.form_showed)
        elif changed:
            note_booked_again(session, settlement.attempt_id, number, settlement.lines)

        return _Receipt(number=number)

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


def check_lines(lines: Sequence[UsageLine]) -> None:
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

        if line.part_after_unknown and not line.is_at_least:
            raise InvalidInputError(
                "Say how much was used after the weighing, or that you don't know."
            )

        if line.spool_id is None:
            raise InvalidInputError("Only a known spool can have been weighed during the print.")

        if line.grams is not None and line.after_weigh_in_g > line.grams:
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
            str(line.part_after_unknown),
        ]
        for line in settlement.lines
    )

    return {"lines": lines, "corrects": settlement.corrects, "simulated": settlement.simulated}


def settle_now(
    session: Session, actor: Actor, settlement: Settlement
) -> tuple[bool, ReservationNote]:
    """False when the attempt already has this usage; then the note is for the caller's entry."""
    attempt = lock_attempt(session, settlement.attempt_id)
    _check_kind(attempt, settlement)
    linked_now = link(session, attempt, settlement.planned_run_id)
    current = active_lines(session, attempt.attempt_id)
    # Also after everything was taken back: the next one starts anew.
    is_first = not attempt.is_settled

    confirmed = {as_usage(line) for line in current}
    is_repeat = confirmed == set(settlement.lines)

    if not is_first and is_repeat:
        # The same usage, but the owner now also said which planned run it was.
        note = close_linked_run(session, attempt) if linked_now else ReservationNote()

        if not linked_now:
            _note_repeat(session, attempt, settlement)

        return False, note

    _check_correction(attempt, settlement)
    kept = {line.id for line in current if as_usage(line) in settlement.lines}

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

    for line in added:
        if line.spool_id is not None:
            refuse_other_kind(spools[line.spool_id], simulated=attempt.simulated)

    used_before = None if is_first else [as_usage(line) for line in current]
    left_before = left_on(session, spools)

    numbered = add_number(session, attempt)
    replace_lines(session, replaced, numbered)
    _add_lines(session, attempt, numbered, added, spools, books_again=settlement.books_again)

    mark_stock_changed(session, touched)
    reservations = _close_reservations(session, attempt)

    if settlement.record_event:
        settled = describe_print(
            session, attempt, settlement, used_before, left_before, reservations
        )
        record_settlement(
            session,
            actor,
            attempt,
            settled,
            is_complete=is_complete(session, attempt.attempt_id),
        )

    return True, ReservationNote()


def add_number(
    session: Session, attempt: AttemptUsage, void_reason: VoidReason | None = None
) -> SettlementRow:
    """The next settlement of the attempt. With a reason it has no lines: nothing is confirmed."""
    attempt.settlement_number += 1
    attempt.is_voided = void_reason is not None
    numbered = SettlementRow(
        attempt_id=attempt.attempt_id,
        number=attempt.settlement_number,
        void_reason=void_reason,
        started_at=attempt.started_at,
        effective_at=attempt.effective_at,
    )
    session.add(numbered)
    session.flush()

    return numbered


def _check_kind(attempt: AttemptUsage, settlement: Settlement) -> None:
    """A print is a demo print or the owner's own for good, from when it was first told."""
    is_known = attempt.uses is not None or attempt.settlement_number > 0

    if is_known and settlement.simulated != attempt.simulated:
        raise ConflictError(
            "A demo print cannot become a print of your own, or the other way around.",
            code="simulation_mismatch",
        )

    attempt.simulated = settlement.simulated
    attempt.label = settlement.label or attempt.label


def _note_repeat(session: Session, attempt: AttemptUsage, settlement: Settlement) -> None:
    """The spool's history lists it as "Already recorded". Not when something else was changed in
    the same form: then it isn't a repeat, though the grams are the same."""
    if settlement.also.result is None and not settlement.also.changes:
        session.add(
            RepeatedConfirmation(
                attempt_id=attempt.attempt_id, settlement_number=attempt.settlement_number
            )
        )
        session.flush()


def _close_reservations(session: Session, attempt: AttemptUsage) -> RunReservations:
    run_id = attempt.planned_run_id

    if run_id is None:
        return RunReservations()

    changed = close_run(session, attempt)

    return RunReservations(
        released=[row for row in changed if row.state == ReservationState.RELEASED],
        kept=run_outcomes.open_reservations(session, run_id),
    )


def _check_correction(attempt: AttemptUsage, settlement: Settlement) -> None:
    current_number = attempt.settlement_number
    context = {"current_number": current_number}

    if not attempt.is_settled:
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


def as_usage(line: SettlementLine) -> UsageLine:
    """With everything kept beside the line, so that booking it again loses nothing."""
    return UsageLine(
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
        after_weigh_in_g=line.after_weigh_in_g,
        part_after_unknown=line.part_after_unknown,
        waste_missing=line.waste_missing,
        estimate_g=line.estimate_g,
        estimate_was_current=line.estimate_was_current,
    )


def replace_lines(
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
                    began_at=entry.began_at,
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
    *,
    books_again: bool,
) -> None:
    named = {usage.spool_id for usage in added if usage.spool_id is not None}
    placement = load_placement(session, attempt, named, books_again=books_again)
    started_with = _first_estimates(session, attempt.attempt_id)
    from_slots: list[tuple[SettlementLine, bool]] = []

    for usage in added:
        placed = PlacedLine(attempt.started_at, None, ())

        if usage.spool_id is not None:
            placed = placement.place(usage, spools[usage.spool_id])

        estimate_g, was_current = started_with.get(
            usage.channel, (usage.estimate_g, usage.estimate_was_current)
        )
        line = SettlementLine(
            attempt_id=attempt.attempt_id,
            settlement_id=numbered.id,
            spool_id=usage.spool_id,
            channel=usage.channel,
            grams=usage.grams,
            provenance=usage.provenance,
            after_weigh_in_g=usage.after_weigh_in_g,
            part_after_unknown=usage.part_after_unknown,
            began_at=placed.began_at,
            split_at=placed.split_at,
            waste_missing=usage.waste_missing,
            estimate_g=estimate_g,
            estimate_was_current=was_current,
        )
        session.add(line)
        session.flush()

        if (
            usage.spool_id is not None
            and usage.spool_id in placement.provisional_starts
            and placed.split_at is None
        ):
            numbered.opened_lines = [*numbered.opened_lines, {PROVISIONAL_START_FACT: str(line.id)}]

        if usage.from_slot_history or usage.from_slot_uncertainty:
            from_slots.append((line, usage.from_slot_uncertainty))

        session.add_all(
            LedgerEntry(
                spool_id=usage.spool_id,
                kind=EntryKind.USAGE,
                grams=-part.grams,
                began_at=part.began_at,
                occurred_at=part.occurred_at,
                provenance=usage.provenance,
                settlement_line_id=line.id,
            )
            for part in placed.entries
        )

    note_slot_line_origins(session, from_slots)


def _first_estimates(
    session: Session, attempt_id: UUID
) -> dict[int | None, tuple[Decimal | None, bool | None]]:
    """Per colour, the estimate that was told first. A later one never replaces it."""
    first: dict[int | None, tuple[Decimal | None, bool | None]] = {}

    for line in session.scalars(
        select(SettlementLine)
        .where(
            SettlementLine.attempt_id == attempt_id,
            or_(
                SettlementLine.estimate_g.is_not(None),
                SettlementLine.estimate_was_current.is_not(None),
            ),
        )
        .order_by(SettlementLine.id)
    ):
        first.setdefault(line.channel, (line.estimate_g, line.estimate_was_current))

    return first
