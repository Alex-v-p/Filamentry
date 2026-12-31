""" "Edit parts": names, numbers, purposes, merged, added and removed parts in one save (D10).

Everything is saved or nothing is, with one entry in the history and one undo.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from string.templatelib import Template
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ChangedElsewhereError, ConflictError, InvalidInputError
from filamentry.library import history_parts_text, history_text, in_use
from filamentry.library.contracts import PartKind
from filamentry.library.history_text import FieldChange
from filamentry.library.indexing import reindex
from filamentry.library.models import Model, Part
from filamentry.library.part_moves import Shapes, merge_into
from filamentry.library.parts import check_name_is_free, next_position
from filamentry.library.records import active_parts, get_model, log, model_item, part_item
from filamentry.library.text import clean_label
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import part_revisions, part_value, parts_joined

MAX_NEEDED = 999


@dataclass(frozen=True)
class PartEdit:
    """One part of the form as it is to be. ``part_id`` None: a new one, without a file yet."""

    part_id: UUID | None
    version: int | None
    name: str | None
    quantity: int
    kind: PartKind
    is_removed: bool = False
    # Merged into this part of the same form, which gets the number the form says.
    merge_into_id: UUID | None = None


@dataclass(frozen=True)
class PartsSaved:
    # None: nothing was changed.
    event_id: UUID | None
    # Every part whose number, purpose or presence changed.
    changed_part_ids: tuple[UUID, ...] = ()


class _Notes:
    """What is written into the history about it, gathered on the way."""

    def __init__(self) -> None:
        self.lines: list[Template] = []
        self.changes: dict[str, Any] = {}
        self.values: list[str] = []
        self.also_needs: list[str] = []
        self.items: dict[UUID, LinkedItem] = {}
        self.part_ids: list[UUID] = []

    def note(self, item: LinkedItem, line: Template, *values: str) -> None:
        self.lines.append(line)
        self.values += values
        self.items[item.id] = item
        self.part_ids.append(item.id)


def _of_model(_: Session, __: Any, model_id: UUID, *___: Any, **____: Any) -> Iterable[UUID]:
    return [model_id]


@in_use.announced(_of_model)
def save_parts(
    session: Session,
    actor: Actor,
    model_id: UUID,
    edits: Sequence[PartEdit],
    *,
    shapes: Shapes,
) -> PartsSaved:
    """``edits`` names every part that the form showed, with the version it was read with."""
    model = get_model(session, model_id, lock=True)
    parts = {part.id: part for part in active_parts(session, model.id)}
    known = {edit.part_id: edit for edit in edits if edit.part_id is not None}
    _check(parts, edits, known)

    before = rows_of(session, [model.id])
    notes = _Notes()

    for part_id, edit in known.items():
        if edit.merge_into_id is not None:
            _merge(session, model, parts[part_id], parts[edit.merge_into_id], shapes, notes)
        elif edit.is_removed:
            _remove(model, parts[part_id], notes)

    session.flush()
    staying = [
        (parts[part_id], edit)
        for part_id, edit in known.items()
        if edit.merge_into_id is None and not edit.is_removed
    ]
    _rename(session, model, staying, notes)

    for part, edit in staying:
        _change(model, part, edit, notes)

    for edit in edits:
        if edit.part_id is None and not edit.is_removed:
            _add(session, model, edit, notes)

    session.flush()

    if not notes.lines:
        return PartsSaved(None)

    _check_what_is_left(session, model)
    words = history_parts_text.parts_edited(model_item(model), notes.lines)
    has_joined = any(edit.part_id is None for edit in edits)
    event_id = log(
        session,
        actor,
        "parts.edited",
        model_item(model),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=list(notes.items.values()),
        changes=notes.changes,
        changed_values=list(dict.fromkeys(notes.values)),
        undo_also_needs=notes.also_needs,
        ends_undo={parts_joined(model.id): CHANGED_SINCE} if has_joined else {},
    )
    reindex(session, model.id)

    return PartsSaved(event_id, tuple(dict.fromkeys(notes.part_ids)))


def _check(parts: dict[UUID, Part], edits: Sequence[PartEdit], known: dict[UUID, PartEdit]) -> None:
    if len(known) != len([edit for edit in edits if edit.part_id is not None]):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    # A part that another device added or removed meanwhile.
    if known.keys() != parts.keys():
        raise ChangedElsewhereError()

    for part_id, edit in known.items():
        if edit.version is not None:
            parts[part_id].check_version(edit.version)

        into = known.get(edit.merge_into_id) if edit.merge_into_id else None

        if edit.merge_into_id is not None and (
            into is None or into.is_removed or into.merge_into_id is not None
        ):
            raise InvalidInputError("Merge into a part that stays.")

    if any(not 1 <= edit.quantity <= MAX_NEEDED for edit in edits if not edit.is_removed):
        raise InvalidInputError("You can need 1 to 999 of a part.")


def _merge(
    session: Session, model: Model, source: Part, target: Part, shapes: Shapes, notes: _Notes
) -> None:
    old_needed = target.quantity
    merged = merge_into(session, model, source, target, shapes)
    # The form already says how many are needed of the merged part.
    target.quantity = old_needed
    item = part_item(model, source)
    words = history_text.parts_merged(item, part_item(model, target), merged.effects)
    notes.note(item, t"{words.sentence}.", *merged.changed_values)
    notes.part_ids.append(target.id)
    notes.changes[f"merged:{source.id}"] = change(None, str(target.id))


def _remove(model: Model, part: Part, notes: _Notes) -> None:
    part.archived_at = utc_now()
    item = part_item(model, part)
    notes.note(item, t"Removed {item}.", part_value(part.id, "archived"))
    notes.changes[f"archived:{part.id}"] = change(False, True)


def _rename(
    session: Session, model: Model, staying: Sequence[tuple[Part, PartEdit]], notes: _Notes
) -> None:
    renamed = []

    for part, edit in staying:
        name = None if edit.name is None else clean_label(edit.name, "A part name")

        if name != part.name:
            renamed.append((part, part.name, name))
            # Two parts can swap their names, and a name belongs to one part at every moment.
            part.name = f"renamed {part.id}"

    session.flush()

    for part, old, new in renamed:
        if new is not None:
            check_name_is_free(session, model.id, new, part.id)

        part.name = new
        session.flush()
        item = part_item(model, part)
        notes.note(
            item,
            history_parts_text.field_line(item, FieldChange("name", old, new)),
            part_value(part.id, "name"),
        )
        notes.changes[f"name:{part.id}"] = change(old, new)


def _change(model: Model, part: Part, edit: PartEdit, notes: _Notes) -> None:
    item = part_item(model, part)

    if edit.quantity != part.quantity:
        words = FieldChange("number needed", str(part.quantity), str(edit.quantity))
        notes.note(
            item, history_parts_text.field_line(item, words), part_value(part.id, "quantity")
        )
        notes.changes[f"quantity:{part.id}"] = change(part.quantity, edit.quantity)
        part.quantity = edit.quantity

    if edit.kind != part.kind:
        kinds = history_text.KIND_WORDS
        words = FieldChange("purpose", kinds[PartKind(part.kind)], kinds[edit.kind])
        notes.note(item, history_parts_text.field_line(item, words), part_value(part.id, "kind"))
        notes.changes[f"kind:{part.id}"] = change(str(part.kind), str(edit.kind))
        part.kind = edit.kind


def _add(session: Session, model: Model, edit: PartEdit, notes: _Notes) -> None:
    if edit.name is None:
        raise InvalidInputError("Give the part a name.")

    name = clean_label(edit.name, "A part name")
    check_name_is_free(session, model.id, name, None)
    part = Part(
        model_id=model.id,
        name=name,
        quantity=edit.quantity,
        kind=edit.kind,
        position=next_position(session, model.id),
    )
    session.add(part)
    session.flush()
    item = part_item(model, part)
    notes.note(item, t"Added {item}.", part_value(part.id, "archived"))
    notes.also_needs.append(part_revisions(part.id))
    notes.changes[f"added:{part.id}"] = change(None, part.name)


def _check_what_is_left(session: Session, model: Model) -> None:
    left = active_parts(session, model.id)

    if not left:
        raise ConflictError("A model keeps at least one part.", code="last_part")

    if len(left) > 1 and any(part.name is None for part in left):
        raise InvalidInputError("Give every part a name.")
