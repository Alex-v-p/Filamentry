"""Writing the printer module's history: what an entry belongs to, and what ends its undo.

The sentences are in ``history_text``. A confirmation with grams is written by the ledger, which
gets the words of this module with it (``spools.contracts.PrintChanges``).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NO_UNDO,
    ActivityEntry,
    ActivityEvent,
    ActivityFilter,
    ActivityOutcome,
    ActivityResult,
    Actor,
    ActorType,
    LinkedItem,
    UndoRule,
)
from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.printer.history_format import said_by
from filamentry.printer.history_reservations import Reservations, ReservedFilament
from filamentry.printer.history_subject import PrintSubject
from filamentry.printer.history_text import Words
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import as_usage
from filamentry.spools import service as spools
from filamentry.spools.contracts import ReservationState, UsageLine

PRINTER = Actor(ActorType.CONNECTOR, "printer")

# The fact that marks an entry in which the owner said how the print turned out. An entry about
# several prints has it with the item of each print.
RESULT_FACT = "result"

# The entry that was taken back, on the entry of its undo. The ledger's entries can't be marked as
# undone, because D9 gives them no undo.
UNDOES_FACT = "undoes"

_RESULT_ACTIONS = (
    "attempt.undone",
    "attempt.logged",
    "attempt.updated",
    "attempt.kept_apart",
    "attempt.put_back",
    "ledger.consumed",
    "ledger.corrected",
    "ledger.simulated",
    "ledger.consumed_together",
)

# Newest first, so the last result is among the first few.
_LOOK_BACK = 50

_KEEPS_FILAMENT = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)


# --- The values that entries change, and that an undo needs unchanged ----------------------------


def link(attempt_id: UUID) -> str:
    """Which plate and planned print it was, or that it is of nothing in the library."""
    return f"print.link:{attempt_id}"


def contents(attempt_id: UUID) -> str:
    return f"print.contents:{attempt_id}"


def pieces(attempt_id: UUID) -> str:
    return f"print.pieces:{attempt_id}"


def outcome(attempt_id: UUID) -> str:
    return f"print.outcome:{attempt_id}"


def note(attempt_id: UUID) -> str:
    return f"print.note:{attempt_id}"


def photo(attempt_id: UUID) -> str:
    return f"print.photo:{attempt_id}"


def everything_about(attempt_id: UUID) -> tuple[str, ...]:
    return tuple(value(attempt_id) for value in (link, contents, pieces, outcome, note, photo))


def while_unchanged(*values: str) -> UndoRule:
    """Can be undone as long as these are still what the entry made of them."""
    return UndoRule(possible=True, depends_on=values)


def changed(*values: str) -> dict[str, str]:
    """The ``ends_undo`` of an entry that gives these a new value."""
    return dict.fromkeys(values, CHANGED_SINCE)


# --- Writing --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class About:
    """What an entry belongs to: the print, everything it is of and its spools.

    ``others``: its planned print, and what it was linked to until now. A thing that is named twice
    counts once, with the words it was given first.
    """

    subject: PrintSubject
    spools: tuple[LinkedItem, ...] = ()
    others: tuple[LinkedItem, ...] = ()


def log(
    session: Session,
    actor: Actor,
    action: str,
    attempt: Attempt,
    about: About,
    words: Words,
    *,
    changes: Mapping[str, Any] | None = None,
    facts: Mapping[str, Any] | None = None,
    undo: UndoRule = NO_UNDO,
    ends_undo: Mapping[str, str] | None = None,
    result: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    occurred_at: datetime | None = None,
    corrects: ActivityEntry | None = None,
    dedupe_key: str | None = None,
) -> UUID:
    """Writes one entry about a print and returns its ID.

    Every entry says that what the print is of was used (``uses``).
    """
    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="attempt",
            target_id=attempt.id,
            target_label=about.subject.print.name,
            sentence=words.sentence,
            detail=words.detail,
            items=items_of(actor, about, words),
            changes=dict(changes or {}),
            facts=dict(facts or {}),
            outcome=result,
            occurred_at=occurred_at,
            # What the owner does is never a sample, also not on a recorded print.
            sample=attempt.simulated and actor.type is not ActorType.OWNER,
            undo=undo,
            ends_undo={**uses(about.subject), **(ends_undo or {})},
            corrects_event_id=corrects.id if corrects else None,
            dedupe_key=dedupe_key,
        ),
    )


def uses(subject: PrintSubject) -> dict[str, str]:
    """What a print is of was used, so adding that plate or revision can't be undone any more."""
    used = [library.revision_unused(revision) for revision in subject.revision_ids]

    if subject.plate is not None:
        used.append(imports.plate_unused(subject.plate.id))

    return dict.fromkeys(used, "printed")


def items_of(actor: Actor, about: About, words: Words) -> tuple[LinkedItem, ...]:
    """Each with its own words, where the history of that item starts with who did it."""
    subject = about.subject
    linked = {
        item.id: item
        for item in reversed((*subject.items, *about.spools, *about.others))
        if item.id != subject.print.id
    }

    # It starts with the name of the print, so it reads the same everywhere.
    if words.in_print is None:
        return (subject.print, *reversed(linked.values()))

    general = said_by(actor, words.sentence)
    own_items = [replace(subject.print, sentence=words.in_print, detail=words.detail)]

    for item in reversed(linked.values()):
        if subject.model is not None and item.id == subject.model.id:
            own_items.append(replace(item, sentence=words.in_model, detail=words.detail))
        elif item.kind in ("model", "spool"):
            own_items.append(replace(item, sentence=general, detail=item.detail or words.detail))
        else:
            own_items.append(item)

    return tuple(own_items)


# --- Spools and reservations ----------------------------------------------------------------------


def used_spools(session: Session, attempt: Attempt) -> tuple[LinkedItem, ...]:
    """The spools of the confirmed usage."""
    named = {UUID(line["spool_id"]) for line in attempt.usage_lines if line["spool_id"]}

    return tuple(spool_items(session, named).values())


def spool_items(session: Session, spool_ids: Iterable[UUID]) -> dict[UUID, LinkedItem]:
    """By the code on the spool. One that is gone since is left out."""
    return {
        stock.spool_id: LinkedItem("spool", stock.spool_id, stock.label, stock.code)
        for stock in spools.list_stock(session, list(spool_ids))
    }


def reserved_for(session: Session, planned_run_id: UUID | None) -> list[ReservedFilament]:
    """What a planned print keeps now, per spool."""
    if planned_run_id is None:
        return []

    grams: dict[UUID, Decimal] = {}

    for reservation in spools.reservations_for_runs(session, [planned_run_id])[planned_run_id]:
        if reservation.state in _KEEPS_FILAMENT:
            spool_id = reservation.line.spool_id
            grams[spool_id] = grams.get(spool_id, Decimal(0)) + reservation.line.reserved_g

    return [
        ReservedFilament(spool, grams[spool_id])
        for spool_id, spool in spool_items(session, grams).items()
    ]


def used(session: Session, attempt: Attempt) -> list[tuple[Decimal | None, LinkedItem | None]]:
    """The confirmed lines, for a sentence. None: unknown grams, or an unknown spool."""
    return lines_in_words(session, as_usage(attempt.usage_lines))


def lines_in_words(
    session: Session, lines: Iterable[UsageLine]
) -> list[tuple[Decimal | None, LinkedItem | None]]:
    named = list(lines)
    items = spool_items(session, {line.spool_id for line in named if line.spool_id is not None})

    return [
        (line.grams, None if line.spool_id is None else items.get(line.spool_id)) for line in named
    ]


def unused_spools(reserved: Iterable[ReservedFilament]) -> tuple[LinkedItem, ...]:
    """Spools that a confirmed print didn't use, each with the line for its own history."""
    return Reservations(unused=tuple(reserved)).spools


def came_back(
    before: Sequence[ReservedFilament], after: Sequence[ReservedFilament]
) -> list[ReservedFilament]:
    """What is reserved now and was not before."""
    reserved_before = {one.spool.id for one in before}

    return [one for one in after if one.spool.id not in reserved_before]


def planned_run(session: Session, attempt: Attempt) -> tuple[LinkedItem, ...]:
    """The planned print it is linked to, if any."""
    return run_items(session, attempt.planned_run_id)


def run_items(session: Session, *planned_run_ids: UUID | None) -> tuple[LinkedItem, ...]:
    """By the label that its reservations have; without any it has no name here."""
    named = [run_id for run_id in planned_run_ids if run_id is not None]
    items = []

    for run_id, reservations in spools.reservations_for_runs(session, named).items():
        label = reservations[0].line.label if reservations else None
        items.append(LinkedItem("planned_run", run_id, label))

    return tuple(items)


# --- Earlier entries ------------------------------------------------------------------------------


def last_result(session: Session, attempt_id: UUID) -> ActivityEntry | None:
    """The newest entry in which the owner said how this print turned out."""
    entries, _ = activity.list_events(
        session,
        ActivityFilter(item_ids=(attempt_id,), actions=_RESULT_ACTIONS),
        limit=_LOOK_BACK,
    )

    undone = {entry.facts.get(UNDOES_FACT) for entry in entries}

    return next(
        (
            entry
            for entry in entries
            if _has_result_of(entry, attempt_id)
            and entry.result is not ActivityResult.UNDONE
            and str(entry.id) not in undone
        ),
        None,
    )


def _has_result_of(entry: ActivityEntry, attempt_id: UUID) -> bool:
    if entry.target_id == attempt_id and RESULT_FACT in entry.facts:
        return True

    # An entry about several prints has the result of each under its ID, or with its item.
    if RESULT_FACT in entry.facts.get(str(attempt_id), {}):
        return True

    return any(item.id == attempt_id and RESULT_FACT in item.facts for item in entry.items)


def newest_entry(session: Session, attempt_id: UUID) -> ActivityEntry | None:
    entries, _ = activity.list_events(session, ActivityFilter(item_ids=(attempt_id,)), limit=1)

    return entries[0] if entries else None
