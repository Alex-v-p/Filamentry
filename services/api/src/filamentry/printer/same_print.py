"""Whether two records may be about one and the same print. Only the owner makes them one.

The question is asked about a print logged by hand and an observed one of the same kind that
overlap, and about a print that the printer seems to have started twice (D6, "Merging two records").
"""

from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.printer import signals
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, Printer, PrintPair
from filamentry.printer.results import is_by_hand

# Another request can have changed a print that this one read before it waited for a lock.
_AS_SAVED_NOW = {"populate_existing": True}


def merge_candidates(session: Session, attempt: Attempt) -> list[UUID]:
    """The prints about which "is it the same print?" waits for an answer, the longest overlap
    first."""
    return [other.id for other in open_questions(session, attempt)]


def open_questions(session: Session, attempt: Attempt) -> list[Attempt]:
    if not _can_be_asked_about(attempt):
        return []

    found = _overlapping(session, attempt) if _is_logged_or_seen(attempt) else []
    found += [other for other in _started_twice(session, attempt) if other not in found]
    answered = _kept_apart(session, attempt.id, [other.id for other in found])

    return [other for other in found if other.id not in answered]


def must_answer_first(attempt: Attempt, others: Sequence[Attempt]) -> bool:
    """Whether the form can't be saved before the question is answered.

    That is so for the observed print beside a logged one, and for the later of two observed ones.
    A logged print can be saved: it then isn't counted when the other one is.
    """
    if is_by_hand(attempt):
        return False

    return attempt.possible_duplicate or any(is_by_hand(other) for other in others)


def keep_apart(session: Session, attempt_id: UUID, other_id: UUID) -> None:
    """The owner said that they are two prints. Never asked again."""
    first_id, second_id = sorted((attempt_id, other_id))
    session.add(PrintPair(first_id=first_id, second_id=second_id))
    session.flush()


def ask_again(session: Session, attempt_id: UUID, other_id: UUID) -> None:
    pair = session.get(PrintPair, tuple(sorted((attempt_id, other_id))))

    if pair is not None:
        session.delete(pair)
        session.flush()


def _can_be_asked_about(attempt: Attempt) -> bool:
    is_hidden = attempt.merged_into_id is not None or attempt.removed_at is not None

    return not is_hidden and attempt.origin != AttemptOrigin.IMPORTED


def _kept_apart(session: Session, attempt_id: UUID, others: Collection[UUID]) -> set[UUID]:
    if not others:
        return set()

    pairs = session.scalars(
        select(PrintPair).where(
            or_(
                and_(PrintPair.first_id == attempt_id, PrintPair.second_id.in_(others)),
                and_(PrintPair.second_id == attempt_id, PrintPair.first_id.in_(others)),
            )
        )
    )

    return {one for pair in pairs for one in (pair.first_id, pair.second_id)} - {attempt_id}


# --- One logged, the other observed ---------------------------------------------------------------


def _is_logged_or_seen(attempt: Attempt) -> bool:
    return is_by_hand(attempt) or attempt.observed_job_id is not None


def _overlapping(session: Session, attempt: Attempt) -> list[Attempt]:
    times = _interval(session, attempt)

    if times is None:
        return []

    others = session.scalars(
        select(Attempt).where(
            Attempt.origin == AttemptOrigin.OBSERVED
            if is_by_hand(attempt)
            else Attempt.origin == AttemptOrigin.MANUAL,
            Attempt.id != attempt.id,
            Attempt.simulated.is_(attempt.simulated),
            Attempt.merged_into_id.is_(None),
            Attempt.removed_at.is_(None),
            # Filtered in the database, because lists ask this for every row.
            func.coalesce(Attempt.started_at, Attempt.ended_after, Attempt.ended_by, times[0])
            <= times[1],
            or_(Attempt.state == AttemptState.RUNNING, Attempt.ended_by >= times[0]),
        ),
        execution_options=_AS_SAVED_NOW,
    ).all()
    overlaps = [
        (other, overlap)
        for other in others
        if _is_on_same_printer(attempt, other)
        and (overlap := _overlap(times, _interval(session, other))) is not None
    ]
    overlaps.sort(key=lambda one: (-one[1], one[0].id))

    return [other for other, _ in overlaps]


def _is_on_same_printer(first: Attempt, second: Attempt) -> bool:
    return len({first.printer_id, second.printer_id} - {None}) <= 1


def _interval(session: Session, attempt: Attempt) -> tuple[datetime, datetime] | None:
    """When it ran. With only one known time that is one moment; without any there is no question.

    Logged without an end, a print only has the moment of logging, which isn't its end.
    """
    if attempt.state == AttemptState.RUNNING:
        end: datetime | None = _now(session, attempt)
    elif is_by_hand(attempt):
        end = attempt.ended_after
    else:
        end = attempt.ended_by

    start = attempt.started_at or (None if is_by_hand(attempt) else attempt.ended_after)

    if start is None and end is None:
        return None

    return (start or end or utc_now()), (end or start or utc_now())


def _now(session: Session, attempt: Attempt) -> datetime:
    """A demo print runs on the clock of the recording."""
    if not attempt.simulated or attempt.printer_id is None:
        return utc_now()

    return signals.printer_now(session.get_one(Printer, attempt.printer_id))


def _overlap(
    first: tuple[datetime, datetime], second: tuple[datetime, datetime] | None
) -> timedelta | None:
    if second is None:
        return None

    length = min(first[1], second[1]) - max(first[0], second[0])

    return length if length >= timedelta(0) else None


# --- Both observed --------------------------------------------------------------------------------


def _started_twice(session: Session, attempt: Attempt) -> list[Attempt]:
    """The print before it when this one is possibly the same, and the one after it that is."""
    if is_by_hand(attempt) or attempt.printer_id is None or attempt.started_at is None:
        return []

    of_printer = (
        select(Attempt)
        .where(
            Attempt.printer_id == attempt.printer_id,
            Attempt.origin == AttemptOrigin.OBSERVED,
            Attempt.merged_into_id.is_(None),
            Attempt.id != attempt.id,
        )
        .execution_options(**_AS_SAVED_NOW)
    )
    found: list[Attempt] = []

    if attempt.possible_duplicate:
        found += session.scalars(
            of_printer.where(Attempt.started_at <= attempt.started_at)
            .order_by(Attempt.started_at.desc(), Attempt.id.desc())
            .limit(1)
        ).all()

    after = session.scalars(
        of_printer.where(Attempt.started_at >= attempt.started_at)
        .order_by(Attempt.started_at, Attempt.id)
        .limit(1)
    ).first()

    if after is not None and after.possible_duplicate and after not in found:
        found.append(after)

    return found
