"""Telling that the owner changed the parts of a model: their number, purpose, or whether they are
there. Who listens isn't the library's business (``core/listeners.py``)."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.listeners import announce
from filamentry.library.undo_rows import RowChange

_THAT_COUNT = frozenset({"quantity", "kind", "archived_at"})


@dataclass(frozen=True)
class PartsEdited:
    """One edit, or the undo of one."""

    model_id: UUID
    # Those that are there now go first, so that a merge never looks as if a part only went.
    part_ids: tuple[UUID, ...]
    # The entry of this edit in the history, and the one that it undoes.
    edit_id: UUID
    undoes_id: UUID | None = None


def announce_part_edits(
    session: Session,
    edit_id: UUID,
    changes: Sequence[RowChange],
    *,
    undoes_id: UUID | None = None,
) -> None:
    edited = [one for one in changes if one.row.table == "part" and _counts(one)]

    for model_id in sorted({one.model_id for one in edited if one.model_id is not None}):
        of_model = [one for one in edited if one.model_id == model_id]
        part_ids = tuple(UUID(one.row.key[0]) for one in sorted(of_model, key=_is_gone))
        announce(session, PartsEdited(model_id, part_ids, edit_id, undoes_id))


def _counts(change: RowChange) -> bool:
    return change.before is None or change.after is None or bool(_THAT_COUNT & change.after.keys())


def _is_gone(change: RowChange) -> bool:
    return change.after is None or change.after.get("archived_at") is not None
