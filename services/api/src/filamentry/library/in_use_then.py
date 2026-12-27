"""Which revision of a part was in use at an earlier moment, for a print from then (D10, I327).

The app keeps no list of this, but every entry of the library keeps the rows as they were before it.
Taking the changes since that moment back, newest first, gives the choice of then; without one the
rule says it, from the verdicts and prints of then. Where that doesn't give one answer, nobody is
told a guess: the part is left out.

ASSUMPTION(in-use-then): a print from before the first revision was added is of that first one.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.library.contracts import FitResult
from filamentry.library.in_use import standings_of
from filamentry.library.models import FitRecord, Revision, UndoRow
from filamentry.library.standings import PartStanding, RevisionStanding

# Everything that can bring another revision of a part into use.
_ACTIONS = (
    "library.undone",
    "part.merged",
    "part.split",
    "parts.edited",
    "revision.added",
    "revision.fit_recorded",
    "revision.preferred",
    "revision.unpreferred",
    "revision.updated",
)
# Nobody changes the revisions of one part that often after a print.
_LOOK_BACK = 200


@dataclass
class _Then:
    """The columns of a revision that say whether it was in use, as they were."""

    revision: Revision
    part_id: UUID
    preferred_at: datetime | None
    kept_by_app: bool
    archived_at: datetime | None

    def take_back(self, before: Mapping[str, Any]) -> None:
        if "part_id" in before:
            self.part_id = UUID(before["part_id"])

        if "preferred_at" in before:
            self.preferred_at = _moment(before["preferred_at"])

        if "kept_by_app" in before:
            self.kept_by_app = bool(before["kept_by_app"])

        if "archived_at" in before:
            self.archived_at = _moment(before["archived_at"])


@dataclass
class _RevisionThen(RevisionStanding):
    verdict: FitResult = FitResult.UNTESTED

    @property
    def fit(self) -> FitResult:
        return self.verdict


@dataclass
class _PartThen(PartStanding):
    """Only holds the revisions that were there."""

    there: list[RevisionStanding] = field(default_factory=list)

    @property
    def live_revisions(self) -> list[RevisionStanding]:
        return self.there


def revisions_in_use_at(
    session: Session, part_ids: Collection[UUID], moment: datetime
) -> dict[UUID, UUID]:
    """A part that never had a revision is left out, and so is one of which nobody can tell."""
    return {
        part_id: revision_id
        for part_id, standing in standings_of(session, part_ids).items()
        if (revision_id := _in_use_at(session, standing, moment)) is not None
    }


def _in_use_at(session: Session, standing: PartStanding, moment: datetime) -> UUID | None:
    if not standing.live_revisions:
        return None

    rows = _rows_then(session, standing, moment)

    if rows is None:
        return None

    there = [
        one
        for one in rows
        if one.part_id == standing.part.id
        and one.revision.created_at <= moment
        and (one.archived_at is None or one.archived_at > moment)
    ]

    # The model was added after the print, so the print is of the first one.
    if not there:
        return standing.live_revisions[0].revision.id

    # With one revision there is nothing to choose.
    chosen = next((one for one in there if len(there) > 1 and one.preferred_at is not None), None)

    # Something that left no rows chose it since, so nobody knows the choice before it. One that the
    # app stored later, without an entry, only kept in use what was in use already.
    if chosen and chosen.preferred_at and chosen.preferred_at > moment and not chosen.kept_by_app:
        return None

    in_use = chosen.revision if chosen else _by_rule(session, standing, there, moment)

    # A deleted revision has no prints, so this print can't be given to it.
    if in_use is None or in_use.archived_at is not None:
        return None

    # It became one with another since, when parts were merged.
    return in_use.merged_into_id or in_use.id


def _rows_then(session: Session, standing: PartStanding, moment: datetime) -> list[_Then] | None:
    """None: too much happened since."""
    entries, total = activity.list_events(
        session,
        ActivityFilter(item_ids=(standing.part.id,), actions=_ACTIONS, since=moment),
        limit=_LOOK_BACK,
    )

    if total > len(entries):
        return None

    rows = {
        str(one.revision.id): _Then(
            one.revision,
            one.revision.part_id,
            one.revision.preferred_at,
            one.revision.kept_by_app,
            one.revision.archived_at,
        )
        for one in standing.revisions
    }
    changes: dict[UUID, list[UndoRow]] = {}

    for change in session.scalars(
        select(UndoRow).where(
            UndoRow.event_id.in_([entry.id for entry in entries]), UndoRow.table == "revision"
        )
    ):
        changes.setdefault(change.event_id, []).append(change)

    # Newest first.
    for entry in entries:
        deleted = rows.get(str(entry.target_id))

        # Deleting a revision can't be undone from the history, so it left no rows.
        if deleted is not None and entry.facts.get("was_preferred"):
            deleted.preferred_at = deleted.revision.created_at

        for change in changes.get(entry.id, ()):
            row = rows.get(change.key[0])

            if row is not None and change.before is not None:
                row.take_back(change.before)

    return list(rows.values())


def _moment(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _by_rule(
    session: Session, standing: PartStanding, there: Collection[_Then], moment: datetime
) -> Revision | None:
    ids = {one.revision.id for one in there}
    verdicts: dict[UUID, list[FitRecord]] = {}

    for record in session.scalars(
        select(FitRecord)
        .where(FitRecord.revision_id.in_(ids), FitRecord.created_at <= moment)
        .order_by(FitRecord.noted_on, FitRecord.created_at, FitRecord.id)
    ):
        if record.replaced_at is None or record.replaced_at > moment:
            verdicts.setdefault(record.revision_id, []).append(record)

    then = [
        _RevisionThen(
            one.revision,
            fit_records=verdicts.get(one.revision.id, []),
            prints=[
                record
                for record in one.prints
                if min(record.created_at, record.finished_at or record.created_at) <= moment
            ],
            is_demo=one.is_demo,
            verdict=_verdict(verdicts.get(one.revision.id, [])),
        )
        for one in standing.revisions
        if one.revision.id in ids
    ]
    best = _PartThen(standing.part, there=[*then]).by_rule

    return best.revision if best else None


def _verdict(records: list[FitRecord]) -> FitResult:
    return FitResult(records[-1].verdict) if records else FitResult.UNTESTED
