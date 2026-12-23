"""How long the camera pictures of the detector are kept."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import frames
from filamentry.ai.contracts import MissReason, SampleStatus
from filamentry.ai.models import DetectionReport, DetectionSample
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work

# ASSUMPTION(frame-retention): a one-hour buffer, and evidence of an incident for 30 days.
BUFFER = timedelta(hours=1)
INCIDENT_EVIDENCE = timedelta(days=30)
ABANDONED_AFTER = timedelta(minutes=10)


def remove_old_frames(factory: sessionmaker[Session]) -> None:
    now = utc_now()

    with unit_of_work(factory) as session:
        kept = {
            sample_id
            for ids in session.execute(select(DetectionReport.sample_ids)).scalars()
            for sample_id in ids
        }
        old = session.execute(
            select(DetectionSample).where(
                DetectionSample.sampled_at < now - BUFFER,
                DetectionSample.evidence_path.is_not(None),
            )
        ).scalars()

        for sample in old:
            if str(sample.id) in kept and sample.sampled_at > now - INCIDENT_EVIDENCE:
                continue

            frames.delete(str(sample.evidence_path))
            sample.evidence_path = None

        # A print that ended leaves looks nobody will take.
        for abandoned in session.execute(
            select(DetectionSample).where(
                DetectionSample.status == SampleStatus.PENDING,
                DetectionSample.sampled_at < now - ABANDONED_AFTER,
            )
        ).scalars():
            abandoned.status = SampleStatus.MISSED
            abandoned.reason = MissReason.SKIPPED
