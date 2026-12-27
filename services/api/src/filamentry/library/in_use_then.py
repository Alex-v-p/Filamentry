"""Which revision of a part was in use at an earlier moment, for a print from then (D10, I327).

ASSUMPTION(in-use-then): the app keeps no list of this. It follows from the choices in the history
and from when each revision was added; a choice that was made together with adding a revision counts
from the moment of that revision.
"""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.library.in_use import standings_of
from filamentry.library.models import Revision
from filamentry.library.standings import PartStanding

_CHOICES = ("revision.preferred", "revision.unpreferred")
# Nobody changes the revision of one part that often after a print.
_LOOK_BACK = 200


def revisions_in_use_at(
    session: Session, part_ids: Collection[UUID], moment: datetime
) -> dict[UUID, UUID]:
    """A part that never had a revision is left out."""
    return {
        part_id: revision_id
        for part_id, standing in standings_of(session, part_ids).items()
        if (revision_id := _in_use_at(session, standing, moment)) is not None
    }


def _in_use_at(session: Session, standing: PartStanding, moment: datetime) -> UUID | None:
    if standing.best is None:
        return None

    revisions = [one.revision for one in standing.live_revisions]
    there = [one for one in revisions if one.created_at <= moment]

    # The model was added after the print, so the print is of the first one.
    if not there:
        return revisions[0].id

    if len(revisions) == 1:
        return revisions[0].id

    ids = {one.id for one in there}
    replaced = _replaced_after(session, standing.part.id, moment)

    if replaced in ids:
        return replaced

    is_choice_from_then = replaced is None and standing.chosen is not None

    if is_choice_from_then and standing.chosen and standing.chosen.revision.id in ids:
        return standing.chosen.revision.id

    return there[-1].id


def _replaced_after(session: Session, part_id: UUID, moment: datetime) -> UUID | None:
    """The revision that the first choice after this moment took out of use. None: no choice."""
    entries, _ = activity.list_events(
        session,
        ActivityFilter(item_ids=(part_id,), actions=_CHOICES, since=moment),
        limit=_LOOK_BACK,
    )

    for entry in reversed(entries):
        replaced = entry.facts.get("from_revision_id")

        if replaced is None:
            continue

        # A merge can have moved it to another part since.
        found = session.scalar(
            select(Revision.id).where(Revision.id == UUID(replaced), Revision.part_id == part_id)
        )

        if found is not None:
            return found

    return None
