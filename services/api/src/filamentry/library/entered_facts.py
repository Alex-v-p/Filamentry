"""Filaments and sizes: what a slicer file said, and what the owner says instead."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.library import history_text
from filamentry.library.contracts import Filament, SizeMm
from filamentry.library.filaments import named, needed_filaments, to_json
from filamentry.library.indexing import reindex
from filamentry.library.models import ModelFilament
from filamentry.library.records import (
    get_model,
    lock_part,
    lock_revision,
    log,
    model_item,
    part_item,
    revision_item,
)
from filamentry.library.sizes import entered_size
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import part_value, revision_value


def record_filaments(session: Session, model_id: UUID, filaments: Sequence[Filament]) -> None:
    """What the slicer files of a model say it needs, in slicer order. It replaces what they said.

    For ``imports``, which writes the history of a file itself.
    """
    model = get_model(session, model_id, lock=True)
    wanted = [named(one) for one in filaments]
    session.execute(delete(ModelFilament).where(ModelFilament.model_id == model.id))
    session.add_all(
        ModelFilament(model_id=model.id, position=position, **to_json(one))
        for position, one in enumerate(wanted)
    )
    reindex(session, model.id)


def _in_words(filaments: Sequence[Filament]) -> list[str]:
    return [
        " ".join(filter(None, [one.colour_name, one.material])) or "unknown" for one in filaments
    ]


def set_part_filaments(
    session: Session, actor: Actor, part_id: UUID, filaments: Sequence[Filament] | None
) -> UUID | None:
    """The owner says what a part is printed in. None: what the slicer files say counts again."""
    model, part = lock_part(session, part_id)
    wanted = None if filaments is None else [to_json(named(one)) for one in filaments]

    if wanted == part.filaments:
        return None

    before = rows_of(session, [model.id], tables=("part",))
    old = _in_words(needed_filaments(session, [model.id])[model.id])
    part.filaments = wanted
    session.flush()
    new = _in_words(needed_filaments(session, [model.id])[model.id])
    changes = {"filaments": change(old, new)}
    item = model_item(model)
    words = history_text.model_field_changed(
        item, history_text.field_change("filaments", changes["filaments"])
    )
    event_id = log(
        session,
        actor,
        "part.filaments_set",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        items=[part_item(model, part)],
        changes=changes,
        changed_values=[part_value(part.id, "filaments")],
    )
    reindex(session, model.id)

    return event_id


def set_revision_size(
    session: Session, actor: Actor, revision_id: UUID, size: SizeMm | None
) -> UUID | None:
    """The size that the owner measured, or None to take it back. The size of the file stays."""
    model, part, revision = lock_revision(session, revision_id)
    old = entered_size(revision)

    if size is not None and min(size.x, size.y, size.z) <= 0:
        raise InvalidInputError("Enter sizes above 0 mm.")

    if size == old:
        return None

    before = rows_of(session, [model.id], tables=("revision",))
    revision.entered_size_x = size.x if size else None
    revision.entered_size_y = size.y if size else None
    revision.entered_size_z = size.z if size else None
    changes = {"size": change(_size_in_words(old), _size_in_words(size))}
    item = model_item(model)
    words = history_text.model_field_changed(
        item, history_text.field_change("size", changes["size"])
    )

    return log(
        session,
        actor,
        "revision.measured",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        items=[revision_item(model, part, revision), part_item(model, part)],
        changes=changes,
        changed_values=[revision_value(revision.id, "size")],
    )


def _size_in_words(size: SizeMm | None) -> str | None:
    if size is None:
        return None

    return " × ".join(format_decimal(side) for side in (size.x, size.y, size.z)) + " mm"
