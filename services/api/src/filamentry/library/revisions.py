"""Revisions of a part, the owner's fit verdicts and the preferred revision."""

from collections.abc import Sequence
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.settings import get_settings
from filamentry.library.contracts import FitNote, FitResult, NewRevision, RevisionRef
from filamentry.library.indexing import reindex
from filamentry.library.models import FitRecord, Model, Part, Revision
from filamentry.library.records import (
    get_revision,
    lock_part,
    lock_revision,
    log,
    owner_name,
    revision_owner,
)
from filamentry.library.standings import revision_ref
from filamentry.library.text import clean_label


def local_today() -> date:
    return utc_now().astimezone(ZoneInfo(get_settings().timezone)).date()


def _check_label_is_free(session: Session, part_id: UUID, label: str, own_id: UUID | None) -> None:
    taken = session.scalar(
        select(Revision.id).where(
            Revision.part_id == part_id, Revision.label == label, Revision.id != own_id
        )
    )

    if taken is not None:
        raise ConflictError(f"There is already a revision “{label}”.", code="label_taken")


def add_revision(session: Session, actor: Actor, new: NewRevision) -> UUID:
    model, part = lock_part(session, new.part_id)
    label = clean_label(new.label, "A revision label")

    # Nothing would show a revision that hangs on an archived or merged part.
    if part.archived_at is not None:
        raise ConflictError("Restore this part before adding a revision.", code="part_archived")

    _check_label_is_free(session, part.id, label, None)
    revision = Revision(part_id=part.id, label=label, notes=new.notes, fit=FitResult.UNTESTED)
    session.add(revision)
    session.flush()
    name = owner_name(model, part)
    log(
        session,
        actor,
        "revision.added",
        "revision",
        revision.id,
        f"Added revision “{label}” to “{name}”",
        label=f"{name} · {label}",
    )

    if new.fit is not FitResult.UNTESTED:
        record_fit(session, actor, FitNote(revision.id, new.fit, None, local_today()))

    reindex(session, model.id)

    return revision.id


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
    label = clean_label(label, "A revision label")
    changes: dict[str, dict[str, object]] = {}

    if label != revision.label:
        _check_label_is_free(session, part.id, label, revision.id)
        changes["label"] = {"from": revision.label, "to": label}
        revision.label = label

    if notes != revision.notes:
        changes["notes"] = {"from": revision.notes, "to": notes}
        revision.notes = notes

    if archived != (revision.archived_at is not None):
        changes["archived"] = {"from": not archived, "to": archived}
        revision.archived_at = utc_now() if archived else None

        if archived:
            revision.preferred_at = None

    if not changes:
        return

    log(
        session,
        actor,
        "revision.updated",
        "revision",
        revision.id,
        f"Changed revision “{revision.label}” of “{owner_name(model, part)}”",
        label=f"{owner_name(model, part)} · {revision.label}",
        changes=changes,
    )
    reindex(session, model.id)


def set_preferred(session: Session, actor: Actor, revision_id: UUID, preferred: bool) -> None:
    """The owner's choice of which revision to use; at most one per part."""
    model, part, revision = lock_revision(session, revision_id)

    if preferred == (revision.preferred_at is not None):
        return

    if preferred:
        if revision.archived_at is not None:
            raise ConflictError("Restore this revision before preferring it.")

        for other in session.scalars(
            select(Revision).where(Revision.part_id == part.id, Revision.preferred_at.is_not(None))
        ):
            other.preferred_at = None

        session.flush()

    revision.preferred_at = utc_now() if preferred else None
    name = owner_name(model, part)
    log(
        session,
        actor,
        "revision.preferred" if preferred else "revision.unpreferred",
        "revision",
        revision.id,
        f"{'Preferred' if preferred else 'No longer preferred'}: revision "
        f"“{revision.label}” of “{name}”",
        label=f"{name} · {revision.label}",
        changes={"preferred": {"from": not preferred, "to": preferred}},
    )


def record_fit(session: Session, actor: Actor, note: FitNote) -> UUID:
    """Adds a verdict. The one with the latest date is the revision's fit.

    Saying again what is already the last word for that day changes nothing.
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

    record = FitRecord(
        revision_id=revision.id,
        verdict=note.verdict,
        note=text,
        noted_on=note.noted_on,
        attempt_id=note.attempt_id,
    )
    session.add(record)
    session.flush()
    previous = revision.fit
    revision.fit = session.scalars(
        select(FitRecord.verdict)
        .where(FitRecord.revision_id == revision.id)
        .order_by(FitRecord.noted_on.desc(), FitRecord.created_at.desc(), FitRecord.id.desc())
        .limit(1)
    ).one()
    name = owner_name(model, part)
    log(
        session,
        actor,
        "revision.fit_recorded",
        "revision",
        revision.id,
        f"Recorded the fit of revision “{revision.label}” of “{name}”",
        label=f"{name} · {revision.label}",
        changes={"fit": {"from": previous, "to": revision.fit}},
    )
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
