"""Which models a print is about. The printer knows plates and revisions, never models."""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.library import service as library
from filamentry.library.contracts import UnconfirmedPrint
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, UnsettledPrint


def models_of_prints(session: Session, prints: Sequence[UnsettledPrint]) -> dict[UUID, set[UUID]]:
    """Per print the model of its plate and those of every part that is known to be on it."""
    plate_ids = [one.plate_id for one in prints if one.plate_id is not None]
    revision_ids = {revision_id for one in prints for revision_id in one.revision_ids}
    of_plates = imports.models_of_plates(session, plate_ids) if plate_ids else {}
    refs = library.revision_refs(session, sorted(revision_ids)) if revision_ids else {}

    return {
        one.attempt_id: {
            *(of_plates[plate] for plate in [one.plate_id] if plate in of_plates),
            *(refs[revision].model_id for revision in one.revision_ids if revision in refs),
        }
        for one in prints
    }


def running_prints(session: Session) -> list[UnsettledPrint]:
    """Also those of which the status is not known for a moment."""
    return [one for one in printer.unsettled_prints(session) if one.end is not PrintEnd.ENDED]


def printing_now(session: Session, model_ids: Collection[UUID]) -> set[UUID]:
    """The models of which a print runs."""
    models = models_of_prints(session, running_prints(session))

    return set().union(*models.values()) & set(model_ids)


def unconfirmed_prints(session: Session) -> tuple[UnconfirmedPrint, ...]:
    """The ended prints that wait for a result, once per model. The library wasn't told yet."""
    waiting = [
        one
        for one in printer.unsettled_prints(session)
        if one.end is PrintEnd.ENDED and not one.usage_confirmed
    ]
    models = models_of_prints(session, waiting)

    return tuple(
        UnconfirmedPrint(
            attempt_id=one.attempt_id,
            model_id=model_id,
            ended_at=one.ended_by or one.seen_running_until,
            printer_name=one.printer_name,
            is_demo=one.is_demo,
        )
        for one in waiting
        for model_id in sorted(models[one.attempt_id])
    )
