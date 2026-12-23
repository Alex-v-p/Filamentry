"""What the library learns about a print. Only confirmed or imported prints are reported."""

from decimal import Decimal

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.library.contracts import PrintFact, PrintOutcome
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, Printer

_OUTCOMES = {
    AttemptState.SUCCEEDED: PrintOutcome.SUCCESS,
    AttemptState.FAILED: PrintOutcome.FAILED,
    AttemptState.CANCELLED: PrintOutcome.CANCELLED,
    AttemptState.ENDED_UNKNOWN: PrintOutcome.UNKNOWN,
}


def total_grams(attempt: Attempt) -> Decimal | None:
    if attempt.origin == AttemptOrigin.IMPORTED:
        return attempt.history_grams

    grams = [line["grams"] for line in attempt.usage_lines]

    if not grams or any(value is None for value in grams):
        return None

    return sum((Decimal(value) for value in grams), Decimal(0))


def _facts(session: Session, attempt: Attempt) -> list[PrintFact]:
    outcome = _OUTCOMES.get(AttemptState(attempt.state))
    contents = contents_of(session, attempt.id)

    if outcome is None or not contents:
        return []

    plate = known_plate(session, attempt.plate_id)
    channel = plate.channels[0] if plate and len(plate.channels) == 1 else None
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    total = total_grams(attempt)
    provenances = {line["provenance"] for line in attempt.usage_lines}
    # A shared plate has one total: how it splits over the parts is not known.
    shared = len(contents) > 1
    provenance = None

    if not shared and total is not None and len(provenances) == 1:
        provenance = Provenance(provenances.pop())

    return [
        PrintFact(
            attempt_id=attempt.id,
            revision_id=content.revision_id,
            outcome=outcome,
            copies=content.copies,
            copies_good=content.good,
            copies_failed=content.failed,
            finished_at=attempt.ended_by,
            printer_name=printer.display_name if printer else None,
            material=channel.material if channel else None,
            colour_name=channel.colour_name if channel else None,
            grams=None if shared else total,
            grams_provenance=provenance,
            plate_grams=total if shared else None,
            duration_s=attempt.elapsed_s,
            notes=attempt.notes,
            simulated=attempt.simulated,
        )
        for content in contents
    ]


def report(session: Session, attempt: Attempt) -> None:
    """Tells the library what is now known, replacing everything said about this attempt."""
    attempt.reported_to_library = True
    session.flush()
    library.record_prints(session, attempt.id, _facts(session, attempt))


def report_again(session: Session, attempt: Attempt) -> None:
    """After a match or contents change, but only for a print the library already knows."""
    if attempt.reported_to_library:
        report(session, attempt)


def take_back(session: Session, attempt: Attempt) -> None:
    if attempt.reported_to_library:
        attempt.reported_to_library = False
        library.record_prints(session, attempt.id, [])
