"""The one entry about accepting the estimates of several prints in one step (D9).

Settling and ``completion.confirm`` write nothing then, so this entry is the result of each of the
prints. The facts of a print are with its item, where a later correction looks for them.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.printer import history, history_estimate_text
from filamentry.printer.completion_history import Confirmed, ended_by
from filamentry.printer.history_format import said_by
from filamentry.printer.history_reservations import ReservedFilament
from filamentry.printer.history_results import outcome_line
from filamentry.printer.history_subject import PrintSubject, subject_of
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.contracts import SETTLEMENT_NUMBER_FACT


@dataclass(frozen=True)
class AcceptedEstimate:
    """One print that was saved. ``unused`` was reserved for it on spools that it didn't use."""

    attempt: Attempt
    confirmed: Confirmed
    unused: Sequence[ReservedFilament]


@dataclass(frozen=True)
class _SavedPrint:
    accepted: AcceptedEstimate
    subject: PrintSubject
    # Without an "Unknown spool" that stays open.
    used: dict[UUID, Decimal]

    @property
    def grams(self) -> Decimal:
        return sum(self.used.values(), Decimal(0))


def record_accepted(
    session: Session, actor: Actor, accepted: Sequence[AcceptedEstimate]
) -> UUID | None:
    """``accepted`` are only the prints that were saved; without any there is no entry."""
    if not accepted:
        return None

    prints = [
        _SavedPrint(one, subject_of(session, one.attempt), _used_per_spool(one.attempt))
        for one in accepted
    ]
    words = history_estimate_text.estimates_accepted([(one.subject, one.grams) for one in prints])
    general = said_by(actor, words.sentence)
    ends_undo: dict[str, str] = {}

    for one in prints:
        attempt = one.accepted.attempt
        ends_undo |= {
            **history.uses(one.subject),
            **ended_by(attempt, one.accepted.confirmed),
            **history.changed(spools.usage_value(attempt.id)),
        }

    items = [
        *(_print_item(actor, one) for one in prints),
        *_model_items(actor, prints),
        *_spool_items(session, prints),
        *_other_items(prints),
    ]
    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="ledger.consumed_together",
            target_type="attempt",
            # Like every change of several things at once, it has no target of its own.
            target_id=None,
            sentence=words.sentence,
            detail=words.detail,
            items=tuple(
                replace(item, sentence=general)
                if item.kind in ("model", "spool") and item.sentence is None
                else item
                for item in items
            ),
            changes={"used": change(None, _loggable_usage(prints))},
            # Offered in the message right after it, not in the history: see ``undoing``.
            undo=history.while_unchanged(
                *(history.outcome(one.accepted.attempt.id) for one in prints)
            ),
            ends_undo=ends_undo,
        ),
    )


def _used_per_spool(attempt: Attempt) -> dict[UUID, Decimal]:
    used: dict[UUID, Decimal] = {}

    for line in attempt.usage_lines:
        if line["spool_id"] is None or line["grams"] is None:
            continue

        spool_id = UUID(line["spool_id"])
        used[spool_id] = used.get(spool_id, Decimal(0)) + Decimal(line["grams"])

    return used


def _loggable_usage(prints: Sequence[_SavedPrint]) -> dict[str, Any]:
    return {str(one.accepted.attempt.id): one.accepted.attempt.usage_lines for one in prints}


def _print_item(actor: Actor, saved: _SavedPrint) -> LinkedItem:
    attempt, after = saved.accepted.attempt, saved.accepted.confirmed.after
    words = history_estimate_text.estimate_of_print(actor, outcome_line(after), saved.grams)

    return replace(
        saved.subject.print,
        sentence=words.sentence,
        detail=words.detail,
        facts={
            history.RESULT_FACT: after.state.value,
            SETTLEMENT_NUMBER_FACT: attempt.settlement_number,
        },
    )


def _model_items(actor: Actor, prints: Sequence[_SavedPrint]) -> list[LinkedItem]:
    """A model with one of these prints says what its own entry would; else only the total."""
    per_model: dict[UUID, list[_SavedPrint]] = {}

    for one in prints:
        if one.subject.model is not None:
            per_model.setdefault(one.subject.model.id, []).append(one)

    items = []

    for of_model in per_model.values():
        first = of_model[0]
        assert first.subject.model is not None  # noqa: S101 - that is how they were grouped

        if len(of_model) == 1:
            after = first.accepted.confirmed.after
            words = history_estimate_text.estimate_of_model(
                actor, first.subject, outcome_line(after), first.grams
            )
        else:
            grams = sum((one.grams for one in of_model), Decimal(0))
            words = history_estimate_text.estimates_of_model(actor, len(of_model), grams)

        items.append(replace(first.subject.model, sentence=words.sentence, detail=words.detail))

    return items


def _spool_items(session: Session, prints: Sequence[_SavedPrint]) -> list[LinkedItem]:
    """What all these prints together used of each spool, or left free on it."""
    used: dict[UUID, Decimal] = {}
    unused: dict[UUID, ReservedFilament] = {}

    for one in prints:
        for spool_id, grams in one.used.items():
            used[spool_id] = used.get(spool_id, Decimal(0)) + grams

        for reserved in one.accepted.unused:
            known = unused.get(reserved.spool.id)
            grams = reserved.grams + (known.grams if known else Decimal(0))
            unused[reserved.spool.id] = replace(reserved, grams=grams)

    return [
        *(
            replace(spool, detail=history_estimate_text.used_of_spool(used[spool_id]))
            for spool_id, spool in history.spool_items(session, used).items()
        ),
        *history.unused_spools(one for one in unused.values() if one.spool.id not in used),
    ]


def _other_items(prints: Sequence[_SavedPrint]) -> list[LinkedItem]:
    """The plates, parts and revisions, each once. A model that isn't named has none of its own."""
    named = {one.subject.model.id for one in prints if one.subject.model is not None}
    others = {item.id: item for one in prints for item in one.subject.items if item.id not in named}

    return list(others.values())
