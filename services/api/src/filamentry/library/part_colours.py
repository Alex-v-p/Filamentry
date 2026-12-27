"""The colours that a part may have, and the parts of a model that must look the same (D10).

Both are defaults: a build copies them and decides from then on. Saving them stores no OK for a
colour that a plate wasn't sliced in.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.library import history_parts_text
from filamentry.library.contracts import Filament, PartKind
from filamentry.library.entered_facts import set_part_filaments
from filamentry.library.filaments import named, to_json
from filamentry.library.indexing import reindex
from filamentry.library.models import ModelFile, Part
from filamentry.library.records import (
    active_parts,
    file_item,
    get_model,
    lock_part,
    log,
    model_item,
    part_item,
)
from filamentry.library.undo_rows import FILE_ROWS, rows_of
from filamentry.library.undo_values import model_value, part_value

type Colours = Sequence[Filament] | None


def set_colours(
    session: Session, actor: Actor, part_id: UUID, colours: Colours, version: int
) -> UUID | None:
    """None: not set, so what the slicer files say counts. A colour without a name is any colour of
    its material. In a group that must look the same, all parts get them.

    Returns the entry, None when nothing had to change.
    """
    model, part = lock_part(session, part_id)
    part.check_version(version)
    wanted = _stored(colours)

    if not part.shares_colour:
        return set_part_filaments(session, actor, part_id, colours)

    group = [one for one in active_parts(session, model.id) if one.shares_colour]

    return _save_group(session, actor, model.id, group, wanted, changes_colours=True)


def set_matching_group(
    session: Session,
    actor: Actor,
    model_id: UUID,
    part_ids: Sequence[UUID],
    colours: Colours,
    *,
    changes_colours: bool,
) -> UUID | None:
    """One group per model. No parts: nothing has to look the same any more.

    ``changes_colours`` False leaves the colours of the parts as they are, also when they differ.
    """
    model = get_model(session, model_id, lock=True)
    parts = {part.id: part for part in active_parts(session, model.id)}

    if not set(part_ids) <= parts.keys():
        raise NotFoundError("One of these parts is not a part of this model.")

    group = [part for part_id, part in parts.items() if part_id in set(part_ids)]

    if len(group) == 1:
        raise InvalidInputError("Choose at least two parts.", code="one_part")

    if any(part.kind == PartKind.TEST for part in group):
        raise InvalidInputError("A test print can't be in this group.", code="test_print")

    return _save_group(
        session, actor, model.id, group, _stored(colours), changes_colours=changes_colours
    )


def _save_group(
    session: Session,
    actor: Actor,
    model_id: UUID,
    group: Sequence[Part],
    colours: list[dict[str, Any]] | None,
    *,
    changes_colours: bool,
) -> UUID | None:
    model = get_model(session, model_id)
    before = rows_of(session, [model.id], tables=("part",))
    group_ids = {part.id for part in group}
    parts = active_parts(session, model.id)
    old_ids = [str(part.id) for part in parts if part.shares_colour]
    changed_values = []

    for part in parts:
        if part.shares_colour != (part.id in group_ids):
            part.shares_colour = part.id in group_ids
            changed_values.append(part_value(part.id, "shares_colour"))

        if changes_colours and part.id in group_ids and part.filaments != colours:
            part.filaments = colours
            changed_values.append(part_value(part.id, "filaments"))

    if not changed_values:
        return None

    items = [part_item(model, part) for part in group]
    words = history_parts_text.colours_matched(model_item(model), items)
    event_id = log(
        session,
        actor,
        "parts.colours_matched",
        model_item(model),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=items,
        changes={"group": change(old_ids, [str(part.id) for part in group])},
        changed_values=changed_values,
    )
    reindex(session, model.id)

    return event_id


def _stored(colours: Colours) -> list[dict[str, Any]] | None:
    """In the shape of ``Part.filaments``, each one once."""
    if colours is None:
        return None

    return [to_json(named(one)) for one in dict.fromkeys(colours)]


# --- The picture of a model -----------------------------------------------------------------------

PICTURES = (".jpg", ".jpeg", ".png", ".webp")


def set_cover(
    session: Session, actor: Actor, model_id: UUID, model_file_id: UUID | None
) -> UUID | None:
    """The picture that stands for the model. None: the one that the app makes."""
    model = get_model(session, model_id, lock=True)
    before = rows_of(session, [model.id], tables=FILE_ROWS)
    old = session.scalar(
        select(ModelFile).where(ModelFile.model_id == model.id, ModelFile.is_cover)
    )
    new = None if model_file_id is None else session.get(ModelFile, model_file_id)

    if model_file_id is not None and (new is None or new.model_id != model.id):
        raise NotFoundError("This file is not a file of this model.")

    if new is not None and not new.display_name.lower().endswith(PICTURES):
        raise ConflictError("Choose a JPG, PNG or WebP picture.", code="not_a_picture")

    if new is old:
        return None

    # One picture per model at every moment.
    if old is not None:
        old.is_cover = False
        session.flush()

    if new is not None:
        new.is_cover = True

    words = history_parts_text.cover_chosen(model_item(model), file_item(new) if new else None)

    return log(
        session,
        actor,
        "model.cover_chosen",
        model_item(model),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[file_item(one) for one in (new, old) if one is not None],
        changes={"cover": change(old and str(old.id), new and str(new.id))},
        changed_values=[model_value(model.id, "cover")],
    )
