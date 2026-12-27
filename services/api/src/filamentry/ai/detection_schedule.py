"""Which looks at a running print are due, every few seconds.

A look is noted when it is due, in the rhythm of its own print. Looks that nobody noted are worked
out afterwards by ``coverage_rules``, so a detector that was down can't make the coverage better.
"""

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import detection_print, detection_state, saved_prints
from filamentry.ai.contracts import SampleStatus
from filamentry.ai.coverage_rules import (
    KEEP_CHECKING_FOR,
    LOOK_EVERY,
    look_due_at,
)
from filamentry.ai.detection import JOB_KIND
from filamentry.ai.detection_print import PrintFacts
from filamentry.ai.models import DetectionSample, DetectionWatch
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id
from filamentry.core.jobs import enqueue
from filamentry.printer import service as printer

logger = logging.getLogger(__name__)


def schedule_looks(factory: sessionmaker[Session]) -> None:
    """Notes what stops checking, and asks for a look at each own print when one is due.

    The recording gets no looks: its findings come with it, and no picture of it goes to a model.
    """
    with unit_of_work(factory) as session:
        for attempt in printer.active_attempts(session):
            facts = detection_print.facts_of(session, attempt.attempt_id)

            if facts is None or not facts.has_camera:
                continue

            if not facts.is_demo:
                facts = _settle_start(session, facts)

            stopped_by = detection_state.note(session, facts)

            if stopped_by is None and not facts.is_demo:
                _expect_look(session, facts)

    # Saving pictures of a print goes on with detection off, and a failure there stops no look.
    try:
        saved_prints.follow(factory)
    except Exception:
        logger.exception("Pictures of the print could not be saved in this round")


def _settle_start(session: Session, facts: PrintFacts) -> PrintFacts:
    """Keeps the start that the looks are counted from.

    Preparing is no part of the print, so until its first layer the start moves along. As long as
    it does, both times of the row are the same.
    """
    watch = detection_print.watch_of(session, facts.attempt_id)

    if watch is None:
        watch = DetectionWatch(
            attempt_id=facts.attempt_id,
            attempt_started_at=facts.now if facts.is_preparing else facts.started_at,
            seen_running_at=facts.now,
        )
        session.add(watch)
    elif watch.attempt_started_at != watch.seen_running_at:
        return facts
    elif facts.is_preparing:
        watch.attempt_started_at = watch.seen_running_at = facts.now

    if not facts.is_preparing:
        watch.seen_running_at = facts.now + timedelta(microseconds=1)

    session.flush()

    return replace(facts, started_at=watch.attempt_started_at)


def _expect_look(session: Session, facts: PrintFacts) -> None:
    if detection_print.is_before_first_layer(session, facts) or _has_stopped_by_itself(facts):
        return

    due_at = look_due_at(facts.started_at or facts.first_status_at, facts.now)

    if due_at is None or facts.was_paused_at(due_at):
        return

    # After turning it on, checking begins with the next picture.
    changes = detection_state.changes_of(session, [facts.attempt_id])
    began_at = detection_state.checking_since(changes)

    if began_at is not None and due_at <= began_at:
        return

    if _is_new(session, facts, due_at):
        enqueue(
            session,
            JOB_KIND,
            {"printer_id": str(facts.printer_id)},
            dedupe_key=f"{JOB_KIND}:{facts.printer_id}",
            max_attempts=2,
        )


def _has_stopped_by_itself(facts: PrintFacts) -> bool:
    """Too long after the expected end, or the last status, to believe that it still prints."""
    counted_from = facts.expected_end_at or facts.last_status_at

    return not facts.has_fresh_status and facts.now > counted_from + KEEP_CHECKING_FOR


def _is_new(session: Session, facts: PrintFacts, due_at: datetime) -> bool:
    """Notes the look. False: an earlier round did."""
    created = session.scalar(
        insert(DetectionSample)
        .values(
            id=new_id(),
            attempt_id=facts.attempt_id,
            printer_id=facts.printer_id,
            # Another number for every look, because they are 30 seconds apart.
            slot=int(due_at.timestamp()) // int(LOOK_EVERY.total_seconds()),
            looks=1,
            sampled_at=due_at,
            created_at=utc_now(),
            status=SampleStatus.PENDING,
            findings={},
            sample_output=False,
            simulated=False,
        )
        .on_conflict_do_nothing()
        .returning(DetectionSample.id)
    )

    return created is not None
