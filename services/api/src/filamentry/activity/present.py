"""What only the other modules know about an entry: is it answered, is it gone, can it be undone.

They tell through the ``UndoRegistry`` (``core/undo.py``). The entry itself never changes.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import (
    DEMO_REMOVED,
    NOT_OFFERED,
    ActivityEntry,
    ActivityResult,
    EntryItem,
    LinkPart,
    SentencePart,
    TextPart,
    UndoAvailability,
    UndoState,
)
from filamentry.activity.models import ActivityRecord
from filamentry.activity.undo import root_id_of
from filamentry.core.undo import UndoRegistry, Waiting

# Nobody saved anything yet, so the answer decides how these read. A failed print stays failed.
_UNDECIDED = (ActivityResult.PROPOSED, ActivityResult.SEEN)

_RESULT_OF: dict[Waiting, ActivityResult] = {
    Waiting.OPEN: ActivityResult.PROPOSED,
    Waiting.ACCEPTED: ActivityResult.SUCCEEDED,
    Waiting.REJECTED: ActivityResult.REJECTED,
    Waiting.OVER: ActivityResult.SEEN,
}


@dataclass(frozen=True)
class _Gone:
    """Of the things in some entries, those that don't exist any more."""

    ids: frozenset[UUID]
    # Without those that an undo can bring back.
    for_good: frozenset[UUID]
    # Those that the owner deleted himself. What went along with them (the parts of a model) or with
    # the demo data has no entry of its own, so it isn't here.
    deleted: frozenset[UUID]


def as_things_are_now(
    session: Session,
    registry: UndoRegistry,
    rows: Sequence[ActivityRecord],
    entries: Sequence[ActivityEntry],
) -> list[ActivityEntry]:
    """``rows`` are those of the ``entries``, in the same order."""
    gone = _gone_things(session, registry, entries)
    questions = _questions(session, registry, entries)
    first_actions = _first_actions(session, rows)
    print_undos = (
        registry.print_undos(
            session, [entry.id for entry in entries if entry.target_type == "attempt"]
        )
        if registry.print_undos
        else {}
    )
    now = []

    for entry, first_action in zip(entries, first_actions, strict=True):
        lost = _things_lost(entry, gone)
        waiting = Waiting.OVER if lost else questions.get(entry.id)
        handler = registry.handler_for(first_action)
        has_undo = handler is not None and (
            handler.supports_entry is None or handler.supports_entry(entry)
        )

        now.append(
            replace(
                _without_dead_links(entry, gone),
                facts={**entry.facts, "print_undo_id": str(print_undos[entry.id])}
                if entry.id in print_undos and not lost
                else entry.facts,
                result=_result(entry, waiting),
                is_waiting=entry.is_waiting if waiting is None else waiting is Waiting.OPEN,
                undo=_undo(
                    entry.undo,
                    is_lost=bool(lost),
                    went_with_the_demo=_went_with_the_demo(entry, lost, gone),
                    has_undo=has_undo,
                ),
            )
        )

    return now


# --- Answered or not ------------------------------------------------------------------------------


def _questions(
    session: Session, registry: UndoRegistry, entries: Sequence[ActivityEntry]
) -> dict[UUID, Waiting]:
    per_action: dict[str, list[ActivityEntry]] = defaultdict(list)
    questions: dict[UUID, Waiting] = {}

    for entry in entries:
        per_action[entry.action].append(entry)

    for action, asked in per_action.items():
        still_waiting = registry.still_waiting_for(action)

        if still_waiting is not None:
            questions |= still_waiting(session, asked)

    return questions


def _result(entry: ActivityEntry, waiting: Waiting | None) -> ActivityResult:
    if waiting is None or entry.result not in _UNDECIDED:
        return entry.result

    return _RESULT_OF[waiting]


# --- Gone or not ----------------------------------------------------------------------------------


def _gone_things(
    session: Session, registry: UndoRegistry, entries: Sequence[ActivityEntry]
) -> _Gone:
    per_kind: dict[str, set[UUID]] = defaultdict(set)
    for_good: set[UUID] = set()
    ids: set[UUID] = set()

    for entry in entries:
        for item in entry.items:
            per_kind[item.kind].add(item.id)

    for kind, wanted in per_kind.items():
        known = registry.items_of(kind)

        if known is None:
            continue

        missing = wanted - known.find(session, wanted).keys()
        ids |= missing

        if not known.can_come_back:
            for_good |= missing

    return _Gone(frozenset(ids), frozenset(for_good), _deleted_by_owner(session, for_good))


def _deleted_by_owner(session: Session, ids: set[UUID]) -> frozenset[UUID]:
    """Deleting something for good is an entry itself; removing the demo data is only one."""
    if not ids:
        return frozenset()

    return frozenset(
        target_id
        for target_id in session.scalars(
            select(ActivityRecord.target_id).where(
                ActivityRecord.target_id.in_(ids),
                ActivityRecord.action == ActivityRecord.target_type + ".deleted",
            )
        )
        if target_id is not None
    )


def _things_lost(entry: ActivityEntry, gone: _Gone) -> list[EntryItem]:
    """What the entry is about, when nothing of that is left. Empty while something is.

    That is its target, or everything that it is linked to when it has none. Something of a kind
    that nobody looks up counts as still there.
    """
    about = [item for item in entry.items if item.id == entry.target_id] or entry.items

    return list(about) if all(item.id in gone.for_good for item in about) else []


def _went_with_the_demo(entry: ActivityEntry, lost: Sequence[EntryItem], gone: _Gone) -> bool:
    """Whether removing the demo data took what the entry is about.

    An entry about a part or a revision links to its model too. When the owner deleted that model,
    he deleted them with it. So nothing that the entry links to may be deleted by him.
    """
    return bool(lost) and not any(item.id in gone.deleted for item in entry.items)


def _without_dead_links(entry: ActivityEntry, gone: _Gone) -> ActivityEntry:
    if not any(item.id in gone.ids for item in entry.items):
        return entry

    return replace(
        entry,
        sentence=_unlinked(entry.sentence, gone),
        detail=_unlinked(entry.detail, gone),
        items=tuple(
            replace(
                item,
                is_gone=item.id in gone.ids,
                sentence=_unlinked(item.sentence, gone),
                detail=_unlinked(item.detail, gone),
            )
            for item in entry.items
        ),
    )


def _unlinked(parts: Sequence[SentencePart], gone: _Gone) -> tuple[SentencePart, ...]:
    """The same words, with plain text for the name of what is gone."""
    return tuple(
        TextPart(part.plain) if isinstance(part, LinkPart) and part.id in gone.ids else part
        for part in parts
    )


# --- Undo -----------------------------------------------------------------------------------------


def _first_actions(session: Session, rows: Sequence[ActivityRecord]) -> list[str]:
    """Per entry the action that its chain of undos started with, which has the handler."""
    actions = {row.id: row.action for row in rows}
    unknown = {root_id_of(row) for row in rows} - actions.keys()

    if unknown:
        found = select(ActivityRecord.id, ActivityRecord.action).where(
            ActivityRecord.id.in_(unknown)
        )
        actions |= {row.id: row.action for row in session.execute(found)}

    return [actions[root_id_of(row)] for row in rows]


def _undo(
    state: UndoState, *, is_lost: bool, went_with_the_demo: bool, has_undo: bool
) -> UndoState:
    """The state of the history, unless what the entry is about is gone or has no undo at all."""
    if state.availability is UndoAvailability.UNDONE:
        return state

    if state.availability is UndoAvailability.IMPOSSIBLE and state.by_event_id is None:
        # Decided when it was recorded, such as "a newer weight counts". A handler can't help. That
        # the demo data was removed comes first (D9, "Other reasons").
        if went_with_the_demo and state.reason != NOT_OFFERED:
            return UndoState(UndoAvailability.IMPOSSIBLE, reason=DEMO_REMOVED)

        return state

    if went_with_the_demo and has_undo:
        return UndoState(UndoAvailability.IMPOSSIBLE, reason=DEMO_REMOVED)

    if is_lost or not has_undo:
        return UndoState(UndoAvailability.IMPOSSIBLE, reason=NOT_OFFERED)

    return state
