"""Parts of a model as a project's objects suggest them. The owner confirms before anything.

ASSUMPTION(object-instances): ``ParsedPlate.object_names`` has one name per placed object, so
counting names counts copies. The reader gives no fingerprint per object, so objects are grouped
by name alone and a changed shape cannot be traced to one of them.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import InvalidInputError
from filamentry.imports import plates
from filamentry.imports.contracts import PlateContent
from filamentry.imports.models import SlicerProject
from filamentry.imports.parsing.types import ParsedFile
from filamentry.imports.values import normalised_name, object_stem
from filamentry.library import service as library
from filamentry.library.contracts import NewPart, NewRevision, PartInfo


@dataclass(frozen=True)
class ObjectGroup:
    """Objects that look like copies of one part."""

    name: str
    quantity: int
    object_names: tuple[str, ...]


@dataclass(frozen=True)
class PartChoice:
    """One part as the owner confirmed it."""

    name: str
    quantity: int
    optional: bool
    object_names: tuple[str, ...]
    existing_part_id: UUID | None = None


def group_objects(parsed: ParsedFile) -> list[ObjectGroup]:
    names: dict[str, str] = {}
    members: dict[str, list[str]] = {}

    for plate in parsed.plates:
        for object_name in plate.object_names:
            stem = object_stem(object_name)
            key = normalised_name(stem) or stem.casefold()
            names.setdefault(key, stem)
            members.setdefault(key, []).append(object_name)

    return [
        ObjectGroup(names[key], len(objects), tuple(sorted(set(objects))))
        for key, objects in members.items()
    ]


def add_first_revision(session: Session, actor: Actor, part_id: UUID) -> UUID:
    return library.add_revision(session, actor, NewRevision(part_id=part_id, label="v1"))


def add_next_revision(session: Session, actor: Actor, model_id: UUID, part_id: UUID) -> UUID:
    """A new revision of one part, labelled after the ones it has."""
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
    """The part's best revision, or its first one."""
    if part.best_revision is not None:
        return part.best_revision.revision_id

    return add_first_revision(session, actor, part.part_id)


def single_part_revision(session: Session, actor: Actor, model_id: UUID) -> UUID | None:
    """The revision of a model with exactly one part; None when the owner has to say which."""
    parts = library.parts_of(session, model_id)

    if len(parts) != 1:
        return None

    return revision_for_part(session, actor, parts[0])


def propose_parts(
    session: Session, model_id: UUID, groups: Sequence[ObjectGroup]
) -> list[dict[str, Any]]:
    """The proposal stored with the question, reusing parts the model already has by name."""
    existing = {
        normalised_name(part.name): part.part_id
        for part in library.parts_of(session, model_id)
        if part.name
    }

    return [
        {
            "name": group.name,
            "quantity": group.quantity,
            "optional": False,
            "object_names": list(group.object_names),
            "existing_part_id": str(part_id)
            if (part_id := existing.get(normalised_name(group.name)))
            else None,
        }
        for group in groups
    ]


def apply_parts(
    session: Session, actor: Actor, project: SlicerProject, choices: Sequence[PartChoice]
) -> list[str]:
    """Creates or reuses the confirmed parts and links the project's objects to them.

    Returns notes about anything that could not be stored.
    """
    existing = library.parts_of(session, project.model_id)
    by_id = {part.part_id: part for part in existing}
    by_name = {normalised_name(part.name): part for part in existing if part.name}
    unnamed = existing[0] if len(existing) == 1 and existing[0].name is None else None
    revision_of_object: dict[str, UUID] = {}
    notes: list[str] = []

    # The model's unnamed first part can only hold one required copy, so such a part goes first.
    ordered = sorted(choices, key=lambda choice: choice.quantity != 1 or choice.optional)

    for choice in ordered:
        if choice.existing_part_id is not None:
            if choice.existing_part_id not in by_id:
                raise InvalidInputError("One of the chosen parts is not a part of this model.")

            revision_id = revision_for_part(session, actor, by_id[choice.existing_part_id])
        elif part := by_name.get(normalised_name(choice.name)):
            revision_id = revision_for_part(session, actor, part)
        elif unnamed is not None:
            library.rename_part(session, actor, unnamed.part_id, choice.name)
            revision_id = revision_for_part(session, actor, unnamed)

            if choice.quantity != 1 or choice.optional:
                notes.append(
                    f"Set how many “{choice.name}” a model needs on the model's page; "
                    "it could not be stored here."
                )

            unnamed = None
        else:
            part_id = library.add_part(
                session,
                actor,
                NewPart(project.model_id, choice.name, choice.quantity, choice.optional),
            )
            revision_id = add_first_revision(session, actor, part_id)

        for object_name in choice.object_names:
            revision_of_object[object_name] = revision_id

    link_objects(session, project.id, revision_of_object)

    return notes


def link_objects(session: Session, project_id: UUID, revision_of_object: dict[str, UUID]) -> None:
    """Sets every plate's contents from its object names. What has no part stays unassigned."""
    for plate in plates.project_plates(session, project_id):
        copies = Counter(
            revision_of_object[name] for name in plate.object_names if name in revision_of_object
        )

        plates.set_contents(
            session,
            plate.id,
            [PlateContent(revision_id, count) for revision_id, count in copies.items()],
        )
        plate.unassigned_objects = [
            name for name in plate.object_names if name not in revision_of_object
        ]
