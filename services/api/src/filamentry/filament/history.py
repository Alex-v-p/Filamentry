"""What went on and off one spool, each line with what Undo would take back."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, UndoAvailability
from filamentry.core.pagination import Page
from filamentry.filament.reading import spool_refs
from filamentry.filament.schemas_spool import HistoryLineOut
from filamentry.spools import service as spools

# The entries that wrote a line of the history, and the fact that names that line.
_ENTRIES_OF_LINES = (
    "spool.weighed",
    "spool.amount_estimated",
    "spool.tare_corrected",
    "ledger.adjusted",
)
_LINE_FACTS = ("weigh_in_id", "ledger_entry_id", "tare_id")
# Far more than one spool gets by hand.
_ENTRIES_LOOKED_AT = 500


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> Page[HistoryLineOut]:
    lines, total = spools.spool_history(session, spool_id, limit=limit, offset=offset)
    refs = spool_refs(session, {line.other_spool_id for line in lines if line.other_spool_id})
    undoable = _undoable_entries(session, spool_id)

    return Page(
        items=[
            HistoryLineOut.model_validate(line).model_copy(
                update={
                    "other_spool": None
                    if line.other_spool_id is None
                    else refs.get(line.other_spool_id),
                    "undo_event_id": undoable.get(str(line.id)),
                }
            )
            for line in lines
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


def _undoable_entries(session: Session, spool_id: UUID) -> dict[str, UUID]:
    """By the ID of the line. An entry that was undone, or can't be any more, is left out."""
    entries, _ = activity.list_events(
        session,
        ActivityFilter(item_ids=(spool_id,), actions=_ENTRIES_OF_LINES),
        limit=_ENTRIES_LOOKED_AT,
    )

    return {
        entry.facts[fact]: entry.id
        for entry in entries
        if entry.undo.availability is UndoAvailability.POSSIBLE
        for fact in _LINE_FACTS
        if fact in entry.facts
    }
