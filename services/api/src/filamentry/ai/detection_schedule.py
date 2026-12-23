"""Which looks at a running print were expected, and when the detector was there to take them."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    detection_rules,
    detection_status,
    detection_unseen,
    printer_clock,
    service,
)
from filamentry.ai.contracts import Feature, MissReason, SampleStatus
from filamentry.ai.detection import JOB_KIND
from filamentry.ai.models import DetectionSample, DetectionWatch
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id
from filamentry.core.jobs import enqueue
from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt


def schedule_looks(factory: sessionmaker[Session]) -> None:
    """Notes that a look is expected for each running print and asks for one.

    While detection is off, prints it already watched keep counting missed looks, so switching
    it off can never make the coverage look better.

    A printer without a status may still be printing, so looks go on until long after the
    expected end. What came after the last status only counts once the print is seen again.
    """
    with unit_of_work(factory) as session:
        controls = service.controls(session)
        is_on = service.feature_is_on(controls, Feature.DETECTION)
        now = utc_now()
        interval_s = detection_rules.LOOK_INTERVAL_S
        watches = {
            watch.attempt_id: watch
            for watch in session.execute(
                select(DetectionWatch).where(DetectionWatch.ended_at.is_(None))
            ).scalars()
        }
        attempts = printer.active_attempts(session)

        for attempt in attempts:
            watch = watches.pop(attempt.attempt_id, None) or _watch(session, attempt, now, is_on)

            if watch is None:
                continue

            silence = detection_unseen.silence(session, attempt)
            # The printer decides what was seen running, not this round.
            watch.seen_running_at = now - silence.age

            if silence.is_over_limit and silence.last_status_at is not None:
                detection_unseen.stop_counting_after(
                    session, attempt.attempt_id, silence.last_status_at, interval_s
                )
                continue

            if not silence.is_silent:
                detection_unseen.count_again(session, attempt.attempt_id)

            # Looks belong to the print, so they are counted on the clock of its printer.
            look_at = printer_clock.look_time(session, attempt)
            slot = int(look_at.timestamp() // interval_s)
            _note_missed_looks(session, attempt, slot, interval_s)

            if is_on:
                _expect_look(session, attempt, slot, look_at)

        # The rest stopped running since the last round.
        for watch in watches.values():
            watch.ended_at = now
            _leave_out_unseen(session, watch, interval_s)


def _leave_out_unseen(session: Session, watch: DetectionWatch, interval_s: int) -> None:
    """When nobody saw the print end, its coverage ends at the last status before that."""
    if watch.ended_at is None:
        return

    unseen_s = (watch.ended_at - watch.seen_running_at).total_seconds()
    last_status_at = printer.last_status_at(session, watch.attempt_id)

    if last_status_at is None or unseen_s <= detection_status.stale_after_s():
        return

    detection_unseen.stop_counting_after(session, watch.attempt_id, last_status_at, interval_s)


def _watch(
    session: Session, attempt: ActiveAttempt, now: datetime, is_on: bool
) -> DetectionWatch | None:
    """The record of one print. A print is only taken up while detection is on."""
    watch = session.execute(
        select(DetectionWatch).where(DetectionWatch.attempt_id == attempt.attempt_id)
    ).scalar_one_or_none()

    if watch is None:
        if not is_on:
            return None

        watch = DetectionWatch(
            attempt_id=attempt.attempt_id,
            attempt_started_at=attempt.started_at,
            seen_running_at=now,
        )
        session.add(watch)

    # It was listed as ended and runs again, for example after a gap in the printer's reports.
    watch.ended_at = None

    return watch


def _expect_look(session: Session, attempt: ActiveAttempt, slot: int, look_at: datetime) -> None:
    created = session.execute(
        insert(DetectionSample)
        .values(
            id=new_id(),
            attempt_id=attempt.attempt_id,
            printer_id=attempt.printer_id,
            slot=slot,
            looks=1,
            sampled_at=look_at,
            created_at=utc_now(),
            status=SampleStatus.PENDING,
            findings={},
            sample_output=False,
            simulated=attempt.simulated,
        )
        .on_conflict_do_nothing()
        .returning(DetectionSample.id)
    ).scalar_one_or_none()

    if created:
        enqueue(
            session,
            JOB_KIND,
            {"printer_id": str(attempt.printer_id)},
            dedupe_key=f"{JOB_KIND}:{attempt.printer_id}",
            max_attempts=2,
        )


def _note_missed_looks(
    session: Session, attempt: ActiveAttempt, slot: int, interval_s: int
) -> None:
    """Looks that never happened are still looks that were expected.

    Counts those before ``slot``, from the last look or else from the start of the print. One row
    stands for a whole stretch and grows while the stretch lasts.
    """
    last = session.execute(
        select(DetectionSample)
        .where(DetectionSample.attempt_id == attempt.attempt_id)
        .order_by(DetectionSample.sampled_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if last is not None:
        first_missing = int(last.sampled_at.timestamp() // interval_s) + 1
    elif attempt.started_at is not None:
        first_missing = int(attempt.started_at.timestamp() // interval_s)
    else:
        return

    count = slot - first_missing

    if count <= 0:
        return

    until = datetime.fromtimestamp((slot - 1) * interval_s, UTC)

    if last is not None and last.reason == MissReason.NOT_RUN:
        last.looks += count
        last.slot = slot - 1
        last.sampled_at = until
    else:
        session.add(
            DetectionSample(
                attempt_id=attempt.attempt_id,
                printer_id=attempt.printer_id,
                slot=slot - 1,
                looks=count,
                sampled_at=until,
                status=SampleStatus.MISSED,
                reason=MissReason.NOT_RUN,
                findings={},
                sample_output=False,
                simulated=attempt.simulated,
            )
        )

    session.flush()
