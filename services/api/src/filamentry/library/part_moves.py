"""Merging two parts of a model and splitting one: revisions move with all that hangs on them."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import history_text
from filamentry.library.indexing import reindex
from filamentry.library.models import Part, Revision
from filamentry.library.parts import (
    check_name_is_free,
    name_first_part,
    next_position,
    suggest_first_part_name,
)
from filamentry.library.records import (
    get_part,
    lock_part,
    log,
    model_item,
    part_item,
    revision_item,
)
from filamentry.library.text import clean_label
from filamentry.library.undo_values import part_value, revision_value


def _move_revisions(
    session: Session, revisions: Sequence[Revision], target: Part, source_name: str | None
) -> dict[str, dict[str, Any]]:
    """Moves revisions with their files, verdicts and prints, which all hang on the revision.

    Returns the history of what else changed on the way: new labels and lost preferences.
    """
    in_target = session.scalars(select(Revision).where(Revision.part_id == target.id)).all()
    labels = {revision.label for revision in in_target}
    has_preferred = any(revision.preferred_at for revision in in_target)
    old_labels: dict[str, str] = {}
    new_labels: dict[str, str] = {}
    unpreferred: list[str] = []

    for revision in revisions:
        if revision.label in labels:
            old_labels[str(revision.id)] = revision.label
            suffix = f" ({source_name or 'merged'})"

            while revision.label in labels:
                revision.label += suffix

            new_labels[str(revision.id)] = revision.label

        if has_preferred and revision.preferred_at is not None:
            unpreferred.append(str(revision.id))
            revision.preferred_at = None

        labels.add(revision.label)
        revision.part_id = target.id
        session.flush()

    changes: dict[str, dict[str, Any]] = {}

    if new_labels:
        changes["labels"] = {"from": old_labels, "to": new_labels}

    if unpreferred:
        changes["preferred"] = {"from": unpreferred, "to": []}

    return changes


def merge_parts(session: Session, actor: Actor, part_id: UUID, into_part_id: UUID) -> None:
    """Moves every revision of one part to another and archives the emptied part."""
    model, source = lock_part(session, part_id)
    target = get_part(session, into_part_id)
    session.refresh(target)

    if source.merged_into_id == target.id:
        return

    if source.id == target.id or target.model_id != model.id:
        raise InvalidInputError("Pick another part of the same model.")

    if source.archived_at is not None or target.archived_at is not None:
        raise ConflictError("Only parts in use can be merged.")

    revisions = session.scalars(
        select(Revision).where(Revision.part_id == source.id).order_by(Revision.created_at)
    ).all()
    moved = [str(revision.id) for revision in revisions]
    also_changed = _move_revisions(session, revisions, target, source.name)
    source.archived_at = utc_now()
    source.merged_into_id = target.id
    words = history_text.parts_merged(part_item(model, source), part_item(model, target))
    log(
        session,
        actor,
        "part.merged",
        part_item(model, target),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        items=[
            part_item(model, source),
            *[revision_item(model, target, revision) for revision in revisions],
        ],
        changes={
            "revisions": {**change(str(source.id), str(target.id)), "moved": moved},
            **also_changed,
        },
        changed_values=[
            part_value(source.id, "archived"),
            *_moved_values(source, target, also_changed),
        ],
    )
    reindex(session, model.id)


def _moved_values(source: Part, target: Part, also_changed: Mapping[str, Any]) -> list[str]:
    """What changes when revisions go from one part to another."""
    relabelled = also_changed.get("labels", {}).get("to", {})
    values = [
        part_value(source.id, "revisions"),
        part_value(target.id, "revisions"),
        *[revision_value(UUID(revision_id), "label") for revision_id in relabelled],
    ]

    if "preferred" in also_changed:
        values.append(part_value(source.id, "preferred"))

    return values


def split_part(
    session: Session,
    actor: Actor,
    part_id: UUID,
    revision_ids: Sequence[UUID],
    name: str,
    first_part_name: str | None = None,
) -> UUID:
    """Makes a new part out of some revisions of a part."""
    model, source = lock_part(session, part_id)
    name = clean_label(name, "A part name")
    first_name_change: dict[str, Any] = {}

    if source.name is None:
        if first_part_name is None:
            raise ConflictError(
                "Name the part this model already has before splitting it.",
                code="name_first_part",
                context={
                    "part_id": str(source.id),
                    "suggested_name": suggest_first_part_name(session, model.id),
                },
            )

        name_first_part(session, source, first_part_name)
        first_name_change = {"first_part_name": change(None, source.name)}

    revisions = session.scalars(
        select(Revision).where(Revision.part_id == source.id, Revision.id.in_(revision_ids))
    ).all()

    if not revisions or len(revisions) != len(set(revision_ids)):
        raise InvalidInputError("Pick revisions of this part to move.")

    check_name_is_free(session, model.id, name, None)
    part = Part(
        model_id=model.id,
        name=name,
        quantity=source.quantity,
        kind=source.kind,
        position=next_position(session, model.id),
    )
    session.add(part)
    session.flush()
    moved = [str(revision.id) for revision in revisions]
    also_changed = _move_revisions(session, revisions, part, source.name)
    changed_values = [
        part_value(part.id, "archived"),
        *_moved_values(source, part, also_changed),
    ]

    if first_name_change:
        changed_values.append(part_value(source.id, "name"))

    words = history_text.part_split(part_item(model, source), part_item(model, part), len(moved))
    log(
        session,
        actor,
        "part.split",
        part_item(model, part),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        items=[
            part_item(model, source),
            *[revision_item(model, part, revision) for revision in revisions],
        ],
        changes={
            "revisions": {**change(str(source.id), str(part.id)), "moved": moved},
            **first_name_change,
            **also_changed,
        },
        changed_values=changed_values,
    )
    reindex(session, model.id)

    return part.id
