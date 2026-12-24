"""Revisions of a part, the owner's fit verdicts and the preferred revision."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    APP,
    CHANGED_SINCE,
    ActivityFilter,
    Actor,
    ActorType,
    LinkedItem,
    Wording,
)
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.settings import get_settings
from filamentry.library import history_text, in_use
from filamentry.library.contracts import FitNote, FitResult, NewRevision, RevisionRef
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.indexing import reindex
from filamentry.library.models import FitRecord, Model, Part, PrintRecord, Revision
from filamentry.library.records import (
    get_part,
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
from filamentry.library.standings import load_standings, revision_ref
from filamentry.library.text import clean_label, text_or_none
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import (
    fit_record_value,
    part_revisions,
    part_value,
    revision_unused,
    revision_value,
)

# Why an added revision can't be taken back once somebody said how it fits.
_FIT_RECORDED = "fit_recorded"


def _local_day(moment: datetime) -> date:
    return moment.astimezone(ZoneInfo(get_settings().timezone)).date()


def local_today() -> date:
    return _local_day(utc_now())


def _check_label_is_free(session: Session, part_id: UUID, label: str, own_id: UUID | None) -> None:
    taken = session.scalar(
        select(Revision.id).where(
            Revision.part_id == part_id, Revision.label == label, Revision.id != own_id
        )
    )

    if taken is not None:
        raise ConflictError(f"There is already a revision “{label}”.", code="label_taken")


@in_use.announced(in_use.of_new_revision)
def add_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    """Adds a revision. It comes into use, unless the owner's choice or a fit says otherwise."""
    revision_id = _add_revision(session, actor, new)
    _release_app_pin(session, new.part_id)

    return revision_id


@in_use.announced(in_use.of_new_revision)
def add_older_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    """Adds the revision of a file that is older than the one in use, which stays in use.

    The app pins the revision in use for that. The pin ends with the owner's next say: a verdict,
    a choice or another revision.
    """
    # Locked before reading: a choice or a verdict saved meanwhile must count as what is in use.
    lock_part(session, new.part_id)
    _reload_revisions(session, new.part_id)
    in_use = _best_revision_id(session, new.part_id)
    revision_id = _add_revision(session, actor, new)

    if in_use is not None and _best_revision_id(session, new.part_id) != in_use:
        set_preferred(session, APP, in_use, True)

    return revision_id


def _reload_revisions(session: Session, part_id: UUID) -> None:
    """Replaces what the session read of the part's revisions and prints before it had the lock."""
    revision_ids = select(Revision.id).where(Revision.part_id == part_id)

    for query in (
        select(Revision).where(Revision.part_id == part_id),
        select(PrintRecord).where(PrintRecord.revision_id.in_(revision_ids)),
    ):
        session.scalars(query.execution_options(populate_existing=True)).all()


def _best_revision_id(session: Session, part_id: UUID) -> UUID | None:
    part = get_part(session, part_id)

    for standing in load_standings(session, [part.model_id]).get(part.model_id, []):
        if standing.part.id == part_id and standing.best:
            return standing.best.revision.id

    return None


def _app_pin(session: Session, part_id: UUID) -> Revision | None:
    """The preferred revision of the part, when the app chose it last and not the owner."""
    pinned = session.scalar(
        select(Revision).where(Revision.part_id == part_id, Revision.preferred_at.is_not(None))
    )

    if pinned is None:
        return None

    choices, _ = activity.list_events(
        session,
        ActivityFilter(actions=("revision.preferred",), item_ids=(pinned.id,)),
        limit=1,
    )

    return pinned if choices and choices[0].actor_type is ActorType.APP else None


def _release_app_pin(session: Session, part_id: UUID) -> None:
    if pinned := _app_pin(session, part_id):
        set_preferred(session, APP, pinned.id, False)


def _add_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    model, part = lock_part(session, new.part_id)
    label = clean_label(new.label, "A revision label")
    notes = text_or_none(new.notes)

    # Nothing would show a revision that hangs on an archived or merged part.
    if part.archived_at is not None:
        raise ConflictError("Restore this part before adding a revision.", code="part_archived")

    _check_label_is_free(session, part.id, label, None)
    before = rows_of(session, [model.id])
    revision = Revision(
        part_id=part.id,
        label=label,
        notes=notes,
        fit=FitResult.UNTESTED,
        created_at=moment_of_change(),
    )
    session.add(revision)
    session.flush()
    # A first verdict is part of the same save, so it has no entry of its own.
    changes = {"notes": change(None, notes)} if notes else {}

    if new.fit is not FitResult.UNTESTED:
        _add_fit_record(
            session, revision, FitNote(revision.id, new.fit, None, _local_day(moment_of_change()))
        )
        changes["fit"] = change(FitResult.UNTESTED, new.fit)

    item = revision_item(model, part, revision)
    words = history_text.revision_added(_owner(model, part), label, notes, new.fit)
    log(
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
        changed_values=[revision_value(revision.id, "archived")],
        undo_also_needs=[revision_unused(revision.id)],
        # A merge, a split or an added part can't be taken back with this revision in it.
        ends_undo={part_revisions(part.id): CHANGED_SINCE},
    )
    reindex(session, model.id)

    return revision.id


def _owner(model: Model, part: Part) -> Wording:
    """What a revision belongs to, as the history says it."""
    return history_text.piece(model_item(model), named_part(model, part))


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
    """Replaces the editable values. Revisions are archived, never deleted."""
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
    was_in_use = _best_revision_id(session, part.id) == revision.id

    if label != revision.label:
        _check_label_is_free(session, part.id, label, revision.id)
        changes["label"] = change(revision.label, label)
        revision.label = label

    if notes != old_notes:
        changes["notes"] = change(old_notes, notes)
        revision.notes = notes

    if archived != (revision.archived_at is not None):
        changes["archived"] = change(not archived, archived)
        revision.archived_at = utc_now() if archived else None

        if archived and revision.preferred_at is not None:
            revision.preferred_at = None
            loses_preference = True

    if not changes:
        return

    changed_values = [revision_value(revision.id, field) for field in changes]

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
def set_preferred(session: Session, actor: Actor, revision_id: UUID, preferred: bool) -> None:
    """The owner's choice of which revision to use; at most one per part."""
    model, part, revision = lock_revision(session, revision_id)

    if preferred == (revision.preferred_at is not None):
        # What the app only kept in use becomes the owner's own choice.
        is_taken_over = (
            preferred and actor.type is ActorType.OWNER and _app_pin(session, part.id) is not None
        )

        if not is_taken_over:
            return

    before = rows_of(session, [model.id])
    previous: Revision | None = None if preferred else revision

    if preferred:
        if revision.archived_at is not None:
            raise ConflictError("Restore this revision before preferring it.")

        for other in session.scalars(
            select(Revision).where(Revision.part_id == part.id, Revision.preferred_at.is_not(None))
        ):
            other.preferred_at = None

            # Taking over what the app kept in use replaces no other revision.
            if other is not revision:
                previous = other

        session.flush()

    revision.preferred_at = utc_now() if preferred else None
    owner = _owner(model, part)
    old_label = previous.label if previous else None

    if preferred:
        words = history_text.revision_in_use(owner, revision.label, old_label)
    else:
        words = history_text.revision_not_in_use(owner, revision.label)

    item = revision_item(model, part, revision)
    log(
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


def _add_fit_record(session: Session, revision: Revision, note: FitNote) -> FitRecord:
    """Stores a verdict; the one with the latest date becomes the fit of the revision."""
    record = FitRecord(
        revision_id=revision.id,
        verdict=note.verdict,
        note=note.note,
        noted_on=note.noted_on,
        attempt_id=note.attempt_id,
    )
    session.add(record)
    session.flush()
    revision.fit = session.scalars(
        select(FitRecord.verdict)
        .where(FitRecord.revision_id == revision.id)
        .order_by(FitRecord.noted_on.desc(), FitRecord.created_at.desc(), FitRecord.id.desc())
        .limit(1)
    ).one()

    return record


def values_changed_by_fit(session: Session, note: FitNote) -> dict[str, str]:
    """The ``ends_undo`` of the caller's entry about this verdict. Ask before ``record_fit``.

    It locks nothing, so a caller can also ask it before it locks spools.
    """
    revision = get_revision(session, note.revision_id)
    has_later_verdict = session.scalar(
        select(
            exists().where(FitRecord.revision_id == revision.id, FitRecord.noted_on > note.noted_on)
        )
    )
    ends_undo = {revision_unused(revision.id): _FIT_RECORDED}

    if revision.fit != note.verdict and not has_later_verdict:
        ends_undo[revision_value(revision.id, "fit")] = CHANGED_SINCE

    return ends_undo


@in_use.announced(in_use.of_fit)
def record_fit(
    session: Session,
    actor: Actor,
    note: FitNote,
    *,
    record_event: bool = True,
) -> UUID:
    """Adds a verdict. The one with the latest date is the revision's fit.

    Saying again what is already the last word for that day changes nothing.

    ``record_event`` False: the verdict is part of something the caller records itself, such as
    confirming a print. That entry needs ``values_changed_by_fit`` in its ``ends_undo``.
    """
    model, part, revision = lock_revision(session, note.revision_id)

    # A typing mistake in the year would otherwise outrank every later verdict.
    if note.noted_on > local_today():
        raise InvalidInputError("The date of a verdict cannot be in the future.")

    text = (note.note or "").strip() or None
    last = session.scalars(
        select(FitRecord)
        .where(FitRecord.revision_id == revision.id, FitRecord.noted_on == note.noted_on)
        .order_by(FitRecord.created_at.desc(), FitRecord.id.desc())
        .limit(1)
    ).first()

    if last is not None and (last.verdict, last.note, last.attempt_id) == (
        note.verdict,
        text,
        note.attempt_id,
    ):
        return last.id

    before = rows_of(session, [model.id])
    previous = FitResult(revision.fit)
    record = _add_fit_record(session, revision, replace(note, note=text))
    now = FitResult(revision.fit)

    # The fit is still the one an older entry set when this verdict changed nothing about it, so
    # that entry can still be undone.
    changed_value = (
        fit_record_value(record.id) if now is previous else revision_value(revision.id, "fit")
    )

    if record_event:
        owner = _owner(model, part)

        if now is previous:
            words = history_text.fit_noted(owner, revision.label, note.verdict, note.noted_on, now)
        else:
            words = history_text.fit_set(owner, revision.label, previous, now)

        item = revision_item(model, part, revision)
        # The library does not know what the print module calls its print.
        tried_on = [LinkedItem("attempt", note.attempt_id, None)] if note.attempt_id else []
        log(
            session,
            actor,
            "revision.fit_recorded",
            item,
            words.sentence,
            words.detail,
            models=[model_item(model)],
            before=before,
            items=[item, part_item(model, part), *tried_on],
            changes={"fit": change(previous, now)} if now is not previous else {},
            facts={
                "fit_record_id": str(record.id),
                "verdict": note.verdict,
                "note": text,
                "noted_on": note.noted_on.isoformat(),
            },
            changed_values=[changed_value],
            ends_undo={revision_unused(revision.id): _FIT_RECORDED},
        )

    # A poor verdict on yet another revision says nothing about the one the app keeps in use.
    if note.verdict is FitResult.FIT_CONFIRMED or (
        revision.preferred_at is not None and note.verdict is not FitResult.UNTESTED
    ):
        _release_app_pin(session, part.id)

    reindex(session, model.id)

    return record.id


def revision_refs(session: Session, revision_ids: Sequence[UUID]) -> dict[UUID, RevisionRef]:
    """Names and fit for the given revisions; unknown IDs are left out."""
    rows = session.execute(
        select(Revision, Part, Model)
        .join(Part, Part.id == Revision.part_id)
        .join(Model, Model.id == Part.model_id)
        .where(Revision.id.in_(revision_ids))
    ).all()

    return {revision.id: revision_ref(model, part, revision) for revision, part, model in rows}


def check_same_model(session: Session, first_id: UUID, second_id: UUID) -> Model:
    first_model, _ = revision_owner(session, get_revision(session, first_id))
    second_model, _ = revision_owner(session, get_revision(session, second_id))

    if first_model.id != second_model.id:
        raise InvalidInputError("Compare two revisions of the same model.")

    return first_model
