"""Small helpers shared by the library's own files: looking records up and writing history."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.errors import NotFoundError
from filamentry.library.models import Model, ModelFile, Part, Revision


def log(
    session: Session,
    actor: Actor,
    action: str,
    target_type: str,
    target_id: UUID | None,
    summary: str,
    *,
    label: str | None = None,
    changes: dict[str, Any] | None = None,
    ai: dict[str, Any] | None = None,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            target_label=label,
            summary=summary,
            changes=changes or {},
            ai=ai,
        ),
    )


def get_model(session: Session, model_id: UUID, *, lock: bool = False) -> Model:
    if lock:
        # Unsaved changes first: the locked read replaces what the session holds.
        session.flush()

    model = session.get(Model, model_id, with_for_update=lock, populate_existing=lock)

    if model is None:
        raise NotFoundError("This model does not exist.")

    return model


def get_part(session: Session, part_id: UUID) -> Part:
    part = session.get(Part, part_id)

    if part is None:
        raise NotFoundError("This part does not exist.")

    return part


def get_revision(session: Session, revision_id: UUID) -> Revision:
    revision = session.get(Revision, revision_id)

    if revision is None:
        raise NotFoundError("This revision does not exist.")

    return revision


def lock_part(session: Session, part_id: UUID) -> tuple[Model, Part]:
    """Locks the part's model and reads the part again, as the lock holder before us left it."""
    model = get_model(session, get_part(session, part_id).model_id, lock=True)
    part = get_part(session, part_id)
    session.refresh(part)

    return model, part


def lock_revision(session: Session, revision_id: UUID) -> tuple[Model, Part, Revision]:
    """Like ``lock_part``; a merge or split may have moved the revision while we waited."""
    revision = get_revision(session, revision_id)
    model = get_model(session, get_part(session, revision.part_id).model_id, lock=True)
    session.refresh(revision)
    part = get_part(session, revision.part_id)
    session.refresh(part)

    return model, part, revision


def get_model_file(session: Session, model_file_id: UUID) -> ModelFile:
    reference = session.get(ModelFile, model_file_id)

    if reference is None:
        raise NotFoundError("This file is not in the library.")

    return reference


def active_parts(session: Session, model_id: UUID) -> list[Part]:
    """The parts in use, in the owner's order."""
    return list(
        session.scalars(
            select(Part)
            .where(Part.model_id == model_id, Part.archived_at.is_(None))
            .order_by(Part.position, Part.id)
        )
    )


def owner_name(model: Model, part: Part) -> str:
    """How history names a part; a simple model never mentions its part."""
    return f"{model.name} · {part.name}" if part.name else model.name


def revision_owner(session: Session, revision: Revision) -> tuple[Model, Part]:
    part = get_part(session, revision.part_id)

    return get_model(session, part.model_id), part
