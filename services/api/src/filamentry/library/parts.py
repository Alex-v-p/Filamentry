"""Parts of a model: adding, naming, ordering and archiving."""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import history_text
from filamentry.library.contracts import NewPart, PartInfo, PartKind
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.indexing import reindex
from filamentry.library.models import Model, ModelFile, Part, Revision
from filamentry.library.records import (
    active_parts,
    get_model,
    get_part,
    lock_part,
    log,
    model_item,
    part_item,
)
from filamentry.library.standings import PartStanding, load_standings, revision_ref
from filamentry.library.text import clean_label
from filamentry.library.undo_rows import Rows, rows_of
from filamentry.library.undo_values import model_value, part_revisions, part_value, parts_joined


def _check_quantity(quantity: int) -> None:
    if quantity < 1:
        raise InvalidInputError("A model needs at least one of each part.")


def check_name_is_free(session: Session, model_id: UUID, name: str, own_id: UUID | None) -> None:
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


def next_position(session: Session, model_id: UUID) -> int:
    last = session.scalar(select(func.max(Part.position)).where(Part.model_id == model_id))

    return 0 if last is None else last + 1


def _log_added(
    session: Session,
    actor: Actor,
    model: Model,
    part: Part,
    *,
    first_part: Part | None,
    before: Rows,
) -> None:
    """``first_part`` got its name in the same save, so that belongs to this entry."""
    item = part_item(model, part)
    first_item = part_item(model, first_part) if first_part else None
    changes = {"name": change(None, part.name), "quantity": change(None, part.quantity)}
    changed_values = [part_value(part.id, "archived")]
    undo_also_needs = [part_revisions(part.id)]

    if first_part is not None:
        changes["first_part_name"] = change(None, first_part.name)
        changed_values.append(part_value(first_part.id, "name"))
        undo_also_needs.append(parts_joined(model.id))

    words = history_text.part_added(model_item(model), item, first_item)
    log(
        session,
        actor,
        "part.added",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[item, *([first_item] if first_item else [])],
        changes=changes,
        changed_values=changed_values,
        undo_also_needs=undo_also_needs,
        ends_undo={parts_joined(model.id): CHANGED_SINCE},
    )


def _take_over_placeholder(
    session: Session, actor: Actor, model: Model, part: Part, name: str, new: NewPart
) -> None:
    """Turns the unnamed part of a model without revisions into the part that is added.

    An undo makes it the placeholder again instead of archiving it: a model keeps one part.
    """
    before = rows_of(session, [model.id])
    placeholder = {"quantity": part.quantity, "kind": str(part.kind)}
    changes = {"name": change(None, name)}

    if new.quantity != part.quantity:
        changes["quantity"] = change(part.quantity, new.quantity)

    if new.kind != part.kind:
        changes["kind"] = change(str(part.kind), str(new.kind))

    part.name = name
    part.quantity = new.quantity
    part.kind = new.kind
    unchanged = [field for field in ("quantity", "kind", "archived") if field not in changes]
    item = part_item(model, part)
    words = history_text.part_added(model_item(model), item, None)
    log(
        session,
        actor,
        "part.added",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[item],
        changes=changes,
        facts={"placeholder": placeholder},
        changed_values=[part_value(part.id, field) for field in changes],
        undo_also_needs=[
            *[part_value(part.id, field) for field in unchanged],
            part_revisions(part.id),
            parts_joined(model.id),
        ],
    )


def name_first_part(session: Session, part: Part, name: str) -> None:
    """Without an entry of its own: it is a step of adding or splitting off another part."""
    name = clean_label(name, "A part name")
    check_name_is_free(session, part.model_id, name, part.id)
    part.name = name
    session.flush()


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
        check_name_is_free(session, model.id, name, unnamed.id)
        _take_over_placeholder(session, actor, model, unnamed, name, new)
        reindex(session, model.id)

        return unnamed.id

    before = rows_of(session, [model.id])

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

        name_first_part(session, unnamed, new.first_part_name)

    check_name_is_free(session, model.id, name, None)
    part = Part(
        model_id=model.id,
        name=name,
        quantity=new.quantity,
        kind=new.kind,
        position=next_position(session, model.id),
    )
    session.add(part)
    session.flush()
    _log_added(session, actor, model, part, first_part=unnamed, before=before)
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

    before = rows_of(session, [model.id])
    old_name = part.name
    changes: dict[str, dict[str, Any]] = {}

    if name is not None:
        name = clean_label(name, "A part name")
        check_name_is_free(session, model.id, name, part.id)

        if name != part.name:
            changes["name"] = change(part.name, name)
            part.name = name

    if quantity is not None and quantity != part.quantity:
        _check_quantity(quantity)
        changes["quantity"] = change(part.quantity, quantity)
        part.quantity = quantity

    if kind is not None and kind != part.kind:
        changes["kind"] = change(str(part.kind), str(kind))
        part.kind = kind

    if archived is not None and archived != (part.archived_at is not None):
        if part.merged_into_id is not None:
            raise ConflictError("This part was merged into another one.")

        if archived and [other.id for other in active_parts(session, model.id)] == [part.id]:
            raise ConflictError("A model keeps at least one part.", code="last_part")

        changes["archived"] = change(not archived, archived)
        part.archived_at = utc_now() if archived else None

    if not changes:
        return

    got_first_name = "name" in changes and old_name is None
    is_back = "archived" in changes and not archived
    words = _update_words(model, part, old_name, changes)
    log(
        session,
        actor,
        "part.updated",
        part_item(model, part),
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=[model_item(model)],
        before=before,
        items=[part_item(model, part)],
        changes=changes,
        changed_values=[part_value(part.id, field) for field in changes],
        undo_also_needs=[parts_joined(model.id)] if got_first_name else [],
        ends_undo={parts_joined(model.id): CHANGED_SINCE} if is_back else {},
    )
    reindex(session, model.id)


def _update_words(
    model: Model, part: Part, old_name: str | None, changes: Mapping[str, Mapping[str, Any]]
) -> Words:
    item = part_item(model, part)
    # A simple model never mentions its part, so there the model is what changed.
    shown = item if part.name else model_item(model)

    if len(changes) > 1:
        in_words = [_in_words(field, values) for field, values in changes.items()]

        return history_text.part_details_changed(shown, in_words)

    ((field, values),) = changes.items()

    if field == "name":
        return history_text.part_renamed(model_item(model), item, old_name)

    if field == "archived":
        return history_text.part_archived(model_item(model), item, values["to"])

    if field == "quantity":
        return history_text.part_quantity_changed(shown, _in_words(field, values))

    return history_text.part_purpose_changed(shown, _in_words(field, values))


def _in_words(field: str, values: Mapping[str, Any]) -> FieldChange:
    old, new = values["from"], values["to"]

    if field == "quantity":
        return FieldChange("number needed", str(old), str(new))

    if field == "kind":
        kinds = history_text.KIND_WORDS

        return FieldChange("purpose", kinds[PartKind(old)], kinds[PartKind(new)])

    if field == "archived":
        return FieldChange("removed", "yes" if old else "no", "yes" if new else "no")

    return FieldChange(field, old, new)


def reorder_parts(session: Session, actor: Actor, model_id: UUID, part_ids: Sequence[UUID]) -> None:
    model = get_model(session, model_id, lock=True)
    parts = {part.id: part for part in active_parts(session, model.id)}

    if set(part_ids) != set(parts) or len(part_ids) != len(parts):
        raise InvalidInputError("List every part of this model exactly once.")

    if list(part_ids) == list(parts):
        return

    before = rows_of(session, [model.id])

    for position, part_id in enumerate(part_ids):
        parts[part_id].position = position

    item = model_item(model)
    in_new_order = [part_item(model, parts[part_id]) for part_id in part_ids]
    words = history_text.parts_reordered(item, in_new_order)
    log(
        session,
        actor,
        "part.reordered",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        items=in_new_order,
        changes={
            "order": change([str(part_id) for part_id in parts], [str(one) for one in part_ids])
        },
        changed_values=[model_value(model.id, "part_order")],
    )


def model_of_part(session: Session, part_id: UUID) -> UUID:
    return get_part(session, part_id).model_id


def parts_of(session: Session, model_id: UUID) -> list[PartInfo]:
    """The parts in use, in the owner's order, each with its best revision."""
    model = get_model(session, model_id)

    return _part_infos(model, load_standings(session, [model_id]).get(model_id, []))


def parts_of_models(session: Session, model_ids: Collection[UUID]) -> dict[UUID, list[PartInfo]]:
    """``parts_of`` for several models at once. Models that are gone are left out."""
    models = session.scalars(select(Model).where(Model.id.in_(model_ids))).all()
    standings = load_standings(session, [model.id for model in models])

    return {model.id: _part_infos(model, standings.get(model.id, [])) for model in models}


def parts_merged_into(session: Session, model_ids: Collection[UUID]) -> dict[UUID, frozenset[UUID]]:
    """Per part of these models, the parts that are merged into it now, also by way of another."""
    rows = session.execute(
        select(Part.id, Part.merged_into_id).where(
            Part.model_id.in_(model_ids), Part.merged_into_id.is_not(None)
        )
    )
    merged_into = {row.id: row.merged_into_id for row in rows}
    merged: defaultdict[UUID, set[UUID]] = defaultdict(set)

    for part_id in merged_into:
        into_id = merged_into.get(part_id)

        while into_id is not None and part_id not in merged[into_id]:
            merged[into_id].add(part_id)
            into_id = merged_into.get(into_id)

    return {into_id: frozenset(part_ids) for into_id, part_ids in merged.items()}


def _part_infos(model: Model, standings: Sequence[PartStanding]) -> list[PartInfo]:
    infos = []

    for standing in standings:
        best = standing.best
        infos.append(
            PartInfo(
                part_id=standing.part.id,
                model_id=model.id,
                name=standing.part.name,
                quantity=standing.part.quantity,
                kind=PartKind(standing.part.kind),
                best_revision=revision_ref(model, standing.part, best.revision) if best else None,
            )
        )

    return infos
