"""What the history says about reserved filament.

A reservation is never an entry of its own (D9, "A reservation"): these are the line and the items
that go into the entry of the plan or the print.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from string.templatelib import Template
from uuid import UUID

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import change
from filamentry.core.quantities import format_decimal
from filamentry.spools.contracts import ReservationNote
from filamentry.spools.history_format import (
    amount,
    in_code_order,
    number_word,
    spool_item,
    who,
)
from filamentry.spools.models import Spool


@dataclass(frozen=True)
class HeldFilament:
    """What one planned print holds of one spool."""

    planned_run_id: UUID
    label: str
    spool: Spool
    channel: int | None
    grams: Decimal

    @property
    def run(self) -> LinkedItem:
        return LinkedItem("planned_run", self.planned_run_id, self.label)


def plan_note(
    actor: Actor,
    before: Sequence[HeldFilament],
    after: Sequence[HeldFilament],
    models: Sequence[LinkedItem],
) -> ReservationNote:
    """For the entry of a plan.

    ``before`` and ``after`` are everything its plates hold, also what stays.
    """
    if not before and not after:
        return ReservationNote()

    total_before_g = _total(before)
    total_g = _total(after)

    if not before:
        detail = t"Reserved {amount(total_g)}: {amounts(after)}."
    elif not after:
        detail = t"{amount(total_before_g)} is free again."
    elif total_before_g == total_g:
        detail = t"Reserved {amount(total_g)}."
    else:
        detail = t"Reserved {amount(total_before_g)} to {amount(total_g)}."

    changes = {}

    if total_before_g != total_g:
        changes["reserved_g"] = change(
            format_decimal(total_before_g) if before else None,
            format_decimal(total_g) if after else None,
            "g",
        )

    return ReservationNote(
        detail=detail,
        items=(*_own_reservations(actor, before, after, models), *_runs([*before, *after])),
        changes=changes,
    )


def closed_note(
    released: Sequence[HeldFilament],
    kept: Sequence[HeldFilament],
    used: Sequence[HeldFilament],
) -> ReservationNote:
    """For the entry of a print that turned out to be a planned one, and was confirmed before.

    ``kept``: what it used is still unknown, which is the only thing worth a line: ending as usual
    isn't mentioned. ``released``: reserved, and not used after all.
    """
    items = {spool.id: spool_item(spool) for spool in spools_of(used)}

    for item in held_items(released, "Not used. Its {} is free again"):
        items.setdefault(item.id, item)

    # A colour that keeps waiting counts over another colour of the same spool.
    items.update({item.id: item for item in held_items(kept, "Its {} stays reserved")})

    return ReservationNote(
        detail=reserved_while_unknown(kept),
        items=(*items.values(), *_runs([*released, *kept, *used])),
    )


def restored_note(
    closed: Sequence[HeldFilament], waiting: Sequence[HeldFilament]
) -> ReservationNote:
    """For the entry of a print that was unlinked from a planned one.

    Only what had been ``closed`` comes back. What was ``waiting`` for usage stayed reserved all
    along, so its spool and plan are linked without a word about it.
    """
    if not closed and not waiting:
        return ReservationNote()

    detail: Wording | None = None

    if closed:
        verb = "is" if len(spools_of(closed)) == 1 else "are"
        detail = t"{amounts(closed)} {verb} reserved again."

    only_waiting = [spool_item(spool) for spool in spools_of(not_in(waiting, closed))]

    return ReservationNote(
        detail=detail,
        items=(
            *held_items(closed, "Its {} is reserved again"),
            *only_waiting,
            *_runs([*closed, *waiting]),
        ),
    )


def held_items(
    held: Sequence[HeldFilament], detail: str, sentence: Wording | None = None
) -> list[LinkedItem]:
    """Spools with a line of their own. ``detail`` has {} where the grams of the spool go."""
    grams = per_spool(held)

    return [
        spool_item(spool, sentence, detail.format(amount(grams[spool.id])))
        for spool in spools_of(held)
    ]


def reserved_while_unknown(held: Sequence[HeldFilament], *, again: bool = False) -> Wording | None:
    """``again``: it had ended, until a correction made the grams unknown."""
    if not held:
        return None

    is_one = len(spools_of(held)) == 1

    if again:
        verb = "is" if is_one else "are"

        return t"{amounts(held)} {verb} reserved again."

    state = "stays reserved" if is_one else "stay reserved"

    return t"{amounts(held)} {state}, because what it used is unknown."


def _own_reservations(
    actor: Actor,
    before: Sequence[HeldFilament],
    after: Sequence[HeldFilament],
    models: Sequence[LinkedItem],
) -> list[LinkedItem]:
    """What a spool shows: "You reserved 565 g", "For six plates of NAS enclosure"."""
    items = []

    for spool in spools_of([*before, *after]):
        old = [held for held in before if held.spool.id == spool.id]
        new = [held for held in after if held.spool.id == spool.id]
        old_g = sum((held.grams for held in old), Decimal(0))
        new_g = sum((held.grams for held in new), Decimal(0))

        if set(old) == set(new):
            items.append(spool_item(spool))
            continue

        if not new:
            own = f"released {amount(old_g)}"
        elif old and old_g != new_g:
            own = f"changed what is reserved from {amount(old_g)} to {amount(new_g)}"
        else:
            own = f"reserved {amount(new_g)}"

        planned = _planned_prints(new or old, models)
        items.append(spool_item(spool, f"{who(actor)} {own}", t"For {planned}"))

    return items


def _planned_prints(held: Sequence[HeldFilament], models: Sequence[LinkedItem]) -> Wording:
    """ "six plates of NAS enclosure", or the one plate by its name."""
    runs = _runs(held)

    if len(runs) == 1 and not models:
        return t"{runs[0]}"

    plates = f"{number_word(len(runs))} plate{'' if len(runs) == 1 else 's'}"

    return t"{plates} of {list(models)}" if models else plates


def not_in(held: Sequence[HeldFilament], others: Sequence[HeldFilament]) -> list[HeldFilament]:
    """A spool has one text of its own per entry, also when only one of its colours ended."""
    spool_ids = {other.spool.id for other in others}

    return [one for one in held if one.spool.id not in spool_ids]


def spools_of(held: Sequence[HeldFilament]) -> list[Spool]:
    return in_code_order({one.spool.id: one.spool for one in held})


def _runs(held: Sequence[HeldFilament]) -> list[LinkedItem]:
    return list({one.planned_run_id: one.run for one in held}.values())


def per_spool(held: Sequence[HeldFilament]) -> dict[UUID, Decimal]:
    totals: dict[UUID, Decimal] = {}

    for one in held:
        totals[one.spool.id] = totals.get(one.spool.id, Decimal(0)) + one.grams

    return totals


def amounts(held: Sequence[HeldFilament]) -> list[Template]:
    """ "174 g Black A B-04 and 565 g White W-02"."""
    totals = per_spool(held)

    return [t"{amount(totals[spool.id])} {spool_item(spool)}" for spool in spools_of(held)]


def _total(held: Sequence[HeldFilament]) -> Decimal:
    return sum((one.grams for one in held), Decimal(0))
