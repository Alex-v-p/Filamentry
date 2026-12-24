"""Taking spools out of use, bringing them back and deleting them for good."""

from collections.abc import Collection, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.administration import CannotBeUsedUp


def used_up_obstacles(session: Session, spool_ids: Collection[UUID]) -> list[CannotBeUsedUp]:
    """Why these spools can't be marked as used up. A spool that can is not in the list."""
    raise NotImplementedError


def retire_spools(
    session: Session,
    actor: Actor,
    spool_ids: Sequence[UUID],
    *,
    demo_now: datetime | None = None,
) -> None:
    """Marks all of these as used up, or none. They leave their slots; history and codes stay.

    ``demo_now`` is the clock of the recorded demo, for the slots of sample spools.
    """
    raise NotImplementedError


def delete_spool(session: Session, actor: Actor, spool_id: UUID) -> None:
    """Deletes a used up spool that no print ever used. Its code is never given out again."""
    raise NotImplementedError


def mark_labels_printed(session: Session, spool_ids: Collection[UUID]) -> None:
    """The print window with these labels opened. Writes no history."""
    raise NotImplementedError
