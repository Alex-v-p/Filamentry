"""Parts as they are proposed for the objects of a file, and the revisions those link to."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityFilter, Actor, ActorType
from filamentry.imports.grouping import ObjectGroup
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.values import object_stem
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision, PartInfo, PartKind


def proposal(
    session: Session, model_id: UUID, groups: Sequence[ObjectGroup]
) -> list[dict[str, Any]]:
    """The proposal as it is stored with the question.

    A part the model already has keeps its quantity and kind: a file can hold only a few of them.
    """
    existing = {part.part_id: part for part in library.parts_of(session, model_id) if part.name}
    known = [
        existing.get(group.existing_part_id) if group.existing_part_id else None for group in groups
    ]

    return [
        {
            "name": group.name,
            "quantity": part.quantity if part else group.copies,
            "kind": part.kind if part else PartKind.NEEDED,
            "object_keys": list(group.object_keys),
            "object_names": list(group.object_names),
            "existing_part_id": str(group.existing_part_id) if group.existing_part_id else None,
            "change": group.change,
            "confidence": group.confidence,
            "reasons": [{"code": reason.code, "count": reason.count} for reason in group.reasons],
        }
        for group, part in zip(groups, known, strict=True)
    ]


def add_first_revision(session: Session, actor: Actor, part_id: UUID) -> UUID:
    return library.add_revision(session, actor, NewRevision(part_id=part_id, label="v1"))


def add_next_revision(session: Session, actor: Actor, model_id: UUID, part_id: UUID) -> UUID:
    """A new revision of one part. It comes into use, unless the owner or a fit says otherwise."""
    held = _best_revision_id(session, model_id, part_id)
    is_held_by_app = held is not None and _was_kept_by_app(session, held)
    revision_id = _add_labelled_revision(session, actor, model_id, part_id)

    # It was only kept because of an older file. The owner's own choice stays.
    if held is not None and is_held_by_app:
        library.set_preferred(session, APP, held, False)

    return revision_id


def add_older_revision(session: Session, actor: Actor, model_id: UUID, part_id: UUID) -> UUID:
    """A revision from a file that is older than the project: the one in use stays in use."""
    in_use = _best_revision_id(session, model_id, part_id)
    revision_id = _add_labelled_revision(session, actor, model_id, part_id)

    if in_use is not None and _best_revision_id(session, model_id, part_id) != in_use:
        library.set_preferred(session, APP, in_use, True)

    return revision_id


def _best_revision_id(session: Session, model_id: UUID, part_id: UUID) -> UUID | None:
    return next(
        (
            part.best_revision.revision_id
            for part in library.parts_of(session, model_id)
            if part.part_id == part_id and part.best_revision
        ),
        None,
    )


def _was_kept_by_app(session: Session, revision_id: UUID) -> bool:
    """Whether ``add_older_revision`` chose this revision last, and not the owner."""
    choices, _ = activity.list_events(
        session,
        ActivityFilter(actions=("revision.preferred",), item_ids=(revision_id,)),
        limit=1,
    )

    return bool(choices) and choices[0].actor_type is ActorType.APP


def _add_labelled_revision(session: Session, actor: Actor, model_id: UUID, part_id: UUID) -> UUID:
    """Labelled after the revisions the part has."""
    context = library.model_context(session, model_id)
    labels = {
        revision.ref.revision_label
        for part in context.parts
        if part.part_id == part_id
        for revision in part.revisions
    }
    number = len(labels) + 1

    while f"v{number}" in labels:
        number += 1

    return library.add_revision(session, actor, NewRevision(part_id=part_id, label=f"v{number}"))


def revision_for_part(session: Session, actor: Actor, part: PartInfo) -> UUID:
    """The revision in use, else the part's newest one; a first one only when it has none."""
    if part.best_revision is not None:
        return part.best_revision.revision_id

    # A part whose revisions all failed has no best one, but must not get a second "v1".
    context = library.model_context(session, part.model_id)
    revisions = [
        revision.ref.revision_id
        for entry in context.parts
        if entry.part_id == part.part_id
        for revision in entry.revisions
    ]

    if revisions:
        return max(revisions)

    return add_first_revision(session, actor, part.part_id)


def suggested_first_part_name(session: Session, model_id: UUID, part_id: UUID) -> str:
    """A name for the unnamed first part: its object's, else the model's."""
    rows = linked_objects(session, model_id)
    refs = library.revision_refs(session, [row.revision_id for row in rows if row.revision_id])

    for row in rows:
        ref = refs.get(row.revision_id) if row.revision_id else None

        if ref is not None and ref.part_id == part_id:
            return object_stem(row.name)

    return library.model_context(session, model_id).name


def single_part_revision(session: Session, actor: Actor, model_id: UUID) -> UUID | None:
    """The revision of a model with exactly one part; None when the owner has to say which."""
    parts = library.parts_of(session, model_id)

    if len(parts) != 1:
        return None

    return revision_for_part(session, actor, parts[0])
