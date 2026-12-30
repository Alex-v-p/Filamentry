"""Fill only fields the owner sent. Resolve a line against this print, never by its position."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, InvalidInputError, Issue
from filamentry.core.quick_contracts import ResultPatch, warning_issue
from filamentry.core.quick_contracts import UsageLine as Edit
from filamentry.core.signals import Provenance
from filamentry.spools.attempts import active_lines
from filamentry.spools.books import load_books
from filamentry.spools.contracts import Settlement, UsageLine
from filamentry.spools.forms_shown import HOLDER_LINE_FACT, slot_line_ids, uncertain_line_ids
from filamentry.spools.inputs import grams_text
from filamentry.spools.models import AttemptUsage, SettlementLine
from filamentry.spools.open_uses import open_uses
from filamentry.spools.print_facts import CONFIRMED_AMOUNTS
from filamentry.spools.print_rows import load_prints
from filamentry.spools.settlement_result import print_on

BLANK = UsageLine(None, None, None, Provenance.MANUAL)


def as_usage(line: SettlementLine) -> UsageLine:
    """Everything kept beside the line, so that booking it again loses nothing."""
    return UsageLine(
        spool_id=line.spool_id,
        channel=line.channel,
        grams=line.grams,
        provenance=Provenance(line.provenance),
        after_weigh_in_g=line.after_weigh_in_g,
        part_after_unknown=line.part_after_unknown,
        weigh_in_id=line.weigh_in_id,
        counted_at_log=line.counted_at_log,
        waste_missing=line.waste_missing,
        estimate_g=line.estimate_g,
        estimate_was_current=line.estimate_was_current,
        line_id=line.line_id,
        from_holder=bool(
            line.booking and {HOLDER_LINE_FACT: str(line.id)} in (line.booking.opened_lines or ())
        ),
    )


def usage_lines(
    session: Session,
    attempt_id: UUID,
    request: ResultPatch,
    *,
    failed: bool = False,
    waiting: Sequence[UsageLine] | None = None,
) -> tuple[UsageLine, ...]:
    """Expand F1 lines under the caller's print lock. Pass the original request to Settlement.quick.

    An omitted collection leaves usage alone. Null clears it. An edit with an ID must refer to a
    current line of this attempt. Without an ID a known accounting key can identify a line, but
    two unallocated lines, even identical ones, are always separate pieces of evidence.
    """
    # A print waiting for the same-print decision has saved answers but no booking yet.
    current = list(waiting) if waiting is not None else _booked(session, attempt_id)
    if "lines" not in request.model_fields_set:
        lines = current
    elif request.lines is None:
        lines = []
    else:
        lines = _edited(current, request.lines, patch=request.patch)

    return (without_estimates(lines) if failed else tuple(lines)) or (BLANK,)


def _booked(session: Session, attempt_id: UUID) -> list[UsageLine]:
    active = active_lines(session, attempt_id)
    origins = {line.booking for line in active}
    from_slots = slot_line_ids(origins)
    uncertain = uncertain_line_ids(origins)

    return [
        replace(
            as_usage(line),
            from_slot_history=line.id in from_slots,
            from_slot_uncertainty=line.id in uncertain,
        )
        for line in active
    ]


def without_estimates(lines: Sequence[UsageLine]) -> tuple[UsageLine, ...]:
    """A failed or cancelled plate says nothing about how many grams were consumed."""
    return tuple(
        line
        if line.provenance in CONFIRMED_AMOUNTS
        else replace(
            line,
            grams=None,
            after_weigh_in_g=None,
            weigh_in_id=None,
            part_after_unknown=False,
            provenance=Provenance.MANUAL,
            waste_missing=False,
        )
        for line in lines
    )


def _edited(current: list[UsageLine], edits: Sequence[Edit], *, patch: bool) -> list[UsageLine]:
    # Waiting answers have no ledger IDs. Keep each occurrence, even equal unknowns.
    by_id = {line.line_id: i for i, line in enumerate(current) if line.line_id is not None}
    by_key = {(line.spool_id, line.channel): i for i, line in enumerate(current) if line.spool_id}
    touched: set[int] = set()
    changed = []

    for index, edit in enumerate(edits):
        if edit.line_id is not None:
            match = by_id.get(edit.line_id)
            if match is None:
                message = "This filament line has changed. Open the print again."
                issue = Issue(
                    code="line_outdated",
                    field=f"lines.{index}.line_id",
                    row_id=str(edit.line_id),
                    message=message,
                )
                raise ConflictError(message, code=issue.code, issues=[issue])
        elif edit.spool_id is not None:
            match = by_key.get((edit.spool_id, edit.channel))
        else:
            match = None

        old = None
        if match is not None:
            old = current[match]
            if match in touched:
                issue = Issue(
                    code="duplicate_line",
                    field=f"lines.{index}.line_id",
                    row_id=str(old.line_id) if old.line_id else None,
                    message="This filament line was entered twice.",
                )
                raise InvalidInputError(issue.message, code=issue.code, issues=[issue])
            touched.add(match)
        changed.append(edit_line(old, edit, patch=patch))

    # Request order first, so that warning paths still point at the owner's entries.
    if patch:
        changed.extend(line for i, line in enumerate(current) if i not in touched)

    return changed


def with_minimum(line: UsageLine, known_g: Decimal | None) -> UsageLine:
    """Keep the known part, without attaching it to a different scale reading."""
    return replace(
        line,
        grams=None,
        weigh_in_id=None,
        after_weigh_in_g=known_g or None,
        part_after_unknown=bool(known_g),
    )


def on_other_spool(line: UsageLine, spool_id: UUID | None, *, is_unclear: bool) -> UsageLine:
    """A split belongs to the old spool. Its known grams belong to the print."""
    if line.grams is None:
        return with_minimum(replace(line, spool_id=spool_id), line.after_weigh_in_g)

    return replace(
        line,
        spool_id=spool_id,
        weigh_in_id=None,
        after_weigh_in_g=None,
        part_after_unknown=is_unclear,
    )


def edit_line(old: UsageLine | None, edit: Edit, *, patch: bool) -> UsageLine:
    fields = edit.model_fields_set
    base = old if old is not None and patch else BLANK
    spool = edit.spool_id if "spool_id" in fields else base.spool_id
    changed_spool = spool != base.spool_id
    grams = edit.grams if "grams" in fields else base.grams
    # Changing the spool is not a new log. An existing unsplit total is
    # still unsplit unless this edit supplies a new answer.
    placed = (
        on_other_spool(
            base, spool, is_unclear=base.part_after_unknown or base.after_weigh_in_g is not None
        )
        if changed_spool
        else base
    )
    after, unknown = placed.after_weigh_in_g, placed.part_after_unknown
    if placed.is_at_least and grams is not None:
        # A total replaces the provisional minimum. It says nothing about a split.
        after, unknown = None, False
    origin = base.provenance

    # Omission (including the old client's null + false) isn't an answer.
    weighing = placed.weigh_in_id
    if edit.after_weigh_in_g is not None or edit.part_after_unknown:
        after, unknown, weighing = edit.after_weigh_in_g, edit.part_after_unknown, edit.weigh_in_id
        if unknown and grams is None and base.grams is not None:
            grams = base.grams
    if "provenance" in fields:
        origin = edit.provenance
    elif grams != base.grams or (changed_spool and origin is Provenance.MEASURED):
        origin = Provenance.MANUAL

    # The full form echoes untouched suggestions. Only an actual edit may turn a
    # generated gap into an independent hold that survives a corrected swap time.
    owner_named = changed_spool or grams != base.grams or grams is not None
    return replace(
        base,
        from_slot_history=base.from_slot_history and not owner_named,
        from_slot_uncertainty=base.from_slot_uncertainty and not owner_named,
        from_holder=old is not None and old.from_holder and spool == old.spool_id,
        line_id=old.line_id if old else None,
        spool_id=spool,
        channel=edit.channel if "channel" in fields else base.channel,
        grams=grams,
        provenance=origin,
        waste_missing=base.waste_missing and origin not in CONFIRMED_AMOUNTS,
        weigh_in_id=weighing,
        after_weigh_in_g=after,
        part_after_unknown=unknown,
    )


def held_spools(session: Session, attempt: AttemptUsage) -> set[UUID]:
    """The same possible spools as the stock reader, before or after changing an allocation."""
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt.attempt_id])
    return {use.spool.spool_id for use in open_uses(rows, attempt)}


def check_overdraw(
    session: Session,
    settlement: Settlement,
    before: dict[UUID, Decimal | None],
) -> None:
    """Compare actual changes under lock. A later anchor, or a smaller correction, can't warn."""
    request = settlement.quick
    if request is None:
        return

    warnings = []
    for spool_id, book in load_books(session, before).items():
        left = before[spool_id]
        now = book.free.net_g
        if left is None or now is None or now >= min(Decimal(0), left):
            continue

        judged = print_on(book, settlement.attempt_id)
        if judged is None or not judged.came_off:
            continue

        # A correction replaces the old charge. Compare the full new debit with what the
        # spool held without this print, excluding anything the last weighing already saw.
        used = sum((p.grams for p in judged.came_off if p.grams is not None), Decimal(0))
        index, line = next(
            (i, one) for i, one in enumerate(settlement.lines) if one.spool_id == spool_id
        )
        spool = book.spool
        message = (
            f"You entered {grams_text(used)}. "
            f"We thought {grams_text(max(Decimal(0), now + used))} was left on {spool.label}."
        )
        issue = Issue(
            code="more_than_left",
            field=f"lines.{index}.grams",
            row_id=str(line.line_id) if line.line_id else None,
            message=message,
            kind="warning",
        )
        # New manual logs get a fresh attempt ID on retry. Bind those to the submitted form.
        new_log = request.version is None and not settlement.record_event
        target = "log" if new_log else str(settlement.attempt_id)
        warning = warning_issue(
            issue,
            request=request,
            scope=f"usage:{target}:{settlement.planned_run_id}:{spool_id}",
            current_basis=f"{spool.stock_revision}:{left}:{now}:{settlement.corrects}",
        )
        if warning:
            warnings.append(warning)

    if settlement.preview_tokens is not None:
        settlement.preview_tokens.extend(w.token for w in warnings if w.token)
        return
    if warnings:
        raise ConflictError(warnings[0].message, code=warnings[0].code, issues=warnings)
