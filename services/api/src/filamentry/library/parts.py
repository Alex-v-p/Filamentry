"""Parts of a model: adding, naming, ordering, archiving, merging and splitting."""

from collections.abc import Sequence
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library.contracts import NewPart, PartInfo, PartKind
from filamentry.library.indexing import reindex
from filamentry.library.models import Model, ModelFile, Part, Revision
from filamentry.library.records import (
    active_parts,
    get_model,
    get_part,
    lock_part,
    log,
    owner_name,
)
from filamentry.library.standings import load_standings, revision_ref
from filamentry.library.text import clean_label


def _check_quantity(quantity: int) -> None:
    if quantity < 1:
        raise InvalidInputError("A model needs at least one of each part.")


def _check_name_is_free(session: Session, model_id: UUID, name: str, own_id: UUID | None) -> None:
    names = session.execute(
        select(Part.id, Part.name).where(Part.model_id == model_id, Part.name.is_not(None))
    ).all()

    taken = {other.casefold() for part_id, other in names if other and part_id != own_id}

    if name.casefold() in taken:
        raise ConflictError(f"This model already has a part named “{name}”.", code="name_taken")


def _has_history(session: Session, part_id: UUID) -> bool:
    return (
        session.scalar(select(Revision.id).where(Revision.part_id == part_id).limit(1)) is not None
    )


def suggest_first_part_name(session: Session, model_id: UUID) -> str:
    """The name of the model's first file says most about what its only part is."""
    model = get_model(session, model_id)
    file_name = session.scalar(
        select(ModelFile.display_name)
        .where(ModelFile.model_id == model_id, ModelFile.revision_id.is_not(None))
        .order_by(ModelFile.created_at, ModelFile.id)
        .limit(1)
    )

    return PurePosixPath(file_name).stem if file_name else model.name


def _next_position(session: Session, model_id: UUID) -> int:
    last = session.scalar(select(func.max(Part.position)).where(Part.model_id == model_id))

    return 0 if last is None else last + 1


def _log_added(session: Session, actor: Actor, model: Model, part: Part) -> None:
    log(
        session,
        actor,
        "part.added",
        "part",
        part.id,
        f"Added part “{part.name}” to “{model.name}”",
        label=owner_name(model, part),
    )


def add_part(session: Session, actor: Actor, new: NewPart) -> UUID:
    """Adds a named part.

    The unnamed part of a simple model has to get a name now: ``first_part_name`` names it.
    Without that name, a part that has no revisions yet is only a placeholder and the new part
    takes its place; one with revisions is never taken over.
    """
    model = get_model(session, new.model_id, lock=True)

    if new.name is None:
        raise InvalidInputError("Give the part a name.")

    name = clean_label(new.name, "A part name")
    _check_quantity(new.quantity)
    parts = active_parts(session, model.id)
    unnamed = next((part for part in parts if part.name is None), None)

    is_placeholder = (
        unnamed is not None
        and new.first_part_name is None
        and not _has_history(session, unnamed.id)
    )

    if unnamed is not None and is_placeholder:
        _check_name_is_free(session, model.id, name, unnamed.id)
        unnamed.name = name
        unnamed.quantity = new.quantity
        unnamed.kind = new.kind
        _log_added(session, actor, model, unnamed)
        reindex(session, model.id)

        return unnamed.id

    if unnamed is not None:
        if new.first_part_name is None:
            raise ConflictError(
                "Name the part this model already has before adding a second one.",
                code="name_first_part",
                context={
                    "part_id": str(unnamed.id),
                    "suggested_name": suggest_first_part_name(session, model.id),
                },
            )

        if new.first_part_name.strip().casefold() == name.casefold():
            raise ConflictError("The two parts need different names.", code="name_taken")

        rename_part(session, actor, unnamed.id, new.first_part_name)

    _check_name_is_free(session, model.id, name, None)
    part = Part(
        model_id=model.id,
        name=name,
        quantity=new.quantity,
        kind=new.kind,
        position=_next_position(session, model.id),
    )
    session.add(part)
    session.flush()
    _log_added(session, actor, model, part)
    reindex(session, model.id)

    return part.id


def rename_part(session: Session, actor: Actor, part_id: UUID, name: str) -> None:
    """Gives a part a name, for example the first part once a model gets a second one."""
    update_part(session, actor, part_id, name=name)


def update_part(
    session: Session,
    actor: Actor,
    part_id: UUID,
    *,
    name: str | None = None,
    quantity: int | None = None,
    kind: PartKind | None = None,
    archived: bool | None = None,
    version: int | None = None,
) -> None:
    """Changes what is given; None leaves a value as it is. A repeat changes nothing."""
    model, part = lock_part(session, part_id)

    if version is not None:
        part.check_version(version)

    changes: dict[str, dict[str, object]] = {}

    if name is not None:
        name = clean_label(name, "A part name")
        _check_name_is_free(session, model.id, name, part.id)

        if name != part.name:
            changes["name"] = {"from": part.name, "to": name}
            part.name = name

    if quantity is not None and quantity != part.quantity:
        _check_quantity(quantity)
        changes["quantity"] = {"from": part.quantity, "to": quantity}
        part.quantity = quantity

    if kind is not None and kind != part.kind:
        changes["kind"] = {"from": part.kind, "to": kind}
        part.kind = kind

    if archived is not None and archived != (part.archived_at is not None):
        if part.merged_into_id is not None:
            raise ConflictError("This part was merged into another one.")

        if archived and [other.id for other in active_parts(session, model.id)] == [part.id]:
            raise ConflictError("A model keeps at least one part.", code="last_part")

        changes["archived"] = {"from": not archived, "to": archived}
        part.archived_at = utc_now() if archived else None

    if not changes:
        return

    log(
        session,
        actor,
        "part.updated",
        "part",
        part.id,
        # A simple model never mentions its part.
        f"Changed a part of “{model.name}”" if part.name else f"Changed “{model.name}”",
        label=owner_name(model, part),
        changes=changes,
    )
    reindex(session, model.id)


def reorder_parts(session: Session, actor: Actor, model_id: UUID, part_ids: Sequence[UUID]) -> None:
    model = get_model(session, model_id, lock=True)
    parts = {part.id: part for part in active_parts(session, model.id)}

    if set(part_ids) != set(parts) or len(part_ids) != len(parts):
        raise InvalidInputError("List every part of this model exactly once.")

    if list(part_ids) == list(parts):
        return

    for position, part_id in enumerate(part_ids):
        parts[part_id].position = position

    log(
        session,
        actor,
        "part.reordered",
        "model",
        model.id,
        f"Changed the order of the parts of “{model.name}”",
        label=model.name,
    )


def _move_revisions(
    session: Session, revisions: Sequence[Revision], target: Part, source_name: str | None
) -> dict[str, dict[str, object]]:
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

    changes: dict[str, dict[str, object]] = {}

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
    log(
        session,
        actor,
        "part.merged",
        "part",
        target.id,
        f"Merged part “{source.name}” into “{target.name}” of “{model.name}”",
        label=owner_name(model, target),
        changes={
            "revisions": {"from": str(source.id), "to": str(target.id), "moved": moved},
            **also_changed,
        },
    )
    reindex(session, model.id)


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

        rename_part(session, actor, source.id, first_part_name)

    revisions = session.scalars(
        select(Revision).where(Revision.part_id == source.id, Revision.id.in_(revision_ids))
    ).all()

    if not revisions or len(revisions) != len(set(revision_ids)):
        raise InvalidInputError("Pick revisions of this part to move.")

    _check_name_is_free(session, model.id, name, None)
    part = Part(
        model_id=model.id,
        name=name,
        quantity=source.quantity,
        kind=source.kind,
        position=_next_position(session, model.id),
    )
    session.add(part)
    session.flush()
    moved = [str(revision.id) for revision in revisions]
    also_changed = _move_revisions(session, revisions, part, source.name)
    log(
        session,
        actor,
        "part.split",
        "part",
        part.id,
        f"Split part “{name}” off “{source.name}” in “{model.name}”",
        label=owner_name(model, part),
        changes={
            "revisions": {"from": str(source.id), "to": str(part.id), "moved": moved},
            **also_changed,
        },
    )
    reindex(session, model.id)

    return part.id


def parts_of(session: Session, model_id: UUID) -> list[PartInfo]:
    """The parts in use, in the owner's order, each with its best revision."""
    model = get_model(session, model_id)
    infos = []

    for standing in load_standings(session, [model_id]).get(model_id, []):
        best = standing.best
        infos.append(
            PartInfo(
                part_id=standing.part.id,
                model_id=model_id,
                name=standing.part.name,
                quantity=standing.part.quantity,
                kind=PartKind(standing.part.kind),
                best_revision=revision_ref(model, standing.part, best.revision) if best else None,
            )
        )

    return infos
