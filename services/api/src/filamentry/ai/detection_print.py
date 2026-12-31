"""What coverage and detection need to know about a print, gathered from other modules.

Some of it stands in no ``service`` yet. Everything that is read from the tables of ``printer`` and
``alerts`` is in this file and nowhere else in ``ai``, and moves to their ``service`` with the next
change of those modules, as in ``storage/borrowed.py``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import printer_clock
from filamentry.ai.contracts import DetectionKind, DetectionSource
from filamentry.ai.coverage_rules import STATUS_FRESH_FOR, Period
from filamentry.ai.models import DetectionReport, DetectionWatch
from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    PrinterStatus,
    StartKnown,
    StretchKind,
)
from filamentry.printer.merged_records import merged_into
from filamentry.printer.models import Attempt, Job, Printer

_KINDS = frozenset(DetectionKind)


def source_of(*, simulated: bool) -> DetectionSource:
    return DetectionSource.DEMO if simulated else DetectionSource.OWN


@dataclass(frozen=True)
class FoundProblem:
    alert_id: UUID
    # None: the alert doesn't say which. It still means that something was seen.
    kind: DetectionKind | None


@dataclass(frozen=True)
class PrintFacts:
    """A print that a printer reported. All times are on the clock of that printer."""

    attempt_id: UUID
    # Also those of the records that were merged into it.
    record_ids: tuple[UUID, ...]
    printer_id: UUID
    name: str | None
    is_demo: bool
    has_camera: bool
    now: datetime

    # None: unknown.
    started_at: datetime | None
    first_status_at: datetime
    last_status_at: datetime
    # It downloads or heats: nothing is printed yet.
    is_preparing: bool
    has_ended: bool
    # None after the end: nobody saw it.
    ended_at: datetime | None
    expected_end_at: datetime | None

    pauses: tuple[Period, ...]
    # Nobody looked: the owner paused the watching, or Filamentry wasn't running.
    not_watched: tuple[Period, ...]
    camera_gaps: tuple[Period, ...]

    @property
    def source(self) -> DetectionSource:
        return source_of(simulated=self.is_demo)

    @property
    def has_fresh_status(self) -> bool:
        return self.now - self.last_status_at <= STATUS_FRESH_FOR

    @property
    def paused_since(self) -> datetime | None:
        """None: it isn't paused, or without a status nobody knows whether it still is."""
        if not self.has_fresh_status:
            return None

        return next((one.began_at for one in self.pauses if one.ended_at is None), None)

    def was_paused_at(self, moment: datetime) -> bool:
        """A look at that moment is no part of the count. The first moment of a pause still is."""
        is_over = any(
            one.ended_at is not None and one.began_at < moment <= one.ended_at
            for one in self.pauses
        )

        return is_over or (self.paused_since is not None and moment > self.paused_since)

    @property
    def is_unwatched_now(self) -> bool:
        """Only the owner's pause is still going on: a time that Filamentry missed is over."""
        return any(period.ended_at is None for period in self.not_watched)


def facts_of(session: Session, attempt_id: UUID) -> PrintFacts | None:
    """None: there is no such print, or no printer reported it."""
    attempt = session.get(Attempt, attempt_id)

    if attempt is None or attempt.printer_id is None or attempt.observed_job_id is None:
        return None

    job = session.get_one(Job, attempt.observed_job_id)
    row = session.get_one(Printer, attempt.printer_id)
    records = (attempt.id, *(one.id for one in merged_into(session, attempt.id)))
    has_ended = attempt.state != AttemptState.RUNNING
    last_status_at = attempt.ended_after if has_ended else job.last_seen_at
    ends_seen = attempt.ended_after == attempt.ended_by
    stretches = printer.stretches_of(session, attempt.id)

    def periods(kind: StretchKind) -> tuple[Period, ...]:
        return tuple(Period(one.began_at, one.ended_at) for one in stretches if one.kind is kind)

    return PrintFacts(
        attempt_id=attempt.id,
        record_ids=records,
        printer_id=row.id,
        name=attempt.label,
        is_demo=attempt.simulated,
        has_camera=has_camera(row),
        now=printer_clock.step_time(session, row.id),
        started_at=_started_at(session, attempt, job),
        # After a merge the job is the later one; the print itself began with the first.
        first_status_at=min(job.first_seen_at, attempt.started_at or job.first_seen_at),
        last_status_at=last_status_at or job.last_seen_at,
        is_preparing=not has_ended and job.last_state == PrinterStatus.PREPARING,
        has_ended=has_ended,
        ended_at=attempt.ended_by if has_ended and ends_seen else None,
        expected_end_at=job.expected_finish_at,
        pauses=periods(StretchKind.PAUSED),
        not_watched=periods(StretchKind.NOT_WATCHED),
        camera_gaps=periods(StretchKind.CAMERA_GAP),
    )


def reported_progress(
    session: Session, attempt: Attempt
) -> tuple[str, datetime, int | None] | None:
    """The last report for this attempt's own job. A print logged by hand has no report."""
    if attempt.observed_job_id is None:
        return None

    job = session.get_one(Job, attempt.observed_job_id)
    percent = None if job.last_progress_pct is None else int(job.last_progress_pct)

    return job.last_state, job.last_seen_at, percent


def _started_at(session: Session, attempt: Attempt, job: Job) -> datetime | None:
    """The start that was settled at the first round, else what the printer says now.

    A start that is worked out moves a little with every status. The looks of a print need one
    rhythm, so the first answer stays.
    """
    watch = watch_of(session, attempt.id)

    if watch is not None:
        return watch.attempt_started_at

    if attempt.start_is != StartKnown.ALREADY_PRINTING:
        return attempt.started_at

    if job.last_elapsed_s is None:
        return None

    return job.last_seen_at - timedelta(seconds=job.last_elapsed_s)


def watch_of(session: Session, attempt_id: UUID) -> DetectionWatch | None:
    return session.scalars(
        select(DetectionWatch).where(DetectionWatch.attempt_id == attempt_id)
    ).one_or_none()


def is_before_first_layer(session: Session, facts: PrintFacts) -> bool:
    """Heating or homing in the middle of a print, after a pause for example, is part of it."""
    if not facts.is_preparing:
        return False

    watch = watch_of(session, facts.attempt_id)

    # Both times move along until it is seen printing (``detection_schedule``).
    return watch is None or watch.attempt_started_at == watch.seen_running_at


def demo_prints(session: Session) -> list[UUID]:
    return list(session.scalars(select(Attempt.id).where(Attempt.simulated)))


def has_camera(row: Printer) -> bool:
    return row.capabilities.get(Capability.CAMERA) != CapabilitySupport.UNSUPPORTED


def ended_prints(session: Session, *, is_demo: bool, limit: int) -> list[UUID]:
    """The last prints that a printer of this source reported, newest first."""
    return list(
        session.scalars(
            select(Attempt.id)
            .where(
                Attempt.origin == AttemptOrigin.OBSERVED,
                Attempt.state != AttemptState.RUNNING,
                Attempt.simulated.is_(is_demo),
                Attempt.merged_into_id.is_(None),
                Attempt.removed_at.is_(None),
            )
            .order_by(Attempt.ended_by.desc(), Attempt.id.desc())
            .limit(limit)
        )
    )


def problems_of(session: Session, record_ids: Sequence[UUID]) -> list[FoundProblem]:
    """What was alerted about these records, oldest first: by the detector or by the recording."""
    reports = session.scalars(
        select(DetectionReport)
        .where(DetectionReport.attempt_id.in_(record_ids))
        .order_by(DetectionReport.created_at)
    )
    found: dict[UUID, DetectionKind | None] = {
        row.incident_id: DetectionKind(row.kind) for row in reports
    }

    for incident_id, code in session.execute(
        select(Incident.id, Incident.code)
        .where(
            Incident.attempt_id.in_(record_ids),
            Incident.category == AlertCategory.VISUAL_FAILURE,
        )
        .order_by(Incident.first_observed_at, Incident.id)
    ):
        found.setdefault(incident_id, DetectionKind(code) if code in _KINDS else None)

    return [FoundProblem(alert_id, kind) for alert_id, kind in found.items()]
