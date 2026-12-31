"""Whether a print is a demo print or the owner's own. Decided once, when its record is made.

D0, "What is demo": a print of the recording is a demo print. One logged by hand is only when it is
of a sample model while the recorded demo is the source. ``Attempt.simulated`` keeps the answer for
good; its spools, alerts, pictures and what the library hears all follow that.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.printer.models import Attempt


def is_sample_model(session: Session, model_id: UUID) -> bool:
    return any(model.is_demo for model in library.model_summaries(session, [model_id]))


def is_demo_when_logged(session: Session, model_id: UUID | None) -> bool:
    """``model_id`` None: a print that only has a name is the owner's own."""
    return model_id is not None and _is_sample_now(session, model_id)


def is_of_other_kind(session: Session, attempt: Attempt, model_id: UUID) -> bool:
    if attempt.simulated:
        return not is_sample_model(session, model_id)

    # With an own printer a sample model is printed for real, and that print is the owner's.
    return _is_sample_now(session, model_id)


def refuse_other_kind(session: Session, attempt: Attempt, model_id: UUID) -> None:
    """A demo print says nothing about a model of the owner, and never the other way round."""
    if is_of_other_kind(session, attempt, model_id):
        raise ConflictError(
            "This is a demo print. It can only be of a sample model."
            if attempt.simulated
            else "Sample plates can't be chosen, this print is your own.",
            code="other_kind",
        )


def _is_sample_now(session: Session, model_id: UUID) -> bool:
    return are_samples_demo_now(session) and is_sample_model(session, model_id)


def are_samples_demo_now(session: Session) -> bool:
    """With an own printer as the source a sample model is printed for real."""
    return alerts.printer_source(session) is PrinterSource.DEMO
