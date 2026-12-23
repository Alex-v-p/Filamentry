"""The demo state of the shell: is demo data loaded, what is the printer, which marks show.

It lives with the printer module until the demo module of D9 takes it over: the source and the
owner's prints are here, and the shell needs one answer.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.settings import get_settings
from filamentry.printer.contracts import AttemptOrigin
from filamentry.printer.models import Attempt
from filamentry.printer.schemas import DemoState

# Whether a print is a sample ("What is demo" in D0). The one place that says so: the views and
# the marks both go by it. A recorded print is one, also after it was merged into a record the
# owner logged, which then holds its job. Any other print the owner logged or imported can only
# be one when it is of a sample model, so without a plate it is the owner's own, also on the demo
# printer.
#
# ASSUMPTION(demo-print): a hand-logged print with a plate on the demo printer counts as a sample,
# because the library doesn't say yet which models are samples. It can be wrong both ways: a plate
# of an own model there shows "Demo" (as does one of a sample model logged while the source was no
# longer the recorded demo), and a plate of a sample model logged without the demo printer counts
# as the owner's own and switches the marks on. D6 S1 is to decide it once and store it per print.
_IS_DEMO_PRINT = and_(
    Attempt.simulated.is_(True),
    # The origin stays needed: a record that was merged into another one loses its job.
    or_(
        Attempt.origin == AttemptOrigin.OBSERVED,
        Attempt.observed_job_id.is_not(None),
        Attempt.plate_id.is_not(None),
    ),
)


def is_demo_data_loaded() -> bool:
    """For the demo seed to answer from what it loaded.

    ASSUMPTION(demo-loaded): until there is a seed, the installation setting that marks an
    installation as demo data says so.
    """
    return get_settings().demo


def demo_print_ids(session: Session, attempt_ids: Collection[UUID]) -> set[UUID]:
    """Which of these prints are samples."""
    samples = select(Attempt.id).where(Attempt.id.in_(attempt_ids), _IS_DEMO_PRINT)

    return set(session.scalars(samples))


def _has_own_items(session: Session) -> bool:
    """Whether something of the owner's own stands beside the samples ("Demo mark" in D0).

    ASSUMPTION(demo-own-items): only prints are looked at. Own models, spools, plans and plates
    join when their modules can tell them from the samples.
    """
    own_print = select(Attempt.id).where(~_IS_DEMO_PRINT, Attempt.merged_into_id.is_(None))

    return session.scalars(own_print.limit(1)).first() is not None


def _shows_marks(session: Session, source: PrinterSource) -> bool:
    # With an own printer or none, every sample item stands beside what is real.
    return source is not PrinterSource.DEMO or _has_own_items(session)


def current(session: Session) -> DemoState:
    source = alerts.printer_source()

    return DemoState(
        demo_data_loaded=is_demo_data_loaded(),
        printer_source=source,
        # Not only while demo data is loaded: recorded prints and alerts stay after it is gone.
        show_demo_marks=_shows_marks(session, source),
    )
