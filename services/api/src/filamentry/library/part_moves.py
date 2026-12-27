"""Merging two parts of a model and splitting one: revisions move with all that hangs on them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import history_parts_text, history_text, in_use
from filamentry.library.contracts import FitResult
from filamentry.library.history_text import MoveEffects
from filamentry.library.indexing import reindex
from filamentry.library.models import FitRecord, Model, Part, PrintRecord, Revision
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
from filamentry.library.revisions import next_revision_label
from filamentry.library.text import clean_label
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import (
    part_revisions,
    part_value,
    parts_joined,
    revision_unused,
    revision_value,
)

# The shape of a revision, in a form where equal means the same shape. One without a known shape is
# left out. The library can't know shapes, so whoever merges parts hands these over.
type Shapes = Mapping[UUID, tuple[str, ...]]


@dataclass(frozen=True)
class RenamedRevision:
    revision_id: UUID
    old_label: str
    new_label: str


@dataclass(frozen=True)
class RevisionMove:
    """Revisions that went from one part to another, and what else changed on the way."""

    source_id: UUID
    target_id: UUID
    moved: Sequence[Revision]
    renamed: Sequence[RenamedRevision]
    # The moved revision that was in use in the source, if any.
    preferred: Revision | None
    # The one that was in use in the target already and stays so, where that says something: it
    # was chosen, or ``preferred`` was only kept by the app.
    target_preferred: Revision | None
    # The one of the target that ``preferred`` became one with, and that has its choice now.
    choice_went_to: Revision | None = None

    @property
    def effects(self) -> MoveEffects:
        label = self.preferred.label if self.preferred else None

        # The target used that revision already, so there is nothing to tell.
        if self.choice_went_to is not None:
            label = None

        stays_in_use = self.target_preferred is None

        return MoveEffects(
            renamed=[(one.old_label, one.new_label) for one in self.renamed],
            in_use=label if stays_in_use else None,
            no_longer_in_use=None if stays_in_use else label,
        )

    def changes(self) -> dict[str, dict[str, Any]]:
        """Labels by the ID of their revision, the revision in use by the ID of its part."""
        moved = [str(revision.id) for revision in self.moved]
        changes = {
            "revisions": {**change(str(self.source_id), str(self.target_id)), "moved": moved}
        }

        if self.renamed:
            changes["labels"] = change(
                {str(one.revision_id): one.old_label for one in self.renamed},
                {str(one.revision_id): one.new_label for one in self.renamed},
            )

        if self.preferred is not None:
            source, target = str(self.source_id), str(self.target_id)
            moved_id = str(self.preferred.id)
            chosen_id = str((self.choice_went_to or self.preferred).id)
            target_before = str(self.target_preferred.id) if self.target_preferred else None
            changes["preferred"] = change(
                {source: moved_id, target: target_before},
                {source: None, target: target_before or chosen_id},
            )

        return changes

    def changed_values(self) -> list[str]:
        values = [
            part_revisions(self.source_id),
            part_revisions(self.target_id),
            *[revision_value(one.revision_id, "label") for one in self.renamed],
        ]

        if self.preferred is not None:
            values.append(part_value(self.source_id, "preferred"))

            # With one of its own, the target still uses the same revision as before.
            if self.target_preferred is None:
                values.append(part_value(self.target_id, "preferred"))

        return values


def _move_revisions(
    session: Session,
    revisions: Sequence[Revision],
    source: Part,
    target: Part,
    *,
    in_use_in_target: UUID | None = None,
    with_next_numbers: bool = False,
    same_as: Mapping[UUID, UUID] | None = None,
) -> RevisionMove:
    """Moves revisions with their files, verdicts and prints, which all hang on the revision.

    ``with_next_numbers``: a name that is taken becomes the next number of the target, instead of
    getting the name of its old part behind it. ``same_as``: the ones that become one with a
    revision of the target, by their ID. They take no number.
    """
    same_as = same_as or {}
    in_target = session.scalars(
        select(Revision)
        .where(Revision.part_id == target.id)
        .order_by(Revision.created_at, Revision.id)
    ).all()
    live_labels = [one.label for one in in_target if one.archived_at is None]
    # A name is free whatever its capitals are, and a deleted revision doesn't hold one.
    labels = {one.label.lower() for one in in_target if one.archived_at is None}
    target_preferred = next((one for one in in_target if one.preferred_at is not None), None)
    preferred = next((one for one in revisions if one.preferred_at is not None), None)
    renamed: list[RenamedRevision] = []

    # Only the app stored it, so that nothing switched in the source. It is no answer about the
    # target, which has a revision in use of its own.
    if preferred is not None and preferred.kept_by_app and target_preferred is None:
        target_preferred = next((one for one in in_target if one.id == in_use_in_target), None)

    if preferred is not None and target_preferred is not None:
        preferred.preferred_at = None
        preferred.kept_by_app = False

    choice_went_to = None

    # A revision that becomes one with another is never in use itself. The choice of the owner was
    # about this shape, so it goes to the one that stays.
    if preferred is not None and target_preferred is None and preferred.id in same_as:
        choice_went_to = next(one for one in in_target if one.id == same_as[preferred.id])
        choice_went_to.preferred_at = preferred.preferred_at
        preferred.preferred_at = None

    for revision in revisions:
        if revision.archived_at is None and revision.label.lower() in labels:
            old_label = revision.label
            suffix = f" ({source.name or 'merged'})"

            if with_next_numbers and revision.id not in same_as:
                revision.label = next_revision_label(live_labels)

            while revision.label.lower() in labels:
                revision.label += suffix

            renamed.append(RenamedRevision(revision.id, old_label, revision.label))

        if revision.archived_at is None:
            labels.add(revision.label.lower())

            if revision.id not in same_as:
                live_labels.append(revision.label)

        revision.part_id = target.id
        session.flush()

    return RevisionMove(
        source.id, target.id, revisions, renamed, preferred, target_preferred, choice_went_to
    )


# --- Merging --------------------------------------------------------------------------------------


@dataclass
class Merged:
    """What merging one part into another changed, for the entry in the history."""

    revisions: Sequence[Revision]
    effects: MoveEffects
    changes: dict[str, dict[str, Any]]
    changed_values: list[str]
    needed: int


def merge_into(
    session: Session, model: Model, source: Part, target: Part, shapes: Shapes | None
) -> Merged:
    """The change itself, without an entry. The caller holds the lock on the model."""
    if source.id == target.id or target.model_id != model.id:
        raise InvalidInputError("Pick another part of the same model.")

    if source.archived_at is not None or target.archived_at is not None:
        raise ConflictError("Only parts in use can be merged.")

    if shapes is not None:
        _check_same_shape(session, source, target, shapes)

    revisions = session.scalars(
        select(Revision)
        .where(Revision.part_id == source.id)
        .order_by(Revision.created_at, Revision.id)
    ).all()
    extra_values: list[str] = []

    # Only a choice of the owner comes along. Nothing else brings a moved one into use (D2).
    with in_use.keep_in_use(session, source.id, target.id) as kept:
        in_use_in_source = kept.in_use.get(source.id)
        in_use_in_target = kept.in_use.get(target.id)
        same_as = _same_shapes(session, revisions, target, in_use_in_target, shapes or {})
        move = _move_revisions(
            session,
            revisions,
            source,
            target,
            in_use_in_target=in_use_in_target,
            with_next_numbers=shapes is not None,
            same_as=same_as,
        )
        _become_one(revisions, same_as)

        if shapes is not None and in_use_in_source and in_use_in_target:
            extra_values = _take_over_fit(session, in_use_in_source, in_use_in_target)

    changes = move.changes()

    # Pieces of both are pieces of one part now, so the plates give as many as before.
    if shapes is not None:
        needed = source.quantity + target.quantity
        changes["quantity"] = change(target.quantity, needed)
        extra_values.append(part_value(target.id, "quantity"))
        target.quantity = needed

    source.archived_at = utc_now()
    source.merged_into_id = target.id
    session.flush()

    return Merged(
        revisions=revisions,
        effects=move.effects,
        changes=changes,
        changed_values=[
            part_value(source.id, "archived"),
            *move.changed_values(),
            *kept.changed_values,
            *extra_values,
        ],
        needed=target.quantity,
    )


def _check_same_shape(session: Session, source: Part, target: Part, shapes: Shapes) -> None:
    standings = in_use.standings_of(session, [source.id, target.id])
    in_use_now = [standings[part.id].best for part in (source, target)]
    found = [None if one is None else shapes.get(one.revision.id) for one in in_use_now]

    if None in found:
        raise ConflictError(
            "The shape of one of these parts isn't known, so they can't be merged.",
            code="shape_unknown",
        )

    if found[0] != found[1]:
        raise ConflictError("These parts have different shapes.", code="different_shapes")


def _same_shapes(
    session: Session,
    revisions: Sequence[Revision],
    target: Part,
    in_use_in_target: UUID | None,
    shapes: Shapes,
) -> dict[UUID, UUID]:
    """Per moved revision the one of the target with the same shape: the one in use there when it
    has that shape, else the newest."""
    kept: dict[tuple[str, ...], UUID] = {}

    for one in session.scalars(
        select(Revision)
        .where(
            Revision.part_id == target.id,
            Revision.archived_at.is_(None),
            Revision.merged_into_id.is_(None),
        )
        .order_by(Revision.id == in_use_in_target, Revision.created_at, Revision.id)
    ):
        if one.id in shapes:
            kept[shapes[one.id]] = one.id

    return {
        one.id: kept[shapes[one.id]]
        for one in revisions
        if one.archived_at is None and shapes.get(one.id) in kept
    }


def _become_one(revisions: Sequence[Revision], same_as: Mapping[UUID, UUID]) -> None:
    """Each keeps its own row, with its files and prints, so that an undo takes them apart again."""
    for one in revisions:
        # Also what became one with it in an earlier merge.
        kept_id = same_as.get(one.id) or same_as.get(one.merged_into_id or one.id)

        if kept_id is not None:
            one.merged_into_id = kept_id


def _take_over_fit(session: Session, source_id: UUID, target_id: UUID) -> list[str]:
    """The fit follows the part merged into; without an answer there, that of the other one."""
    source, target = (session.get_one(Revision, one) for one in (source_id, target_id))

    if target.fit != FitResult.UNTESTED or source.fit == FitResult.UNTESTED:
        return []

    for record in session.scalars(select(FitRecord).where(FitRecord.revision_id == source.id)):
        record.revision_id = target.id

    target.fit = source.fit
    source.fit = FitResult.UNTESTED
    session.flush()

    return [revision_value(one, "fit") for one in (source_id, target_id)]


@in_use.announced(in_use.of_part)
def merge_parts(
    session: Session,
    actor: Actor,
    part_id: UUID,
    into_part_id: UUID,
    *,
    shapes: Shapes | None = None,
) -> UUID | None:
    """Moves every revision of one part to another and archives the emptied part.

    With ``shapes`` only parts of which the revisions in use have the same shape are merged, and
    the numbers needed are added. Returns the entry, None when they were merged already.
    """
    model, source = lock_part(session, part_id)
    target = get_part(session, into_part_id)
    session.refresh(target)

    if source.merged_into_id == target.id:
        return None

    before = rows_of(session, [model.id])
    merged = merge_into(session, model, source, target, shapes)
    words = history_text.parts_merged(
        part_item(model, source), part_item(model, target), merged.effects
    )
    detail = words.detail

    if shapes is not None:
        detail = history_parts_text.with_number_needed(detail, merged.needed)

    event_id = log(
        session,
        actor,
        "part.merged",
        part_item(model, target),
        words.sentence,
        detail,
        models=[model_item(model)],
        before=before,
        items=[
            part_item(model, source),
            *[revision_item(model, target, revision) for revision in merged.revisions],
        ],
        changes=merged.changes,
        changed_values=merged.changed_values,
    )
    reindex(session, model.id)

    return event_id


# --- Splitting ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PartOfPlate:
    """What a part becomes on one of its plates."""

    name: str
    quantity: int


@dataclass(frozen=True)
class SplitByPlate:
    event_id: UUID
    old_revision_id: UUID
    # One per plate, in the order that was given. The first plate keeps the part itself.
    revision_ids: list[UUID] = field(default_factory=list)
    part_ids: list[UUID] = field(default_factory=list)


@in_use.announced(in_use.of_part)
def split_by_plate(
    session: Session, actor: Actor, part_id: UUID, pieces: Sequence[PartOfPlate]
) -> SplitByPlate:
    """One part per plate. The first keeps every revision and file; each other one starts with the
    revision in use, which is a copy of that one.

    Refused after the first print. The library only knows of prints with a result, so the caller
    looks whether one runs or waits, and links the plates to the new revisions.
    """
    model, part = lock_part(session, part_id)
    check_not_printed(session, part.id)
    standing = in_use.standings_of(session, [part.id])[part.id]

    if part.archived_at is not None or standing.best is None or len(pieces) < 2:
        raise InvalidInputError("This part can't be split.")

    shown = standing.best.revision
    # An undo gives the copies back to the part they came from. They are hidden there, and what
    # refers to them, such as a plate, is about that part again.
    copies = [_hidden_copy(session, part, shown) for _ in pieces[1:]]
    before = rows_of(session, [model.id])
    old_name, old_quantity = part.name, part.quantity
    first, *others = pieces
    part.name = free_name(session, model.id, first.name, part.id)
    part.quantity = first.quantity
    session.flush()
    new_parts = []

    for piece, copy in zip(others, copies, strict=True):
        new_part = Part(
            model_id=model.id,
            name=free_name(session, model.id, piece.name, None),
            quantity=piece.quantity,
            kind=part.kind,
            position=next_position(session, model.id),
            filaments=part.filaments,
            shares_colour=part.shares_colour,
        )
        session.add(new_part)
        session.flush()
        copy.part_id = new_part.id
        copy.label = shown.label
        copy.archived_at = None
        session.flush()
        new_parts.append(new_part)

    parts = [part, *new_parts]
    items = [part_item(model, one) for one in parts]
    words = history_parts_text.part_split_by_plate(model_item(model), old_name or "", items)
    event_id = log(
        session,
        actor,
        "part.split",
        items[0],
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=items,
        changes={
            "name": change(old_name, part.name),
            "quantity": change(old_quantity, part.quantity),
            "new_parts": change(None, [str(one.id) for one in new_parts]),
        },
        changed_values=[
            part_value(part.id, "name"),
            part_value(part.id, "quantity"),
            part_revisions(part.id),
            *[part_value(one.id, "archived") for one in new_parts],
        ],
        undo_also_needs=[
            *[part_revisions(one.id) for one in new_parts],
            # Once one of them was printed, its print would be of a revision that is gone.
            *[revision_unused(one.id) for one in copies],
        ],
        ends_undo={parts_joined(model.id): CHANGED_SINCE},
    )
    reindex(session, model.id)

    return SplitByPlate(
        event_id,
        shown.id,
        [shown.id, *(one.id for one in copies)],
        [one.id for one in parts],
    )


def check_not_printed(session: Session, part_id: UUID) -> None:
    printed = session.scalar(
        select(PrintRecord.id)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .where(Revision.part_id == part_id)
        .limit(1)
    )

    if printed is not None:
        raise already_printed()


def already_printed() -> ConflictError:
    return ConflictError(
        "This part was printed already, so it can't be split.", code="already_printed"
    )


def _hidden_copy(session: Session, part: Part, shown: Revision) -> Revision:
    copy = Revision(
        part_id=part.id,
        label=shown.label,
        notes=shown.notes,
        fit=shown.fit,
        archived_at=utc_now(),
        unit_choice=shown.unit_choice,
        unit_set_at=shown.unit_set_at,
        entered_size_x=shown.entered_size_x,
        entered_size_y=shown.entered_size_y,
        entered_size_z=shown.entered_size_z,
        entered_size_at=shown.entered_size_at,
    )
    session.add(copy)
    session.flush()

    return copy


def free_name(session: Session, model_id: UUID, name: str, own_id: UUID | None) -> str:
    """The name, with a number behind it when another part has it."""
    name = clean_label(name, "A part name")
    candidate = name
    number = 1

    while True:
        try:
            check_name_is_free(session, model_id, candidate, own_id)
        except ConflictError:
            number += 1
            candidate = f"{name} ({number})"
        else:
            return candidate


@in_use.announced(in_use.of_part)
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
    before = rows_of(session, [model.id])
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
    move = _move_revisions(session, revisions, source, part)
    _no_longer_one(session, [source, part])
    changed_values = [part_value(part.id, "archived"), *move.changed_values()]

    if first_name_change:
        changed_values.append(part_value(source.id, "name"))

    words = history_text.part_split(
        part_item(model, source), part_item(model, part), len(revisions), move.effects
    )
    log(
        session,
        actor,
        "part.split",
        part_item(model, part),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[
            part_item(model, source),
            *[revision_item(model, part, revision) for revision in revisions],
        ],
        changes={**move.changes(), **first_name_change},
        changed_values=changed_values,
        undo_also_needs=[parts_joined(model.id)] if first_name_change else [],
        ends_undo={parts_joined(model.id): CHANGED_SINCE},
    )
    reindex(session, model.id)

    return part.id


def _no_longer_one(session: Session, parts: Sequence[Part]) -> None:
    """A revision is never one with a revision of another part."""
    revisions = {
        one.id: one
        for one in session.scalars(
            select(Revision).where(Revision.part_id.in_([part.id for part in parts]))
        )
    }

    for one in revisions.values():
        kept = revisions.get(one.merged_into_id) if one.merged_into_id else None

        if kept is not None and kept.part_id != one.part_id:
            one.merged_into_id = None

    session.flush()
