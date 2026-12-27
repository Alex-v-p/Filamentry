"""How much of a print was really looked at: gathers the facts for ``coverage_rules``.

Nothing here works out a number itself. For an own print the looks are those of the detector. The
recording has no detector: a look at it counts as checked when a picture was there.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.ai import coverage_rules, detection_print, detection_rules, detection_state
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.coverage_rules import (
    LOOK_EVERY,
    CheckingChange,
    Look,
    Period,
    PrintCoverage,
    PrintRecord,
)
from filamentry.ai.detection_print import FoundProblem, PrintFacts
from filamentry.ai.models import DetectionChange, DetectionSample
from filamentry.core.signals import CLOCK_TOLERANCE_S
from filamentry.printer.contracts import CameraFrame

# A camera picture older than this says nothing about the print now. That a printer status is old
# is another limit: ``coverage_rules.STATUS_FRESH_FOR``.
PICTURE_FRESH_FOR = timedelta(seconds=60)

_LOOK_STATES = {
    SampleStatus.CHECKED: "checked",
    SampleStatus.MISSED: "missed",
    SampleStatus.PENDING: "waiting",
}
# The model gave nothing at all. An answer that couldn't be used is an answer.
_NO_ANSWER = (MissReason.MODEL_TIMEOUT, MissReason.MODEL_UNAVAILABLE)


def is_stale(frame: CameraFrame, now: datetime) -> bool:
    """``now`` is the time on the clock of the picture's printer."""
    age = now - frame.received_at

    # A time in the future is a clock problem, not a sign of freshness.
    return age > PICTURE_FRESH_FOR or age < -timedelta(seconds=CLOCK_TOLERANCE_S)


# ── The coverage of one print ───────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class CheckedCoverage:
    facts: PrintFacts
    coverage: PrintCoverage
    problems: tuple[FoundProblem, ...]
    looks: tuple[Look, ...]
    # Detection was on at some moment of it.
    was_ever_on: bool


def print_coverage(session: Session, attempt_id: UUID) -> CheckedCoverage | None:
    """None: there is no such print, or it was logged by hand."""
    facts = detection_print.facts_of(session, attempt_id)

    if facts is None:
        return None

    # Without a camera nothing was ever expected, whatever the switch says.
    changes = (
        detection_state.changes_of(session, list(facts.record_ids)) if facts.has_camera else []
    )
    at_start = _stopped_at_start(session, facts, changes)
    later = tuple(CheckingChange(one.at, _reason(one)) for one in changes[1:])
    looks = tuple(_looks(session, facts, at_start, later))
    problems = tuple(detection_print.problems_of(session, facts.record_ids))
    was_on = at_start is not MissReason.DETECTION_OFF or any(
        change.stopped_by is not MissReason.DETECTION_OFF for change in later
    )
    record = PrintRecord(
        now=facts.now,
        started_at=facts.started_at,
        first_status_at=facts.first_status_at,
        last_status_at=facts.last_status_at,
        has_ended=facts.has_ended,
        ended_at=facts.ended_at,
        expected_end_at=facts.expected_end_at,
        looks=looks,
        pauses=facts.pauses,
        not_watched=_paused_by_owner(facts, changes),
        stopped_by_at_start=at_start,
        changes=later,
        # One of an unknown kind has to count as well: then it isn't "nothing seen".
        alerted_kinds=frozenset(str(problem.kind or problem.alert_id) for problem in problems),
        is_demo=facts.is_demo,
    )

    return CheckedCoverage(
        facts=facts,
        coverage=coverage_rules.coverage(record),
        problems=problems,
        looks=looks,
        was_ever_on=was_on,
    )


def _reason(change: DetectionChange) -> MissReason | None:
    return None if change.stopped_by is None else MissReason(change.stopped_by)


def _stopped_at_start(
    session: Session, facts: PrintFacts, changes: Sequence[DetectionChange]
) -> MissReason | None:
    if not facts.has_camera:
        return MissReason.DETECTION_OFF

    if changes:
        return _reason(changes[0])

    # No round came by. The recording is there all the same; of an own print nothing is known.
    if facts.is_demo:
        return None if detection_state.is_on(session, facts.source) else MissReason.DETECTION_OFF

    return MissReason.DETECTION_OFF


def _paused_by_owner(facts: PrintFacts, changes: Sequence[DetectionChange]) -> tuple[Period, ...]:
    """Of the times in which nobody looked, those that the owner asked for.

    The others are times in which Filamentry didn't run. Their looks are missing by themselves.
    """
    asked_at = [one.at for one in changes if one.stopped_by == MissReason.WATCHING_PAUSED]

    return tuple(
        period
        for period in facts.not_watched
        if period.ended_at is None
        or any(period.began_at <= at <= period.ended_at for at in asked_at)
    )


def _looks(
    session: Session,
    facts: PrintFacts,
    at_start: MissReason | None,
    changes: Sequence[CheckingChange],
) -> Iterator[Look]:
    if facts.is_demo:
        return _looks_of_recording(facts, at_start, changes)

    return _looks_of_detector(session, facts.record_ids)


def _looks_of_detector(session: Session, record_ids: Sequence[UUID]) -> Iterator[Look]:
    rows = session.scalars(
        select(DetectionSample).where(
            DetectionSample.attempt_id.in_(record_ids),
            DetectionSample.status.in_(list(_LOOK_STATES)),
        )
    )

    for row in rows:
        state = _LOOK_STATES[SampleStatus(row.status)]
        yield Look(
            due_at=row.sampled_at,
            state=state,  # type: ignore[arg-type]
            reason=MissReason(row.reason) if state == "missed" and row.reason else None,
            picture_at=row.frame_at if state == "checked" else None,
            reached=frozenset(row.reached or ()),
        )


def _looks_of_recording(
    facts: PrintFacts, at_start: MissReason | None, changes: Sequence[CheckingChange]
) -> Iterator[Look]:
    """One every 30 seconds while detection was on. No picture goes to a model."""
    start = facts.started_at or facts.first_status_at
    until = facts.ended_at or facts.now
    due_at = start + LOOK_EVERY

    while due_at <= until:
        if _stopped_at(due_at, at_start, changes) is None:
            is_missing = any(
                gap.began_at < due_at and (gap.ended_at is None or due_at < gap.ended_at)
                for gap in facts.camera_gaps
            )
            yield Look(
                due_at,
                "missed" if is_missing else "checked",
                MissReason.NO_FRAME if is_missing else None,
            )

        due_at += LOOK_EVERY


def _stopped_at(
    moment: datetime, at_start: MissReason | None, changes: Sequence[CheckingChange]
) -> MissReason | None:
    stopped_by = at_start

    for change in changes:
        # Turning it off at the moment of a look doesn't take that look away.
        if change.at >= moment:
            break

        stopped_by = change.stopped_by

    return stopped_by


# ── The answers in a row that didn't come ───────────────────────────────────────────────────────
def not_checking_since(session: Session, attempt_id: UUID) -> datetime | None:
    """Since when the model gives no answer, after three pictures in a row without one."""
    looks = session.scalars(
        select(DetectionSample)
        .where(
            DetectionSample.attempt_id == attempt_id,
            DetectionSample.status.in_([SampleStatus.CHECKED, SampleStatus.MISSED]),
        )
        .order_by(DetectionSample.sampled_at.desc())
    )
    first_at = None
    count = 0

    for look in looks:
        if look.reason not in _NO_ANSWER:
            break

        first_at = look.sampled_at
        count += 1

    return first_at if count >= detection_rules.UNANSWERED_IN_A_ROW else None


# ── For the older routes and the answers about a print ──────────────────────────────────────────
@dataclass(frozen=True)
class Coverage:
    """The same numbers in the shape from before ``PrintCoverage``."""

    attempt_id: UUID
    checked: int
    expected: int  # checked plus missed; a look still waiting is neither
    missed_reasons: dict[str, int]
    last_usable_frame_at: datetime | None
    possible_issues: list[str]
    attempt_started_at: datetime | None
    # The first and last look that the detector took or tried to take.
    watched_from: datetime | None
    watched_until: datetime | None
    # True: part of the print before or after the watched time is not in ``expected``.
    start_unknown: bool
    end_unknown: bool
    # Something reached the limit too short for an alert, or an alert doesn't say what it saw.
    something_seen: bool = False

    @property
    def verdict(self) -> str:
        """Never "nothing seen" without a checked picture, or when one of them showed something."""
        if self.possible_issues or self.something_seen:
            return "possible_issue"

        return "nothing_seen" if self.checked else "not_checked"


def coverage(session: Session, attempt_id: UUID) -> Coverage:
    found = print_coverage(session, attempt_id)

    if found is None:
        return Coverage(attempt_id, 0, 0, {}, None, [], None, None, None, True, True)

    result = found.coverage
    looked_at = [look.due_at for look in found.looks]
    until = result.counted_until

    if until is not None:
        looked_at = [at for at in looked_at if at <= until]

    return Coverage(
        attempt_id=attempt_id,
        checked=result.checked,
        expected=result.expected,
        missed_reasons={str(reason): count for reason, count in result.missed},
        last_usable_frame_at=result.last_checked_at,
        possible_issues=sorted({str(one.kind) for one in found.problems if one.kind is not None}),
        attempt_started_at=found.facts.started_at,
        watched_from=min(looked_at, default=None),
        watched_until=max(looked_at, default=None),
        start_unknown=not result.start_known,
        end_unknown=result.claim in ("so_far", "until_last_status"),
        something_seen=result.reached_without_alert > 0 or bool(found.problems),
    )


def samples(
    session: Session, attempt_id: UUID, *, limit: int, offset: int
) -> tuple[list[DetectionSample], int]:
    """The evidence sequence of one print, newest first."""
    query = select(DetectionSample).where(DetectionSample.attempt_id == attempt_id)
    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = session.execute(
        query.order_by(DetectionSample.sampled_at.desc()).limit(limit).offset(offset)
    ).scalars()

    return list(rows), total
