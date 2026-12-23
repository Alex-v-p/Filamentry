"""How much of a print the detector really looked at."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.ai import service
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.models import DetectionReport, DetectionSample, DetectionWatch
from filamentry.core.clock import utc_now
from filamentry.core.signals import CLOCK_TOLERANCE_S
from filamentry.printer.contracts import CameraFrame

MIN_STALE_AFTER_S = 60


def stale_after_s(session: Session) -> int:
    """A camera picture older than this says nothing about the print now."""
    return max(MIN_STALE_AFTER_S, 3 * service.controls(session).detection_interval_s)


def is_stale(session: Session, frame: CameraFrame, now: datetime) -> bool:
    """``now`` is the time on the clock of the picture's printer."""
    age_s = (now - frame.received_at).total_seconds()

    # A time in the future is a clock problem, not a sign of freshness.
    return age_s > stale_after_s(session) or age_s < -CLOCK_TOLERANCE_S


@dataclass(frozen=True)
class Coverage:
    attempt_id: UUID
    checked: int
    expected: int  # checked plus missed; a look still waiting is neither
    missed_reasons: dict[str, int]
    last_usable_frame_at: datetime | None
    possible_issues: list[str]
    attempt_started_at: datetime | None
    # The first and last time the detector really ran for this print.
    watched_from: datetime | None
    watched_until: datetime | None
    # True: part of the print before or after the watched time is not in ``expected``.
    start_unknown: bool
    end_unknown: bool

    @property
    def verdict(self) -> str:
        """Never "nothing seen" without at least one checked frame."""
        if self.possible_issues:
            return "possible_issue"

        return "nothing_seen" if self.checked else "not_checked"


def _end_unknown(session: Session, watch: DetectionWatch | None) -> bool:
    """Whether the print may have gone on after the detector last saw it."""
    if watch is None:
        return True

    until = watch.ended_at or utc_now()

    return (until - watch.seen_running_at).total_seconds() > stale_after_s(session)


def _looks(rows: Sequence[DetectionSample]) -> int:
    return sum(row.looks for row in rows)


def coverage(session: Session, attempt_id: UUID) -> Coverage:
    samples = (
        session.execute(select(DetectionSample).where(DetectionSample.attempt_id == attempt_id))
        .scalars()
        .all()
    )
    checked = [sample for sample in samples if sample.status == SampleStatus.CHECKED]
    missed = [sample for sample in samples if sample.status == SampleStatus.MISSED]
    ran = [sample.sampled_at for sample in samples if sample.reason != MissReason.NOT_RUN]
    reasons: Counter[str] = Counter()

    for sample in missed:
        reasons[str(sample.reason)] += sample.looks

    reports = session.execute(
        select(DetectionReport.kind).where(DetectionReport.attempt_id == attempt_id)
    ).scalars()
    watch = session.execute(
        select(DetectionWatch).where(DetectionWatch.attempt_id == attempt_id)
    ).scalar_one_or_none()
    started_at = watch.attempt_started_at if watch else None

    return Coverage(
        attempt_id=attempt_id,
        checked=_looks(checked),
        expected=_looks(checked) + _looks(missed),
        missed_reasons=dict(reasons),
        last_usable_frame_at=max(
            (sample.frame_at for sample in checked if sample.frame_at), default=None
        ),
        possible_issues=sorted(reports),
        attempt_started_at=started_at,
        watched_from=min(ran, default=None),
        watched_until=max(ran, default=None),
        start_unknown=started_at is None,
        end_unknown=_end_unknown(session, watch),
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
