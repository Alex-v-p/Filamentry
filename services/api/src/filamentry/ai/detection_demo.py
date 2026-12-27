"""Taking away what camera detection has of the demo data, for ``ai/demo_removal.py``."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from filamentry.ai.contracts import DetectionSource
from filamentry.ai.models import DetectionChange, DetectionSwitch


def remove_demo(session: Session, demo_attempt_ids: Collection[UUID]) -> None:
    """Afterwards detection is on again for a recording that is loaded anew.

    Loading the demo again without removing it first doesn't come here, so a switch that the owner
    turned off then stays off.
    """
    session.execute(delete(DetectionSwitch).where(DetectionSwitch.source == DetectionSource.DEMO))
    session.execute(delete(DetectionChange).where(DetectionChange.attempt_id.in_(demo_attempt_ids)))
