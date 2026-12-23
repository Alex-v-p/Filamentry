"""Pictures taken after the last printer status, when nobody saw how the print went on.

While the status is away such looks count for now. They stop counting when the end was not seen, or
when checking stopped by itself, because the print may have been over by then. When the same print
turns out to be still running, they all count again.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import detection_status, printer_clock
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.models import DetectionSample

# Stopgap: the printer module has this function, but its service does not offer it yet.
from filamentry.printer.alerting import last_status_at as last_status_at
from filamentry.printer.contracts import ActiveAttempt

# Neither checked nor missed, so the coverage leaves it out. Stopgap: belongs in ``SampleStatus``.
NOT_COUNTED = "not_counted"

# ASSUMPTION(detection-limit): how long checking goes on without a status (D7).
_KEEP_CHECKING_FOR = timedelta(hours=1)


@dataclass(frozen=True)
class PrinterSilence:
    """How long ago the printer last said that this print was running."""

    last_status_at: datetime | None
    age: timedelta
    is_silent: bool
    # Too long after the expected end to believe that it still prints.
    is_over_limit: bool


def silence(session: Session, attempt: ActiveAttempt) -> PrinterSilence:
    """All on the clock of the print's printer."""
    last_at = last_status_at(session, attempt.attempt_id)

    if last_at is None:
        return PrinterSilence(None, timedelta(0), is_silent=False, is_over_limit=False)

    now = printer_clock.look_time(session, attempt)
    age = max(now - last_at, timedelta(0))
    is_silent = age > timedelta(seconds=detection_status.stale_after_s(session))
    expected_end = max(attempt.expected_finish_at or last_at, last_at)

    return PrinterSilence(
        last_at,
        age,
        is_silent=is_silent,
        is_over_limit=is_silent and now > expected_end + _KEEP_CHECKING_FOR,
    )


def _split_stretch(
    session: Session, stretch: DetectionSample, last_at: datetime, interval_s: int
) -> None:
    """Keeps the looks up to the last status in the row and puts the rest in one of its own."""
    first_at = stretch.sampled_at - timedelta(seconds=(stretch.looks - 1) * interval_s)

    if first_at > last_at:
        stretch.status = NOT_COUNTED
        return

    kept = int((last_at - first_at).total_seconds() // interval_s) + 1
    rest = stretch.looks - kept
    rest_until = stretch.sampled_at
    rest_slot = stretch.slot
    kept_until = first_at + timedelta(seconds=(kept - 1) * interval_s)

    stretch.looks = kept
    stretch.sampled_at = kept_until.astimezone(UTC)
    stretch.slot = int(kept_until.timestamp() // interval_s)
    # The shortened row frees its slot before the rest takes it.
    session.flush()
    session.add(
        DetectionSample(
            attempt_id=stretch.attempt_id,
            printer_id=stretch.printer_id,
            slot=rest_slot,
            looks=rest,
            sampled_at=rest_until,
            status=NOT_COUNTED,
            reason=stretch.reason,
            findings={},
            sample_output=False,
            simulated=stretch.simulated,
        )
    )
    session.flush()


def stop_counting_after(
    session: Session, attempt_id: UUID, last_at: datetime, interval_s: int
) -> None:
    """The coverage ends at the last status. Doing it again changes nothing."""
    later = session.scalars(
        select(DetectionSample)
        .where(
            DetectionSample.attempt_id == attempt_id,
            DetectionSample.sampled_at > last_at,
            DetectionSample.status != NOT_COUNTED,
        )
        .order_by(DetectionSample.sampled_at)
        .with_for_update()
    ).all()

    for sample in later:
        if sample.status == SampleStatus.PENDING:
            # Whatever a check that is still running finds is dropped, so it was never checked.
            sample.reason = MissReason.SKIPPED

        if sample.reason == MissReason.NOT_RUN and sample.looks > 1:
            _split_stretch(session, sample, last_at, interval_s)
        else:
            sample.status = NOT_COUNTED

    session.flush()


def count_again(session: Session, attempt_id: UUID) -> None:
    """The same print is still running, so what was seen in between was part of it."""
    left_out = session.scalars(
        select(DetectionSample)
        .where(DetectionSample.attempt_id == attempt_id, DetectionSample.status == NOT_COUNTED)
        .order_by(DetectionSample.sampled_at)
        .with_for_update()
    ).all()

    for sample in left_out:
        # Every look that was not checked got its reason before it was left out.
        sample.status = SampleStatus.CHECKED if sample.reason is None else SampleStatus.MISSED

    session.flush()
