"""What the library learns about a print. Only confirmed or imported prints are reported."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.library.contracts import PrintFact, PrintOutcome, UnknownContentsPrint
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, AttemptContentRow, Printer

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


@dataclass(frozen=True)
class _SharedFacts:
    """What is the same for everything that was on the plate."""

    attempt: Attempt
    outcome: PrintOutcome
    printer_name: str | None
    material: str | None
    colour_name: str | None
    total_g: Decimal | None


def _unknown_contents(shared: _SharedFacts, model_id: UUID) -> UnknownContentsPrint:
    attempt = shared.attempt

    return UnknownContentsPrint(
        attempt_id=attempt.id,
        model_id=model_id,
        outcome=shared.outcome,
        finished_at=attempt.ended_by,
        printer_name=shared.printer_name,
        material=shared.material,
        colour_name=shared.colour_name,
        plate_grams=shared.total_g,
        duration_s=attempt.elapsed_s,
        notes=attempt.notes,
        simulated=attempt.simulated,
    )


def _facts(shared: _SharedFacts, contents: Sequence[AttemptContentRow]) -> list[PrintFact]:
    attempt = shared.attempt
    total = shared.total_g
    provenances = {line["provenance"] for line in attempt.usage_lines}
    # A shared plate has one total: how it splits over the parts is not known.
    has_only_a_total = len(contents) > 1 or not attempt.contents_known
    provenance = None

    if not has_only_a_total and total is not None and len(provenances) == 1:
        provenance = Provenance(provenances.pop())

    return [
        PrintFact(
            attempt_id=attempt.id,
            revision_id=content.revision_id,
            outcome=shared.outcome,
            copies=content.copies,
            copies_good=content.good,
            copies_failed=content.failed,
            finished_at=attempt.ended_by,
            printer_name=shared.printer_name,
            material=shared.material,
            colour_name=shared.colour_name,
            grams=None if has_only_a_total else total,
            grams_provenance=provenance,
            plate_grams=total if has_only_a_total else None,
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
    outcome = _OUTCOMES.get(AttemptState(attempt.state))

    if outcome is None:
        library.record_prints(session, attempt.id, [])
        return

    plate = known_plate(session, attempt.plate_id)
    channel = plate.channels[0] if plate and len(plate.channels) == 1 else None
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    shared = _SharedFacts(
        attempt=attempt,
        outcome=outcome,
        printer_name=printer.display_name if printer else None,
        material=channel.material if channel else None,
        colour_name=channel.colour_name if channel else None,
        total_g=total_grams(attempt),
    )
    unknown_contents = None

    # Without a plate nobody knows which model it was, so there is nothing to report it to.
    if plate is not None and not attempt.contents_known:
        unknown_contents = _unknown_contents(shared, plate.model_id)

    library.record_prints(
        session,
        attempt.id,
        _facts(shared, contents_of(session, attempt.id)),
        unknown_contents=unknown_contents,
    )


def report_again(session: Session, attempt: Attempt) -> None:
    """After a match or contents change, but only for a print the library already knows."""
    if attempt.reported_to_library:
        report(session, attempt)


def take_back(session: Session, attempt: Attempt) -> None:
    if attempt.reported_to_library:
        attempt.reported_to_library = False
        library.record_prints(session, attempt.id, [])
