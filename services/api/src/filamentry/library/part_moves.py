"""Merging two parts of a model and splitting one: revisions move with all that hangs on them."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import history_text, in_use
from filamentry.library.history_text import MoveEffects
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
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import part_revisions, part_value, parts_joined, revision_value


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

    @property
    def effects(self) -> MoveEffects:
        label = self.preferred.label if self.preferred else None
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
            target_before = str(self.target_preferred.id) if self.target_preferred else None
            changes["preferred"] = change(
                {source: moved_id, target: target_before},
                {source: None, target: target_before or moved_id},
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
) -> RevisionMove:
    """Moves revisions with their files, verdicts and prints, which all hang on the revision."""
    in_target = session.scalars(select(Revision).where(Revision.part_id == target.id)).all()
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

    for revision in revisions:
        if revision.archived_at is None and revision.label.lower() in labels:
            old_label = revision.label
            suffix = f" ({source.name or 'merged'})"

            while revision.label.lower() in labels:
                revision.label += suffix

            renamed.append(RenamedRevision(revision.id, old_label, revision.label))

        if revision.archived_at is None:
            labels.add(revision.label.lower())

        revision.part_id = target.id
        session.flush()

    return RevisionMove(source.id, target.id, revisions, renamed, preferred, target_preferred)


@in_use.announced(in_use.of_part)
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

    before = rows_of(session, [model.id])
    revisions = session.scalars(
        select(Revision).where(Revision.part_id == source.id).order_by(Revision.created_at)
    ).all()

    # Only a choice of the owner comes along. Nothing else brings a moved one into use (D2).
    with in_use.keep_in_use(session, target.id) as kept:
        move = _move_revisions(
            session, revisions, source, target, in_use_in_target=kept.in_use.get(target.id)
        )

    source.archived_at = utc_now()
    source.merged_into_id = target.id
    words = history_text.parts_merged(
        part_item(model, source), part_item(model, target), move.effects
    )
    log(
        session,
        actor,
        "part.merged",
        part_item(model, target),
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[
            part_item(model, source),
            *[revision_item(model, target, revision) for revision in revisions],
        ],
        changes=move.changes(),
        changed_values=[
            part_value(source.id, "archived"),
            *move.changed_values(),
            *kept.changed_values,
        ],
    )
    reindex(session, model.id)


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
