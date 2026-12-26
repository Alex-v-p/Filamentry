"""From stored rows to entries, with what newer entries say about them."""

from collections import defaultdict
from collections.abc import Sequence
from itertools import batched
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import undo
from filamentry.activity.contracts import (
    ActivityEntry,
    ActivityFilter,
    ActivityOutcome,
    ActivityResult,
    ActorType,
    UndoAvailability,
)
from filamentry.activity.corrections import (
    Corrections,
    corrected_items,
    corrections_of,
    with_corrected_marks,
)
from filamentry.activity.filtering import KnownResults, rows_that_may_read_differently
from filamentry.activity.models import ActivityRecord
from filamentry.activity.present import as_things_are_now
from filamentry.activity.stored import read_items, read_parts
from filamentry.activity.topics import topic_of
from filamentry.core.undo import UndoRegistry

# The answers of other modules are asked for this many entries at a time.
_BATCH = 1000


def entries_of(
    session: Session, rows: Sequence[ActivityRecord], registry: UndoRegistry | None = None
) -> list[ActivityEntry]:
    """With the ``registry`` as the owner sees them: also what other modules know by now.

    Without it only the history itself counts, which is what those modules ask for.
    """
    if not rows:
        return []

    states = undo.undo_states(session, rows)
    corrections = corrections_of(session, rows)
    entries = []

    for row in rows:
        of_row = corrections.get(row.id, Corrections())
        items, detail = read_items(row.items), read_parts(row.detail)
        corrected_count = None
        result = ActivityResult(row.outcome)

        if row.target_id is None and of_row.newest_id is not None:
            items, corrected_count = corrected_items(items, of_row)
            detail = with_corrected_marks(detail, items)

        if states[row.id].availability is UndoAvailability.UNDONE:
            result = ActivityResult.UNDONE
        elif of_row.newest_id is not None:
            result = ActivityResult.CORRECTED

        entries.append(
            ActivityEntry(
                id=row.id,
                occurred_at=row.occurred_at,
                recorded_at=row.recorded_at,
                actor_type=ActorType(row.actor_type),
                actor_name=row.actor_name,
                action=row.action,
                topic=topic_of(row.action, row.target_type),
                target_type=row.target_type,
                target_id=row.target_id,
                target_label=row.target_label,
                items=items,
                outcome=ActivityOutcome(row.outcome),
                result=result,
                sentence=read_parts(row.sentence),
                detail=detail,
                summary=row.summary,
                facts=row.facts,
                changes=row.changes,
                source=row.source,
                sample=row.sample,
                ai=row.ai,
                correlation_id=row.correlation_id,
                corrects_event_id=row.corrects_event_id,
                corrected_by_event_id=of_row.newest_id,
                undoes_event_id=row.undoes_event_id,
                undo=states[row.id],
                corrected_count=corrected_count,
                # Until a module says more about it.
                is_waiting=result is ActivityResult.PROPOSED,
            )
        )

    if registry is None:
        return entries

    return as_things_are_now(session, registry, rows, entries)


def known_results(
    session: Session, wanted: ActivityFilter, registry: UndoRegistry | None
) -> KnownResults:
    """For a filter on results: how entries read now, where that isn't their stored outcome."""
    if registry is None or not wanted.results:
        return {}

    rows = rows_that_may_read_differently(session, wanted, registry.actions_that_wait)
    known: dict[ActivityResult, list[UUID]] = defaultdict(list)

    for some in batched(rows, _BATCH, strict=False):
        for entry in entries_of(session, some, registry):
            # The query sees by itself what was undone or corrected.
            if entry.result is not ActivityResult(entry.outcome):
                known[entry.result].append(entry.id)

    known.pop(ActivityResult.UNDONE, None)
    known.pop(ActivityResult.CORRECTED, None)

    return known
