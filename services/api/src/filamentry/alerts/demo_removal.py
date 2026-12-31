"""What the alerts module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. An alert is demo
when it was stored as such: it came from the recording, or is about a demo print.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.alerts.models import (
    AlertPicture,
    Finding,
    FinishReference,
    Incident,
    KindChoice,
    NotedResult,
    Period,
    PrinterLook,
)
from filamentry.alerts.pictures import _remove_after_commit


def count_demo(session: Session) -> int:
    return session.scalar(select(func.count(Incident.id)).where(Incident.simulated)) or 0


def remove_demo(
    session: Session, demo_print_ids: Collection[UUID], demo_printer_ids: Collection[UUID]
) -> None:
    """Before the printer module removes its part: that knows which prints are of the demo.

    Pictures go from the disk once the rows are really gone.
    """
    demo_alerts = select(Incident.id).where(Incident.simulated)
    paths = session.scalars(
        select(AlertPicture.path).where(AlertPicture.incident_id.in_(demo_alerts))
    ).all()

    # A picture points at its finding, so it goes first.
    for table in (AlertPicture, Finding, Period):
        session.execute(delete(table).where(table.incident_id.in_(demo_alerts)))

    session.execute(delete(Incident).where(Incident.simulated))

    for per_print in (NotedResult, FinishReference):
        session.execute(delete(per_print).where(per_print.attempt_id.in_(demo_print_ids)))

    session.execute(delete(PrinterLook).where(PrinterLook.printer_id.in_(demo_printer_ids)))
    _end_mutes_of_the_recording(session, demo_print_ids)
    session.expire_all()

    if paths:
        _remove_after_commit(session, paths)


def _end_mutes_of_the_recording(session: Session, demo_print_ids: Collection[UUID]) -> None:
    """A kind muted until a moment or a print of the recording would stay muted for good."""
    session.execute(
        update(KindChoice)
        .where(
            KindChoice.muted,
            or_(KindChoice.until_on_recording, KindChoice.until_attempt_id.in_(demo_print_ids)),
            or_(KindChoice.muted_until.is_not(None), KindChoice.until_attempt_id.is_not(None)),
        )
        .values(muted=False, muted_until=None, until_attempt_id=None, until_on_recording=False)
    )
