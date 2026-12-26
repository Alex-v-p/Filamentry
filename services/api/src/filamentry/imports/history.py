"""Writing one entry of the imports module, and what it links to."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    NO_UNDO,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    LinkedItem,
    UndoRule,
    Wording,
)
from filamentry.core.text import visible_text
from filamentry.imports.models import Estimate, ImportRecord, Plate, Slice
from filamentry.library import service as library

# --- Writing an entry ---------------------------------------------------------------------------

# The moment on the recording's clock while demo data is loaded, else nothing.
_demo_moment: ContextVar[datetime | None] = ContextVar("imports_demo_moment", default=None)

SAMPLE_ENTRY = UndoRule(possible=False, reason="sample_entry")


@contextmanager
def recorded_as_demo(moment: datetime) -> Iterator[None]:
    """Everything this module and the library record in this block came with the demo data."""
    token = _demo_moment.set(moment)

    try:
        with library.recorded_as_demo(moment):
            yield
    finally:
        _demo_moment.reset(token)


def log(
    session: Session,
    actor: Actor,
    action: str,
    sentence: Wording,
    detail: Wording | None,
    *,
    target: LinkedItem | None = None,
    target_type: str = "import",
    items: Sequence[LinkedItem] = (),
    changes: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    changed_values: Sequence[str] = (),
    can_undo: bool = False,
    undo_also_needs: Sequence[str] = (),
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    dedupe_key: str | None = None,
) -> None:
    """Writes one entry, with a text from ``history_text.py``.

    ``target_type`` counts only for what has no target of its own.

    ``changed_values`` are names from ``undo_values.py``: the entry ends the undo of older entries
    about them and, with ``can_undo``, can be undone while they stay as it left them.
    ``undo_also_needs`` are values it did not change itself.
    """
    demo_moment = _demo_moment.get()
    undo = NO_UNDO

    if can_undo and demo_moment is not None:
        undo = SAMPLE_ENTRY
    elif can_undo:
        undo = UndoRule(possible=True, depends_on=(*changed_values, *undo_also_needs))

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=target.kind if target else target_type,
            target_id=target.id if target else None,
            target_label=target.name if target else None,
            sentence=sentence,
            detail=detail,
            items=tuple(items),
            changes=changes or {},
            facts=facts or {},
            undo=undo,
            ends_undo=dict.fromkeys(changed_values, CHANGED_SINCE),
            outcome=outcome,
            dedupe_key=dedupe_key,
            occurred_at=demo_moment,
            sample=demo_moment is not None,
        ),
    )


# --- What an entry links to ---------------------------------------------------------------------


def import_item(record: ImportRecord) -> LinkedItem:
    return LinkedItem("import", record.id, record.file_name)


def model_item(session: Session, model_id: UUID) -> LinkedItem:
    return LinkedItem("model", model_id, library.model_context(session, model_id).name)


def plate_item(plate: Plate) -> LinkedItem:
    return LinkedItem(
        "plate", plate.id, visible_text(plate.name) or f"Plate {plate.slicer_plate_id}"
    )


def file_items(record: ImportRecord) -> list[LinkedItem]:
    """The file in the library, once it has a place there."""
    if record.model_file_id is None:
        return []

    return [LinkedItem("file", record.model_file_id, record.file_name)]


def estimate_files(session: Session, estimates: Sequence[Estimate | None]) -> list[LinkedItem]:
    """The files that these figures came from."""
    slice_ids = [estimate.slice_id for estimate in estimates if estimate and estimate.slice_id]
    statement = (
        select(ImportRecord)
        .join(Slice, Slice.model_file_id == ImportRecord.model_file_id)
        .where(Slice.id.in_(slice_ids))
        .order_by(ImportRecord.id)
    )

    return [item for record in session.scalars(statement) for item in file_items(record)]
