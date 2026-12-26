"""The copies of each part revision in an attempt, and the plate they came from."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.printer.contracts import AttemptState
from filamentry.printer.models import Attempt, AttemptContentRow

# Every change of what a running print holds shares this lock. Who needs to know that nothing of a
# model is printing takes it alone.
_RUNNING_CONTENTS_LOCK = 7_302_061


def contents_of(session: Session, attempt_id: UUID) -> list[AttemptContentRow]:
    return list(
        session.scalars(
            select(AttemptContentRow)
            .where(AttemptContentRow.attempt_id == attempt_id)
            .order_by(AttemptContentRow.revision_id)
        )
    )


def hold_running_contents(session: Session) -> None:
    """Until this transaction ends, no running print gets other contents or another plate.

    Lock the models first: a merge of two prints does that too before it comes here.
    """
    session.execute(select(func.pg_advisory_xact_lock(_RUNNING_CONTENTS_LOCK)))


def replace_contents(
    session: Session,
    attempt: Attempt,
    copies: dict[UUID, int],
    *,
    known: bool,
    keep_results: bool = False,
) -> None:
    """``known`` False: ``copies`` is not all of it, or nobody knows what was on the plate.

    ``keep_results`` keeps what the owner said about a part, as far as it still fits.
    """
    if attempt.state == AttemptState.RUNNING:
        session.execute(select(func.pg_advisory_xact_lock_shared(_RUNNING_CONTENTS_LOCK)))

    previous = {row.revision_id: row for row in contents_of(session, attempt.id)}
    names = library.revision_refs(session, list(copies)) if copies else {}
    rows = []

    for revision_id, count in copies.items():
        row = AttemptContentRow(attempt_id=attempt.id, revision_id=revision_id, copies=count)
        _set_names(row, names.get(revision_id) or previous.get(revision_id))
        old = previous.get(revision_id) if keep_results else None

        if old is not None and (old.good or 0) + (old.failed or 0) <= count:
            row.good = old.good
            row.failed = old.failed
            row.fit = old.fit

        rows.append(row)

    for old in previous.values():
        session.delete(old)

    attempt.contents_known = known
    session.flush()
    session.add_all(rows)
    session.flush()


def _set_names(row: AttemptContentRow, known: RevisionRef | AttemptContentRow | None) -> None:
    if known is not None:
        row.model_name = known.model_name
        row.part_name = known.part_name
        row.revision_label = known.revision_label


def keep_names(session: Session, revision_ids: Collection[UUID]) -> None:
    """Stores the present names with the prints of these revisions, which are about to go.

    The prints stay in the history, and then these names are all that says what they were of.
    """
    names = library.revision_refs(session, list(revision_ids))

    for row in session.scalars(
        select(AttemptContentRow)
        .where(AttemptContentRow.revision_id.in_(revision_ids))
        .order_by(AttemptContentRow.attempt_id)
        .with_for_update()
    ):
        _set_names(row, names.get(row.revision_id))

    session.flush()


def known_plate(session: Session, plate_id: UUID | None) -> PlateRequirement | None:
    """None for no plate, and for a plate that is gone since."""
    if plate_id is None:
        return None

    return imports.plate_requirements(session, [plate_id]).get(plate_id)


def used_channels(plate: PlateRequirement) -> list[ChannelRequirement]:
    """Leaves out a filament that is listed but not used: 0 g is a fact, None is unknown."""
    return [channel for channel in plate.channels if channel.grams != 0]
