"""The copies of each part revision in an attempt, and the plate they came from."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlateRequirement
from filamentry.printer.models import AttemptContentRow


def contents_of(session: Session, attempt_id: UUID) -> list[AttemptContentRow]:
    return list(
        session.scalars(
            select(AttemptContentRow)
            .where(AttemptContentRow.attempt_id == attempt_id)
            .order_by(AttemptContentRow.revision_id)
        )
    )


def replace_contents(session: Session, attempt_id: UUID, copies: dict[UUID, int]) -> None:
    session.execute(delete(AttemptContentRow).where(AttemptContentRow.attempt_id == attempt_id))
    session.add_all(
        AttemptContentRow(attempt_id=attempt_id, revision_id=revision_id, copies=count)
        for revision_id, count in copies.items()
    )
    session.flush()


def known_plate(session: Session, plate_id: UUID | None) -> PlateRequirement | None:
    """None for no plate, and for a plate that is gone since."""
    if plate_id is None:
        return None

    return imports.plate_requirements(session, [plate_id]).get(plate_id)
