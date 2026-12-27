"""Asking for an STL to be read in the unit that the owner gave to its revision (E23)."""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.jobs import enqueue
from filamentry.imports.parsing.types import ParsedFile
from filamentry.library.units import unit_choices

UNIT_JOB = "imports.read_in_unit"
MAX_ATTEMPTS = 2


def names_no_unit(parsed: ParsedFile) -> bool:
    """An STL. A file with a unit of its own keeps that one, whatever the owner says."""
    return parsed.geometry is not None and parsed.geometry.unit is None


def read_in_unit_later(
    session: Session,
    revision_ids: Collection[UUID],
    *,
    run_after: datetime | None = None,
    only_with_unit: bool = False,
) -> None:
    """Until then everything stays as it was. The job looks for itself which unit counts by then.

    ``only_with_unit``: not for a revision of which the owner never said the unit.
    """
    if only_with_unit:
        revision_ids = unit_choices(session, revision_ids).keys()

    for revision_id in sorted(revision_ids):
        enqueue(
            session,
            UNIT_JOB,
            {"revision_id": str(revision_id)},
            dedupe_key=f"{UNIT_JOB}:{revision_id}",
            run_after=run_after,
            max_attempts=MAX_ATTEMPTS,
        )
