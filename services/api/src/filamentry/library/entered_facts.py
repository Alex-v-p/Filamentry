"""Filaments and sizes that are not read from a file by the library itself."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import Filament, SizeMm


def record_filaments(session: Session, model_id: UUID, filaments: Sequence[Filament]) -> None:
    raise NotImplementedError


def set_part_filaments(
    session: Session, actor: Actor, part_id: UUID, filaments: Sequence[Filament] | None
) -> UUID | None:
    raise NotImplementedError


def set_revision_size(
    session: Session, actor: Actor, revision_id: UUID, size: SizeMm | None
) -> UUID | None:
    raise NotImplementedError
