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
from filamentry.core.errors import ConflictError, InvalidInputError, Issue
from filamentry.core.idempotency import run_once
from filamentry.core.quantities import format_decimal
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
    HOLDER_LINE_FACT,
    PROVISIONAL_START_FACT,
    carry_line_facts,
    note_booked_again,
    note_form,
    note_slot_line_origins,
)
from filamentry.spools.free_filament_order import Order
from filamentry.spools.inputs import not_negative_grams
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    RepeatedConfirmation,
    SettlementLine,
    SettlementRow,
    Spool,
)
from filamentry.spools.partial_usage import BLANK, check_overdraw, held_spools
from filamentry.spools.partial_usage import as_usage as as_usage
from filamentry.spools.placement import PlacedLine, PlacedUsage, load_placement
from filamentry.spools.print_contracts import VoidReason
from filamentry.spools.run_links import close_linked_run, close_run, link
from filamentry.spools.settlement_history import (
    RunReservations,
    describe_print,
    left_on,
    record_settlement,
)
from filamentry.spools.settlement_result import describe_settlement, is_complete
from filamentry.spools.stock import (
    lock_spools,
    lock_spools_in_use,
    mark_stock_changed,
    refuse_other_kind,
)


class _Receipt(BaseModel):
    """What is stored per request key."""

    number: int
    event_id: UUID | None = None


# --- Settling -----------------------------------------------------------------------------------


def settle_attempt(session: Session, actor: Actor, settlement: Settlement) -> SettlementResult:
    """Records the usage, updates balances and closes the run's reservation, in one step.

    The result describes the settlement that counts now, also when this was a repeat. The lines are
    booked as given. A blank form is one open line. Unallocated grams stay on the print.

    Raises ConflictError with code ``already_settled`` (different lines without ``corrects``),
    ``weigh_in_during_print`` (the order of a weigh-in and the usage is unclear: ask the owner) or
    ``weigh_in_not_during_print`` (grams "after the weighing" without a weigh-in during the print).
    """
    if not settlement.lines:
        settlement = replace(settlement, lines=(BLANK,))
    check_lines(settlement.lines)
    changed = False
    reservation_note = ReservationNote()

    def settle_once() -> _Receipt:
        nonlocal changed, reservation_note
        changed, reservation_note, event_id = settle_now(session, actor, settlement)
        number = lock_attempt(session, settlement.attempt_id).settlement_number

        if settlement.form_showed is not None:
            note_form(session, settlement.attempt_id, number, settlement.form_showed)
        elif changed:
            note_booked_again(session, settlement.attempt_id, number, settlement.lines)

        return _Receipt(number=number, event_id=event_id)

    with session.begin_nested():
        receipt = run_once(
            session,
            scope=f"spools.settle:{settlement.attempt_id}",
            key=settlement.request_key,
            request=_fingerprint(settlement),
            result_type=_Receipt,
            operation=settle_once,
        )

    described = describe_settlement(session, settlement.attempt_id, changed)

    return replace(described, reservations=reservation_note, event_id=receipt.event_id)


def check_lines(lines: Sequence[UsageLine]) -> None:
    if len(lines) > 64:
        message = "Use up to 64 filament lines."
        issue = Issue(code="too_many_lines", field="lines", message=message)
        raise InvalidInputError(message, code=issue.code, issues=[issue])

    keys: set[tuple[UUID, int | None]] = set()
    ids: set[UUID] = set()
    for index, line in enumerate(lines):
        if line.line_id is not None:
            if line.line_id in ids:
                raise _invalid_line(
                    index, line, "line_id", "This line was entered twice.", "duplicate_line"
                )
            ids.add(line.line_id)
        if line.spool_id is not None:
            key = line.spool_id, line.channel
            if key in keys:
                raise _invalid_line(
                    index,
                    line,
                    "channel",
                    "This spool and channel are listed twice. Add the amounts together.",
                    "duplicate_line",
                )
            keys.add(key)
        try:
            if line.grams is not None:
                not_negative_grams(line.grams, "used amount")
        except InvalidInputError as error:
            raise _invalid_line(index, line, "grams", error.detail) from error

        if line.after_weigh_in_g is None:
            continue

        field = "after_weigh_in_g"
        try:
            not_negative_grams(line.after_weigh_in_g, "amount used after the weighing")
        except InvalidInputError as error:
            raise _invalid_line(index, line, field, error.detail) from error

        if line.part_after_unknown and not line.is_at_least:
            raise _invalid_line(
                index, line, field, "Enter the amount used after weighing or leave it unknown."
            )

        if line.spool_id is None and not line.is_at_least:
            raise _invalid_line(index, line, "spool_id", "Choose the spool that was weighed.")

        if line.grams is not None and line.after_weigh_in_g > line.grams:
            raise _invalid_line(
                index, line, field, "The amount used after weighing exceeds the total."
            )


def _invalid_line(
    index: int, line: UsageLine, field: str, message: str, code: str = "invalid_input"
) -> InvalidInputError:
    issue = Issue(
        code=code,
        field=f"lines.{index}.{field}",
        row_id=str(line.line_id) if line.line_id else None,
        message=message,
    )
    return InvalidInputError(message, code=code, issues=[issue])


def _fingerprint(settlement: Settlement) -> dict[str, object]:
    """The part of a request that must be equal when its key is used again."""
    if settlement.quick is not None:
        return {
            "request": settlement.quick.model_dump(mode="json", exclude_unset=True),
            "corrects": settlement.corrects,
            "run": settlement.planned_run_id,
            "result": settlement.also.facts.get("result"),
            "simulated": settlement.simulated,
        }

    lines = [
        [
            str(line.spool_id),
            str(line.channel),
            None if line.grams is None else format_decimal(line.grams),
            line.provenance.value,
            None if line.after_weigh_in_g is None else format_decimal(line.after_weigh_in_g),
            str(line.part_after_unknown),
            *([str(line.weigh_in_id)] if line.weigh_in_id else []),
        ]
        for line in settlement.lines
    ]
    lines.sort(key=lambda row: tuple(value or "" for value in row))

    return {"lines": lines, "corrects": settlement.corrects, "simulated": settlement.simulated}


def settle_now(
    session: Session, actor: Actor, settlement: Settlement
) -> tuple[bool, ReservationNote, UUID | None]:
    """False when the attempt already has this usage; then the note is for the caller's entry."""
    attempt = lock_attempt(session, settlement.attempt_id)
    _check_kind(attempt, settlement)
    linked_now = link(session, attempt, settlement.planned_run_id)
    current = active_lines(session, attempt.attempt_id)
    # Also after everything was taken back: the next one starts anew.
    is_first = not attempt.is_settled

    if not settlement.lines:
        settlement = replace(settlement, lines=(BLANK,))
    replaced, added = _changed_lines(current, settlement.lines)

    if not is_first and not replaced and not added:
        if settlement.quick is not None and settlement.corrects is not None:
            _check_correction(attempt, settlement)
        # The same usage, but the owner now also said which planned run it was.
        note = close_linked_run(session, attempt) if linked_now else ReservationNote()

        if not linked_now:
            _note_repeat(session, attempt, settlement)

        return False, note, None

    _check_correction(attempt, settlement)

    if is_first:
        attempt.simulated = settlement.simulated
        attempt.started_at = settlement.times.started_at
        attempt.ended_after = settlement.times.ended_after
        # Without a known end, the print is certainly over by now.
        attempt.effective_at = settlement.times.ended_by or utc_now()

    named_spools = {line.spool_id for line in replaced} | {line.spool_id for line in added}
    touched = {spool_id for spool_id in named_spools if spool_id is not None}
    run_id = attempt.planned_run_id
    run_spools = set() if run_id is None else run_outcomes.spools_of_run(session, run_id)
    # An unallocated line can change what is free on any candidate in this inventory.
    held_before: set[UUID] = set()
    if None in named_spools:
        spools = lock_spools_in_use(session, touched | run_spools)
        session.flush()
        held_before = held_spools(session, attempt)
    else:
        spools = lock_spools(session, touched | run_spools)

    for line in added:
        if line.spool_id is not None:
            refuse_other_kind(spools[line.spool_id], simulated=attempt.simulated)

    used_before = None if is_first else [as_usage(line) for line in current]
    left_before = left_on(session, touched | run_spools)

    numbered = add_number(session, attempt)
    replace_lines(session, replaced, numbered)
    _add_lines(
        session,
        attempt,
        numbered,
        added,
        spools,
        books_again=settlement.books_again,
        allow_unsplit=settlement.quick is not None,
        replaced=replaced,
    )

    if settlement.quick is not None:
        session.flush()
        check_overdraw(session, settlement, left_before)

    if None in named_spools:
        session.flush()
        touched.update(held_before ^ held_spools(session, attempt))
    mark_stock_changed(session, touched)
    reservations = _close_reservations(session, attempt)

    event_id = None
    if settlement.record_event:
        settled = describe_print(
            session, attempt, settlement, used_before, left_before, reservations
        )
        event_id = record_settlement(
            session,
            actor,
            attempt,
            settled,
            is_complete=is_complete(session, attempt.attempt_id),
            usage_only=settlement.usage_only
            or (
                settlement.quick is not None
                and not settlement.also.facts
                and not settlement.also.result
                and not settlement.also.changes
            ),
        )

    return True, ReservationNote(), event_id


def _changed_lines(
    current: Sequence[SettlementLine], wanted: Sequence[UsageLine]
) -> tuple[list[SettlementLine], list[UsageLine]]:
    """One-to-one matching. Equal pending amounts are not interchangeable on a patch."""
    remaining = list(current)
    claimed = {line.line_id for line in wanted if line.line_id is not None}
    added = []
    for usage in wanted:
        match = next(
            (
                line
                for line in remaining
                if (
                    usage.line_id == line.line_id
                    or (usage.line_id is None and line.line_id not in claimed)
                )
                and as_usage(line) == usage
                and (usage.weigh_in_id is None or line.weigh_in_id == usage.weigh_in_id)
            ),
            None,
        )
        if match is None:
            added.append(usage)
        else:
            remaining.remove(match)

    return remaining, added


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


def _renumbered(usage: UsageLine, originals: dict[UUID, SettlementLine]) -> SettlementLine | None:
    """Only a change of slot label keeps the placement on the original spool."""
    original = originals.get(usage.line_id) if usage.line_id is not None else None
    if original is None or original.channel == usage.channel:
        return None
    return original if replace(usage, channel=original.channel) == as_usage(original) else None


def _add_lines(
    session: Session,
    attempt: AttemptUsage,
    numbered: SettlementRow,
    added: Sequence[UsageLine],
    spools: dict[UUID, Spool],
    *,
    books_again: bool,
    allow_unsplit: bool,
    replaced: Sequence[SettlementLine],
) -> None:
    named = {usage.spool_id for usage in added if usage.spool_id is not None}
    placement = load_placement(session, attempt, named, books_again=books_again)
    started_with = _first_estimates(session, attempt.attempt_id)
    from_slots: list[tuple[SettlementLine, bool]] = []
    originals = {line.line_id: line for line in replaced}
    # The detailed form sends the spool and channel but no ledger ID. A change of
    # grams on the holder mustn't move them to a feeder that used this spool too.
    holder_lines = {
        line.spool_id: line.line_id
        for line in replaced
        if line.channel is None and as_usage(line).from_holder
    }

    for usage in added:
        placed = PlacedLine(attempt.started_at, None, ())
        spool_id = usage.spool_id
        estimate_g, was_current = started_with.get(
            usage.channel, (usage.estimate_g, usage.estimate_was_current)
        )
        previous = originals.get(usage.line_id) if usage.line_id else None
        weighing = placement.answer_for(usage, previous)
        original = _renumbered(usage, originals)
        if original is not None:
            # Only the slot label changed. Recreate exactly the original stretches, even
            # when the scale reading that divided them has since been taken back.
            estimate_g, was_current = original.estimate_g, original.estimate_was_current
            placed = PlacedLine(
                original.began_at,
                original.split_at,
                tuple(
                    PlacedUsage(-entry.grams, entry.began_at, entry.occurred_at)
                    for entry in entries_of(session, [original.id])
                ),
            )
        elif (
            (usage.counted_at_log or placement.previously_logged(usage))
            and attempt.started_at is None
            and attempt.ended_after is None
            and usage.grams is not None
            and not usage.part_after_unknown
            and usage.after_weigh_in_g is None
        ):
            # Only the debit is ordered here. The physical start remains unknown,
            # so an earlier swap can still bring a second spool into this print.
            logged = attempt.effective_at
            assert logged is not None  # noqa: S101 - set before booking
            entries = (
                (PlacedUsage(usage.grams, logged, logged),) if spool_id and usage.grams else ()
            )
            placed = PlacedLine(logged, None, entries)
        elif spool_id is not None:
            if (
                allow_unsplit
                and usage.grams
                and usage.after_weigh_in_g is None
                and placement.order_of(spool_id) is Order.AROUND_ANCHOR
            ):
                usage = replace(usage, part_after_unknown=True)
            placed = placement.place(usage, spools[spool_id])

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

        if weighing is not None:
            numbered.opened_lines = [
                *numbered.opened_lines,
                {"answered_line_id": str(line.id), "weigh_in_id": str(weighing)},
            ]
        if usage.line_id is not None:
            numbered.opened_lines = [
                *numbered.opened_lines,
                {"replacement_id": str(line.id), "line_id": str(usage.line_id)},
            ]

        same_holder = spool_id in holder_lines and usage.line_id in (None, holder_lines[spool_id])
        if usage.channel is None and (usage.from_holder or same_holder):
            numbered.opened_lines = [*numbered.opened_lines, {HOLDER_LINE_FACT: str(line.id)}]

        if original is not None:
            carry_line_facts(original, line, numbered)
        elif (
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
