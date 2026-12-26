"""How long the camera pictures of the detector are kept.

The database decides, and a picture is deleted only after that decision is stored. A failure in
between leaves a file that nothing points to; the next round removes it.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import frames
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.models import DetectionReport, DetectionSample
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work

logger = logging.getLogger(__name__)

# ASSUMPTION(frame-retention): a one-hour buffer, and evidence of an incident for 30 days.
BUFFER = timedelta(hours=1)
INCIDENT_EVIDENCE = timedelta(days=30)
ABANDONED_AFTER = timedelta(minutes=10)
# A new picture is on disk just before its look is stored, so a young file is never touched.
UNREFERENCED_AFTER = timedelta(minutes=10)


def remove_old_frames(factory: sessionmaker[Session]) -> None:
    # Ages count from ``created_at``, the real time: ``sampled_at`` can be a recording's.
    now = utc_now()

    with unit_of_work(factory) as session:
        _let_go_of_expired(session, now)
        _close_abandoned(session, now)

    _delete_unreferenced(factory, now)


def _let_go_of_expired(session: Session, now: datetime) -> None:
    evidence = {
        sample_id
        for ids in session.execute(select(DetectionReport.sample_ids)).scalars()
        for sample_id in ids
    }
    past_buffer = session.execute(
        select(DetectionSample).where(
            DetectionSample.created_at < now - BUFFER,
            DetectionSample.evidence_path.is_not(None),
        )
    ).scalars()

    for sample in past_buffer:
        if str(sample.id) in evidence and sample.created_at > now - INCIDENT_EVIDENCE:
            continue

        sample.evidence_path = None


def _close_abandoned(session: Session, now: datetime) -> None:
    """A print that ended leaves looks nobody will take."""
    session.execute(
        update(DetectionSample)
        .where(
            DetectionSample.status == SampleStatus.PENDING,
            DetectionSample.created_at < now - ABANDONED_AFTER,
        )
        .values(status=SampleStatus.MISSED, reason=MissReason.SKIPPED)
    )


def _delete_unreferenced(factory: sessionmaker[Session], now: datetime) -> None:
    # Files first, then the database: a picture stored in between is in neither list.
    candidates = frames.stored_before(frames.EVIDENCE_FOLDER, now - UNREFERENCED_AFTER)

    with unit_of_work(factory) as session:
        referenced = set(
            session.scalars(
                select(DetectionSample.evidence_path).where(
                    DetectionSample.evidence_path.is_not(None)
                )
            )
        )

    for path in candidates:
        if path in referenced:
            continue

        try:
            frames.delete(path)
        except OSError:
            logger.exception("An old camera picture could not be removed; it is tried again later")
