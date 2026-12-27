"""Parts as they are proposed for the objects of a file, and the revisions those link to."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.grouping import ObjectGroup
from filamentry.imports.known_parts import linked_objects
from filamentry.imports.parsing.types import ParsedPlate
from filamentry.imports.part_purpose import NEEDED, NewPart, suggest_purposes
from filamentry.imports.values import object_stem
from filamentry.library import service as library
from filamentry.library.contracts import NewRevision, PartInfo, PartKind


def proposal(
    session: Session,
    model_id: UUID,
    groups: Sequence[ObjectGroup],
    plates: Sequence[ParsedPlate] = (),
) -> list[dict[str, Any]]:
    """The proposal as it is stored with the question.

    A part the model already has keeps its quantity and kind: a file can hold only a few of them.
    A new one gets a purpose suggested from its name, or from that of its plate in ``plates``.
    """
    existing = {part.part_id: part for part in library.parts_of(session, model_id) if part.name}
    known = [
        existing.get(group.existing_part_id) if group.existing_part_id else None for group in groups
    ]
    new = [group for group, part in zip(groups, known, strict=True) if part is None]
    suggested = suggest_purposes(
        [NewPart(group.name, group.object_keys) for group in new],
        plates,
        has_needed_part=any(part.kind is PartKind.NEEDED for part in existing.values()),
    )
    purpose_of = {group.object_keys: purpose for group, purpose in zip(new, suggested, strict=True)}

    return [
        {
            "name": group.name,
            "quantity": part.quantity if part else group.copies,
            "kind": part.kind if part else purpose_of[group.object_keys].kind,
            # Where a suggested purpose came from. None: nothing was suggested.
            "kind_from": purpose_of.get(group.object_keys, NEEDED).source,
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


def add_next_revision(
    session: Session, actor: Actor, model_id: UUID, part_id: UUID, *, is_older_file: bool = False
) -> UUID:
    """A new revision of one part, labelled after the ones it has.

    The revision of a file that is older than the project does not come into use by itself.
    """
    context = library.model_context(session, model_id)
    labels = {
        ref.revision_label.lower()
        for part in context.parts
        if part.part_id == part_id
        for revision in part.revisions
        for ref in revision.refs
    }
    number = len(labels) + 1

    while f"v{number}" in labels:
        number += 1

    add_revision = library.add_older_revision if is_older_file else library.add_revision

    return add_revision(session, actor, NewRevision(part_id=part_id, label=f"v{number}"))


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
