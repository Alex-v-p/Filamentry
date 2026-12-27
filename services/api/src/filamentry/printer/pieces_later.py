"""What the owner says about the pieces of a print after it was confirmed: what was on the plate,
how many were good, and that one of them failed later (D10, "Counting").

Grams, spools and dates of the print never change here. What nobody knows stays unknown.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.library import service as library
from filamentry.printer import history, print_acts, print_edits
from filamentry.printer.attempts import for_edit, get_attempt
from filamentry.printer.contents import contents_of
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.models import Attempt, AttemptContentRow
from filamentry.printer.pieces import proposed_copies
from filamentry.printer.results import STATE_OF_RESULT
from filamentry.printer.saved_form import Confirmation, ContentResult
from filamentry.printer.undo_steps import UndoKind, undoable


@dataclass(frozen=True)
class PieceToCount:
    revision_id: UUID
    copies: int
    # What stands in the field at first. None: empty, because only the owner can tell.
    proposed_good: int | None


@dataclass(frozen=True)
class PrintToCount:
    """A confirmed print of which the parts are known by now, and not yet how many were good."""

    attempt_id: UUID
    version: int
    result: OwnerResult
    ended_at: datetime | None
    pieces: tuple[PieceToCount, ...]


@dataclass(frozen=True)
class FilledContents:
    # Newest first. An unconfirmed print isn't here: its own form asks.
    to_count: tuple[PrintToCount, ...]
    # None: there was no print to fill in.
    undo_id: UUID | None


def was_printed(session: Session, revision_ids: Collection[UUID]) -> bool:
    """Whether a print that counts, waits or runs holds one of these."""
    held = exists().where(
        AttemptContentRow.attempt_id == Attempt.id,
        AttemptContentRow.revision_id.in_(revision_ids),
        Attempt.removed_at.is_(None),
        Attempt.merged_into_id.is_(None),
    )

    return bool(session.scalar(select(held)))


# --- What was on the plate ------------------------------------------------------------------------


def lock_prints_with_unknown_contents(session: Session, plate_id: UUID) -> list[Attempt]:
    """In ID order, before anything else is locked: prints are locked first everywhere."""
    return list(
        session.scalars(
            select(Attempt)
            .where(
                Attempt.plate_id == plate_id,
                Attempt.contents_known.is_(False),
                Attempt.removed_at.is_(None),
                Attempt.merged_into_id.is_(None),
            )
            .order_by(Attempt.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def fill_contents(
    session: Session, actor: Actor, plate_id: UUID, copies: Mapping[UUID, int]
) -> FilledContents:
    """Every print of this plate whose contents nobody knew held these parts (``copies`` per part).

    Each gets the revision that was in use when it was printed, not the one of now.
    """

    def on_plate(attempt: Attempt) -> dict[UUID, int]:
        moment = attempt.started_at or attempt.ended_by or attempt.created_at
        in_use = library.revisions_in_use_at(session, copies.keys(), moment)

        return {in_use[part_id]: number for part_id, number in copies.items() if part_id in in_use}

    prints = lock_prints_with_unknown_contents(session, plate_id)

    return _fill(
        session, actor, prints, {one.id: on_plate(one) for one in prints}, is_everything=True
    )


def add_named_piece(
    session: Session,
    actor: Actor,
    plate_id: UUID,
    revision_id: UUID,
    copies: int,
    *,
    is_everything: bool,
) -> FilledContents:
    """One piece got its name after the plate was printed. It is the revision that was just named,
    because that object is what was printed (I332). ``is_everything``: no other piece of the plate
    is still unknown."""
    prints = lock_prints_with_unknown_contents(session, plate_id)
    contents = {
        one.id: {
            **{row.revision_id: row.copies for row in contents_of(session, one.id)},
            revision_id: copies,
        }
        for one in prints
    }

    return _fill(session, actor, prints, contents, is_everything=is_everything)


def _fill(
    session: Session,
    actor: Actor,
    prints: Sequence[Attempt],
    contents: Mapping[UUID, dict[UUID, int]],
    *,
    is_everything: bool,
) -> FilledContents:
    if not prints:
        return FilledContents((), None)

    with undoable(session, UndoKind.CONFIRMED, prints) as act:
        for attempt in prints:
            session.flush()
            print_edits.edit_contents(
                session,
                actor,
                attempt.id,
                attempt.version,
                contents[attempt.id],
                is_everything=is_everything,
            )

        if len(prints) == 1:
            newest = history.newest_entry(session, prints[0].id)
            act.event_id = None if newest is None else newest.id

    session.flush()
    confirmed = [one for one in prints if one.owner_result not in (None, OwnerResult.UNKNOWN)]
    newest_first = sorted(
        confirmed, key=lambda one: (one.ended_by or one.created_at, one.id), reverse=True
    )
    to_count = [_to_count(session, one) for one in newest_first]

    return FilledContents(tuple(one for one in to_count if one.pieces), act.undo_id)


def _to_count(session: Session, attempt: Attempt) -> PrintToCount:
    result = OwnerResult(attempt.owner_result or OwnerResult.UNKNOWN)

    def proposed(row: AttemptContentRow) -> int | None:
        if result is OwnerResult.PARTLY_GOOD:
            return None

        return proposed_copies(STATE_OF_RESULT[result], row.copies)[0]

    return PrintToCount(
        attempt.id,
        attempt.version,
        result,
        attempt.ended_by,
        tuple(
            PieceToCount(row.revision_id, row.copies, proposed(row))
            for row in contents_of(session, attempt.id)
            if row.good is None
        ),
    )


# --- How many were good ---------------------------------------------------------------------------


def set_good_copies(
    session: Session,
    actor: Actor,
    attempt_id: UUID,
    version: int,
    good: Mapping[UUID, int],
    request_key: str,
) -> print_acts.Done:
    """The result follows: none good is Failed, some is Partly good, all is Good. Cancelled stays.

    "Don't know" is not calling this: the number then stays unknown.
    """
    attempt = for_edit(session, attempt_id, version)
    _refuse_unconfirmed(attempt)
    rows = {row.revision_id: row for row in contents_of(session, attempt.id)}

    if not good.keys() <= rows.keys():
        raise InvalidInputError("That part was not on this plate.")

    counted = {revision_id: good.get(revision_id, row.good) for revision_id, row in rows.items()}

    if not rows or None in counted.values():
        raise InvalidInputError("Choose how many were good, or Don't know.", code="choose_how_many")

    answers = tuple(
        ContentResult(revision_id, number, rows[revision_id].copies - number)
        for revision_id, number in counted.items()
        if number is not None
    )

    if any(not 0 <= one.good <= rows[one.revision_id].copies for one in answers if one.good):
        raise InvalidInputError("Good and failed copies are more than the plate held.")

    return print_acts.save_result(
        session, actor, attempt.id, version, Confirmation(contents=answers), request_key
    )


# --- Failed later ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class MarkedFailed:
    event_id: UUID
    undo_id: UUID | None


def mark_failed_later(
    session: Session, actor: Actor, attempt_id: UUID, revision_id: UUID, count: int
) -> MarkedFailed:
    """Good pieces of a confirmed print that turned out not to work. No spool changes.

    Which build loses them is for the planner, so this has no route of its own.
    """
    attempt = get_attempt(session, attempt_id, lock=True)
    _refuse_unconfirmed(attempt)
    rows = contents_of(session, attempt.id)
    marked = next((row for row in rows if row.revision_id == revision_id), None)

    if count < 1:
        raise InvalidInputError("Choose at least one piece.")

    if marked is None or (marked.good or 0) < count:
        raise ConflictError("There aren't that many good pieces of this print.", code="fewer_good")

    # All parts, because the result of the print follows all of them.
    answers = tuple(
        ContentResult(
            row.revision_id,
            good=(row.good or 0) - count if row is marked else row.good,
            failed=(row.failed or 0) + count if row is marked else row.failed,
        )
        for row in rows
    )
    done = print_acts.save_result(
        session,
        actor,
        attempt.id,
        attempt.version,
        Confirmation(contents=answers),
        f"failed-later:{uuid4()}",
    )
    entry = history.newest_entry(session, attempt.id)
    assert entry is not None  # noqa: S101 - saving other pieces always writes one

    return MarkedFailed(entry.id, done.undo_id)


def _refuse_unconfirmed(attempt: Attempt) -> None:
    if attempt.owner_result is None:
        raise ConflictError("This print isn't confirmed yet.", code="not_confirmed")
