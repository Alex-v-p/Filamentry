"""What the library learns about a print: only one whose result the owner knows, or old history."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.signals import Provenance
from filamentry.imports.contracts import PlateRequirement
from filamentry.library import service as library
from filamentry.library.contracts import (
    FitNote,
    FitResult,
    PrintFact,
    PrintOutcome,
    UnknownContentsPrint,
)
from filamentry.printer import last_print
from filamentry.printer.contents import contents_of, known_plate, used_channels
from filamentry.printer.contracts import AttemptOrigin, AttemptState, OwnerResult
from filamentry.printer.models import Attempt, AttemptContentRow, Printer
from filamentry.printer.results import counts_for_library, outcome_of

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


def lock_models(session: Session, attempts: Sequence[Attempt]) -> None:
    """Locks every model these prints can say something about, in one go and in a fixed order.

    Call it after the prints and spools are locked, and before the first verdict or report.
    """
    revision_ids: set[UUID] = set()
    model_ids: set[UUID] = set()

    for attempt in attempts:
        if attempt.logged_model_id is not None:
            model_ids.add(attempt.logged_model_id)
        revision_ids |= {row.revision_id for row in contents_of(session, attempt.id)}
        plate = known_plate(session, attempt.plate_id)

        if plate is not None:
            model_ids.add(plate.model_id)
            # A merge can still take the contents over from the plate.
            revision_ids |= {content.revision_id for content in plate.contents}

    library.lock_models_of_prints(
        session,
        attempt_ids=[attempt.id for attempt in attempts],
        revision_ids=revision_ids,
        model_ids=model_ids,
    )


def _models_with_unknown_contents(
    session: Session, plate: PlateRequirement | None, contents: Sequence[AttemptContentRow]
) -> list[UUID]:
    """The plate's own model first, then every other model with a known part on it.

    What nobody linked can be another part of any of them.
    """
    revisions = library.revision_refs(session, [content.revision_id for content in contents])
    model_ids = sorted({ref.model_id for ref in revisions.values()})

    if plate is None:
        return model_ids

    return [plate.model_id, *(item for item in model_ids if item != plate.model_id)]


def report(session: Session, attempt: Attempt) -> None:
    """Tells the library what is now known, replacing everything said about this attempt."""
    attempt.reported_to_library = True
    session.flush()
    outcome = _OUTCOMES.get(outcome_of(attempt))

    if outcome is None:
        library.record_prints(session, attempt.id, [])
        last_print.follow(session, attempt)
        return

    plate = known_plate(session, attempt.plate_id)
    channels = used_channels(plate) if plate else []
    channel = channels[0] if len(channels) == 1 else None
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    shared = _SharedFacts(
        attempt=attempt,
        outcome=outcome,
        printer_name=printer.display_name if printer else None,
        material=channel.material if channel else None,
        colour_name=channel.colour_name if channel else None,
        total_g=total_grams(attempt),
    )
    contents = contents_of(session, attempt.id)
    unknown_contents = []

    # Without a plate and without a known part there is no model to report it to.
    if not attempt.contents_known:
        unknown_contents = [
            _unknown_contents(shared, model_id)
            for model_id in _models_with_unknown_contents(session, plate, contents)
        ]

    if (
        not contents
        and plate is None
        and attempt.logged_model_id is not None
        and library.model_summaries(session, [attempt.logged_model_id])
    ):
        unknown_contents = [_unknown_contents(shared, attempt.logged_model_id)]

    library.record_prints(
        session,
        attempt.id,
        _facts(shared, contents),
        unknown_contents=unknown_contents,
    )
    last_print.follow(session, attempt)


def report_again(session: Session, attempt: Attempt) -> None:
    """After a match or contents change, but only for a print the library already knows."""
    if attempt.reported_to_library:
        report(session, attempt)


def sync(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    fits_given: Mapping[UUID, str] | None = None,
) -> None:
    """Reports the print when its result counts, and takes back everything about it when not.

    ``fits_given``: the verdicts that it had given, when they are gone from its pieces by now.
    """
    if counts_for_library(attempt):
        report(session, attempt)
    else:
        # A patch can leave fit evidence on a print whose piece counts were cleared.
        keep_fit = attempt.owner_result == OwnerResult.UNKNOWN and bool(
            fits_given_by(session, attempt)
        )
        take_back(session, actor, attempt, fits_given, keep_fit=keep_fit)


def take_back(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    fits_given: Mapping[UUID, str] | None = None,
    *,
    keep_fit: bool = False,
) -> None:
    """The print stops counting: its prints, its pieces and the fits it gave."""
    if attempt.reported_to_library:
        attempt.reported_to_library = False
        library.record_prints(session, attempt.id, [])

    last_print.forget(session, attempt)
    if not keep_fit:
        take_back_fits(session, actor, attempt, fits_given)


def fits_given_by(session: Session, attempt: Attempt) -> dict[UUID, str]:
    return {
        row.revision_id: row.fit
        for row in contents_of(session, attempt.id)
        if row.fit is not None and row.fit_before is not None
    }


def take_back_fits(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    fits_given: Mapping[UUID, str] | None = None,
) -> None:
    """Gives each revision the fit it had before this print said something about it.

    Not when the owner said something else since: then this print's verdict isn't the one that
    counts any more.
    """
    rows = [row for row in contents_of(session, attempt.id) if row.fit_before is not None]
    refs = library.revision_refs(session, [row.revision_id for row in rows]) if rows else {}
    given = fits_given_by(session, attempt) if fits_given is None else fits_given
    today = utc_now().astimezone(local_timezone()).date()

    for row in rows:
        ref = refs.get(row.revision_id)

        if ref is not None and row.fit_before is not None and ref.fit == given.get(row.revision_id):
            library.record_fit(
                session,
                actor,
                FitNote(
                    row.revision_id,
                    FitResult(row.fit_before),
                    note=None,
                    noted_on=today,
                    attempt_id=attempt.id,
                ),
                record_event=False,
            )

        row.fit_before = None


def give_fits_again(session: Session, actor: Actor, attempt: Attempt) -> None:
    """After an undo: the verdicts that this print had given count again."""
    today = utc_now().astimezone(local_timezone()).date()

    for row in contents_of(session, attempt.id):
        if row.fit is None or row.fit_before is None:
            continue

        library.record_fit(
            session,
            actor,
            FitNote(
                row.revision_id,
                FitResult(row.fit),
                note=None,
                noted_on=today,
                attempt_id=attempt.id,
            ),
            record_event=False,
        )
