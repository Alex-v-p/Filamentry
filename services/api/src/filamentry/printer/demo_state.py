"""The demo state of the shell: is demo data loaded, what is the printer, which marks show.

It lives with the printer module until the demo module of D9 takes it over: the source and the
owner's prints are here, and the shell needs one answer.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.demo_port import demo_now
from filamentry.library.demo_removal import has_own_models
from filamentry.printer.models import Attempt
from filamentry.printer.schemas import DemoState
from filamentry.spools.demo_removal import has_own_spools


def is_demo_data_loaded(session: Session) -> bool:
    return demo_now(session).is_loaded


def _has_own_items(session: Session) -> bool:
    """Whether something of the owner's own stands beside the samples ("Demo mark" in D0).

    ASSUMPTION(demo-own-items): plans and plates aren't looked at. One of the owner's own needs a
    model or a spool of his own too, except a sample model planned with another source, and then
    the marks show anyway.
    """
    if has_own_models(session) or has_own_spools(session):
        return True

    own_print = select(Attempt.id).where(
        Attempt.simulated.is_(False),
        Attempt.merged_into_id.is_(None),
        Attempt.removed_at.is_(None),
    )

    return session.scalars(own_print.limit(1)).first() is not None


def _shows_marks(session: Session, source: PrinterSource) -> bool:
    # With an own printer or none, every sample item stands beside what is real.
    return source is not PrinterSource.DEMO or _has_own_items(session)


def current(session: Session) -> DemoState:
    source = alerts.printer_source(session)

    return DemoState(
        demo_data_loaded=is_demo_data_loaded(session),
        printer_source=source,
        # Not only while demo data is loaded: recorded prints and alerts stay after it is gone.
        show_demo_marks=_shows_marks(session, source),
    )
