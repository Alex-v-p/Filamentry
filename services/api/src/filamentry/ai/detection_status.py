"""How much of a print the detector really looked at."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.ai import service
from filamentry.ai.contracts import SampleStatus
from filamentry.ai.models import DetectionReport, DetectionSample

MIN_STALE_AFTER_S = 60


def stale_after_s(session: Session) -> int:
    """A camera picture older than this says nothing about the print now."""
    return max(MIN_STALE_AFTER_S, 3 * service.controls(session).detection_interval_s)


@dataclass(frozen=True)
class Coverage:
    attempt_id: UUID
    checked: int
    expected: int  # checked plus missed; a look still waiting is neither
    missed_reasons: dict[str, int]
    last_usable_frame_at: datetime | None
    possible_issues: list[str]

    @property
    def verdict(self) -> str:
        """Never "nothing seen" without at least one checked frame."""
        if self.possible_issues:
            return "possible_issue"

        return "nothing_seen" if self.checked else "not_checked"


def coverage(session: Session, attempt_id: UUID) -> Coverage:
    samples = (
        session.execute(select(DetectionSample).where(DetectionSample.attempt_id == attempt_id))
        .scalars()
        .all()
    )
    checked = [sample for sample in samples if sample.status == SampleStatus.CHECKED]
    missed = [sample for sample in samples if sample.status == SampleStatus.MISSED]
    reports = session.execute(
        select(DetectionReport.kind).where(DetectionReport.attempt_id == attempt_id)
    ).scalars()

    return Coverage(
        attempt_id=attempt_id,
        checked=len(checked),
        expected=len(checked) + len(missed),
        missed_reasons=dict(Counter(str(sample.reason) for sample in missed)),
        last_usable_frame_at=max(
            (sample.frame_at for sample in checked if sample.frame_at), default=None
        ),
        possible_issues=sorted(reports),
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
