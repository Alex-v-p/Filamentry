"""Revisions of a part, and which one the owner chose. Whether they fit is in ``fits.py``."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from filamentry.activity.contracts import (
    CHANGED_SINCE,
    Actor,
    ActorType,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import history_text, in_use
from filamentry.library.contracts import FitNote, FitResult, NewRevision, RevisionRef
from filamentry.library.fits import add_fit_record, local_day

# The local day of today; other files of the library read it from here.
from filamentry.library.fits import local_today as local_today
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.in_use import KeptChoice, choose, clear_choice, keep_in_use
from filamentry.library.indexing import reindex
from filamentry.library.models import Model, Part, PrintRecord, Revision
from filamentry.library.records import (
    active_parts,
    get_revision,
    lock_part,
    lock_revision,
    log,
    model_item,
    moment_of_change,
    named_part,
    part_item,
    revision_item,
    revision_owner,
)
from filamentry.library.standings import PartStanding, revision_ref
from filamentry.library.text import clean_label, text_or_none
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import (
    part_revisions,
    part_value,
    revision_unused,
    revision_value,
)

# "r2": letters with a number behind them. "b": one letter with another one after it.
_NUMBERED = re.compile(r"(.*?)(\d+)")
_ONE_LETTER = re.compile(r"[a-yA-Y]")


def next_revision_label(labels: Sequence[str], also_taken: Collection[str] = ()) -> str:
    """The name to offer for the next revision. ``labels`` are those there are, oldest first.

    It follows the last one: b gives c, 7 gives 8 and r2 gives r3. Anything else gives a number.
    """
    taken = {label.lower() for label in (*labels, *also_taken)}
    candidate = _after(labels[-1]) if labels else None

    if candidate is None:
        candidate = str(len(labels) + 1)

    while candidate.lower() in taken:
        candidate = _after(candidate) or str(len(labels) + 1)

    return candidate


def _after(label: str) -> str | None:
    if numbered := _NUMBERED.fullmatch(label):
        letters, number = numbered.groups()

        return f"{letters}{int(number) + 1}"

    return chr(ord(label) + 1) if _ONE_LETTER.fullmatch(label) else None


def _check_label_is_free(session: Session, part_id: UUID, label: str, own_id: UUID | None) -> None:
    """Capitals don't make another name. A deleted revision gave its name free."""
    others = session.execute(
        select(Revision.id, Revision.label)
        .where(Revision.part_id == part_id, Revision.archived_at.is_(None))
        .order_by(Revision.created_at, Revision.id)
    ).all()
    taken = next(
        (
            other
            for other_id, other in others
            if other.lower() == label.lower() and other_id != own_id
        ),
        None,
    )

    if taken is not None:
        free = next_revision_label([other for _, other in others])

        raise ConflictError(
            f"You already have a revision {taken}. Try {free}.",
            code="label_taken",
            context={"suggestion": free},
        )


@dataclass(frozen=True)
class AddedRevision:
    revision_id: UUID
    event_id: UUID  # what Undo takes


def add_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    """Adds a revision. ``new.use_now`` says whether it comes into use."""
    return add_revision_with_entry(session, actor, new).revision_id


@in_use.announced(in_use.of_new_revision)
def add_revision_with_entry(session: Session, actor: Actor, new: NewRevision) -> AddedRevision:
    """``add_revision`` for a page that offers Undo."""
    return _add_revision(session, actor, new)


@in_use.announced(in_use.of_new_revision)
def add_older_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    """Adds the revision of a file that is older than the one in use, which stays in use.

    The app stores that, not the owner: the next version that is read can still come into use.
    """
    return _add_revision(session, actor, new, is_older=True).revision_id


def _add_revision(
    session: Session, actor: Actor, new: NewRevision, *, is_older: bool = False
) -> AddedRevision:
    model, part = lock_part(session, new.part_id)
    label = clean_label(new.label, "A revision label")
    notes = text_or_none(new.notes)

    # Nothing would show a revision that hangs on an archived or merged part.
    if part.archived_at is not None:
        raise ConflictError("Restore this part before adding a revision.", code="part_archived")

    _check_label_is_free(session, part.id, label, None)
    before = rows_of(session, [model.id])
    # A first verdict is part of the same save, so it has no entry of its own.
    changes = {"notes": change(None, notes)} if notes else {}

    with keep_in_use(session, part.id) as kept:
        present = in_use.standings_of(session, [part.id])[part.id]
        revision = Revision(
            part_id=part.id,
            label=label,
            notes=notes,
            fit=FitResult.UNTESTED,
            created_at=moment_of_change(),
        )
        session.add(revision)
        session.flush()

        if new.fit is not FitResult.UNTESTED:
            verdict = FitNote(revision.id, new.fit, None, local_day(moment_of_change()))
            add_fit_record(session, revision, verdict)
            changes["fit"] = change(FitResult.UNTESTED, new.fit)

        if present.best is None:
            if len(active_parts(session, model.id)) == 1:
                _take_over_model_size(model, revision)
        elif not is_older:
            _decide_use(session, present, revision, new.use_now, kept)

    item = revision_item(model, part, revision)
    words = history_text.revision_added(_owner(model, part), label, notes, new.fit)
    event_id = log(
        session,
        actor,
        "revision.added",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[item, part_item(model, part)],
        changes=changes,
        changed_values=[revision_value(revision.id, "archived"), *kept.changed_values],
        undo_also_needs=[revision_unused(revision.id)],
        # A merge, a split or an added part can't be taken back with this revision in it.
        ends_undo={part_revisions(part.id): CHANGED_SINCE},
    )
    reindex(session, model.id)

    return AddedRevision(revision.id, event_id)


def _decide_use(
    session: Session,
    present: PartStanding,
    added: Revision,
    use_now: bool | None,
    kept: KeptChoice,
) -> None:
    """The answer to "Use this one from now on" for a revision that was just added."""
    chosen, best = present.chosen, present.best
    is_owners_choice = chosen is not None and not chosen.revision.kept_by_app

    if use_now:
        choose(session, added, kept)
    elif use_now is False:
        if best is not None and not is_owners_choice:
            choose(session, best.revision, kept)
    elif not is_owners_choice and not present.is_proven:
        # Nobody was asked: as the box stands when the form opens (D2, "Revision in use").
        if chosen is not None:
            chosen.revision.preferred_at = None
            chosen.revision.kept_by_app = False
            kept.changed_values.append(part_value(added.part_id, "preferred"))

        session.flush()
        now = in_use.standings_of(session, [added.part_id])[added.part_id]

        # A new one that failed already doesn't push another one forward.
        if now.by_rule is not None and now.by_rule.revision is added:
            kept.let_go(added.part_id)


def _take_over_model_size(model: Model, revision: Revision) -> None:
    """The size that was typed while there was no revision belongs to the first one."""
    revision.entered_size_x = model.entered_size_x
    revision.entered_size_y = model.entered_size_y
    revision.entered_size_z = model.entered_size_z
    revision.entered_size_at = model.entered_size_at
    model.entered_size_x = model.entered_size_y = model.entered_size_z = None
    model.entered_size_at = None


def _owner(model: Model, part: Part) -> Wording:
    """What a revision belongs to, as the history says it."""
    return history_text.piece(model_item(model), named_part(model, part))


def save_revision(
    session: Session,
    actor: Actor,
    revision_id: UUID,
    *,
    version: int,
    label: str,
    notes: str | None,
    archived: bool,
) -> None:
    """The owner edits a revision, or brings a deleted one back.

    It never deletes one: that has rules of its own (``delete_revision``), and only ``catalogue``
    knows whether it is printing now.
    """
    _, _, revision = lock_revision(session, revision_id)

    if archived and revision.archived_at is None:
        raise ConflictError('Use "Delete" to delete a revision.', code="use_delete")

    update_revision(
        session, actor, revision_id, version=version, label=label, notes=notes, archived=archived
    )


@in_use.announced(in_use.of_revision)
def update_revision(
    session: Session,
    actor: Actor,
    revision_id: UUID,
    *,
    version: int,
    label: str,
    notes: str | None,
    archived: bool,
) -> None:
    """Replaces the editable values. A deleted revision is only archived, and can come back.

    With ``archived`` it checks no rule: the owner's requests go through ``save_revision`` and
    ``delete_revision``.
    """
    model, part, revision = lock_revision(session, revision_id)
    revision.check_version(version)
    before = rows_of(session, [model.id])
    label = clean_label(label, "A revision label")
    notes = text_or_none(notes)
    old_notes = text_or_none(revision.notes)
    old_label = revision.label
    changes: dict[str, dict[str, Any]] = {}
    loses_preference = False
    # Read before anything changes. A revision can be in use without anyone having chosen it.
    present = in_use.standings_of(session, [part.id]).get(part.id)
    was_in_use = bool(present and present.best and present.best.revision is revision)
    is_deleted = archived and revision.archived_at is None

    if label != old_label:
        changes["label"] = change(old_label, label)

    if notes != old_notes:
        changes["notes"] = change(old_notes, notes)

    if archived != (revision.archived_at is not None):
        changes["archived"] = change(not archived, archived)

    if not changes:
        return

    # Before the new name is set: the next query would already store it.
    if not archived:
        _check_label_is_free(session, part.id, label, revision.id)

    revision.label = label
    revision.notes = notes
    changed_values = [revision_value(revision.id, field) for field in changes]

    if is_deleted:
        # The rule decides again, so nothing is kept.
        revision.archived_at = utc_now()

        if revision.preferred_at is not None:
            clear_choice(session, part.id)
            loses_preference = True
    elif "archived" in changes:
        with keep_in_use(session, part.id) as kept:
            revision.archived_at = None

        changed_values += kept.changed_values

    if loses_preference:
        changed_values.append(part_value(part.id, "preferred"))

    item = revision_item(model, part, revision)
    words = _update_words(_owner(model, part), old_label, label, changes, was_in_use)
    log(
        session,
        actor,
        "revision.updated",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[item, part_item(model, part)],
        changes=changes,
        facts={"was_preferred": loses_preference},
        changed_values=changed_values,
        # A deleted revision is brought back on the model, and one that was brought back is
        # deleted there.
        can_undo="archived" not in changes,
    )
    reindex(session, model.id)


@in_use.announced(in_use.of_revision)
def delete_revision(session: Session, actor: Actor, revision_id: UUID) -> None:
    """What the owner calls deleting. The rule then decides which one is in use (D2).

    Only a revision without prints, and never the last one of its part. Whether it is printing now
    or in a plan is up to the caller. A repeat changes nothing.
    """
    _, part, revision = lock_revision(session, revision_id)

    if revision.archived_at is not None:
        return

    # The prints of a revision that became one with it are its prints too.
    has_prints = session.scalar(
        select(PrintRecord.id)
        .join(Revision, Revision.id == PrintRecord.revision_id)
        .where(or_(Revision.id == revision.id, Revision.merged_into_id == revision.id))
        .limit(1)
    )

    if has_prints is not None:
        raise ConflictError("This revision has prints, so it stays.", code="has_prints")

    others = session.scalar(
        select(Revision.id)
        .where(
            Revision.part_id == part.id,
            Revision.archived_at.is_(None),
            Revision.merged_into_id.is_(None),
            Revision.id != revision.id,
        )
        .limit(1)
    )

    if others is None:
        raise ConflictError("This is the only revision, so it stays.", code="last_revision")

    update_revision(
        session,
        actor,
        revision_id,
        version=revision.version,
        label=revision.label,
        notes=revision.notes,
        archived=True,
    )


def _update_words(
    owner: Wording,
    old_label: str,
    label: str,
    changes: Mapping[str, Mapping[str, Any]],
    was_in_use: bool,
) -> Words:
    if len(changes) > 1:
        in_words = [_in_words(field, values) for field, values in changes.items()]

        return history_text.revision_details_changed(owner, old_label, in_words)

    ((field, values),) = changes.items()

    if field == "label":
        return history_text.revision_renamed(owner, old_label, label)

    if field == "archived":
        return history_text.revision_archived(owner, label, values["to"], was_in_use=was_in_use)

    return history_text.revision_note_changed(owner, label, _in_words(field, values))


def _in_words(field: str, values: Mapping[str, Any]) -> FieldChange:
    old, new = values["from"], values["to"]

    if field == "archived":
        return FieldChange("deleted", "yes" if old else "no", "yes" if new else "no")

    return FieldChange("name" if field == "label" else "note", old, new)


@in_use.announced(in_use.of_revision)
def set_preferred(
    session: Session, actor: Actor, revision_id: UUID, preferred: bool
) -> UUID | None:
    """The owner's choice of which revision to use; at most one per part."""
    model, part, revision = lock_revision(session, revision_id)

    # What the app only kept in use becomes the owner's own choice.
    is_taken_over = preferred and revision.kept_by_app and actor.type is ActorType.OWNER

    if preferred == (revision.preferred_at is not None) and not is_taken_over:
        return None

    before = rows_of(session, [model.id])
    previous: Revision | None = None if preferred else revision

    if preferred:
        if revision.archived_at is not None:
            raise ConflictError("Restore this revision before preferring it.")

        if revision.merged_into_id is not None:
            raise ConflictError("This revision is part of another one now.", code="revision_merged")

        chosen_before = clear_choice(session, part.id)

        # Taking over what the app kept in use replaces no other revision.
        if chosen_before is not revision:
            previous = chosen_before

    revision.preferred_at = utc_now() if preferred else None
    revision.kept_by_app = False
    owner = _owner(model, part)
    old_label = previous.label if previous else None

    if preferred:
        words = history_text.revision_in_use(owner, revision.label, old_label)
    else:
        words = history_text.revision_not_in_use(owner, revision.label)

    item = revision_item(model, part, revision)

    return log(
        session,
        actor,
        "revision.preferred" if preferred else "revision.unpreferred",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model)],
        before=before,
        items=[
            item,
            *([revision_item(model, part, previous)] if previous and preferred else []),
            part_item(model, part),
        ],
        changes={"preferred": change(old_label, revision.label if preferred else None)},
        facts={
            "from_revision_id": str(previous.id) if previous else None,
            "to_revision_id": str(revision.id) if preferred else None,
        },
        changed_values=[part_value(part.id, "preferred")],
    )


def revision_refs(session: Session, revision_ids: Sequence[UUID]) -> dict[UUID, RevisionRef]:
    """Names and fit for the given revisions; unknown IDs are left out.

    One that became one with another is called as that one, and has its fit (D10).
    """
    kept = aliased(Revision)
    rows = session.execute(
        select(Revision, Part, Model, kept)
        .join(Part, Part.id == Revision.part_id)
        .join(Model, Model.id == Part.model_id)
        .outerjoin(kept, kept.id == Revision.merged_into_id)
        .where(Revision.id.in_(revision_ids))
        # The history names the parts in this order, so it is the one of the model page.
        .order_by(Model.id, Part.position, Revision.id)
    ).all()

    return {
        revision.id: replace(revision_ref(model, part, shown or revision), revision_id=revision.id)
        for revision, part, model, shown in rows
    }


@dataclass(frozen=True)
class RevisionName:
    # The one that stays when it became one with another, else its own (D10).
    shown_id: UUID
    label: str


def every_revision_of(session: Session, model_id: UUID) -> dict[UUID, RevisionName]:
    """By ID, also those of removed parts: their prints stay in the history of the model."""
    return every_revision_of_models(session, [model_id])


def every_revision_of_models(
    session: Session, model_ids: Collection[UUID]
) -> dict[UUID, RevisionName]:
    """``every_revision_of`` for several models together."""
    kept = aliased(Revision)
    rows = session.execute(
        select(
            Revision.id,
            func.coalesce(kept.id, Revision.id),
            func.coalesce(kept.label, Revision.label),
        )
        .join(Part, Part.id == Revision.part_id)
        .outerjoin(kept, kept.id == Revision.merged_into_id)
        .where(Part.model_id.in_(model_ids))
    )

    return {revision_id: RevisionName(shown_id, label) for revision_id, shown_id, label in rows}


def check_same_model(session: Session, first_id: UUID, second_id: UUID) -> Model:
    first_model, _ = revision_owner(session, get_revision(session, first_id))
    second_model, _ = revision_owner(session, get_revision(session, second_id))

    if first_model.id != second_model.id:
        raise InvalidInputError("Compare two revisions of the same model.")

    return first_model
