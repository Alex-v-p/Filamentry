"""Confirming what a print used and how it turned out. Only the owner's confirmation counts.

Grams are suggested from the plate's estimate, never from progress, and stay unknown until the
owner enters or accepts them.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult
from filamentry.printer import alerting, facts, history, matching, signals
from filamentry.printer.answers import answers_of
from filamentry.printer.completion_history import (
    Confirmed,
    record_confirmed,
    words_for_ledger,
)
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.history_subject import subject_of
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import PrintChanges, SettledLine, Settlement, UsageLine


@dataclass(frozen=True)
class ContentResult:
    revision_id: UUID
    good: int | None
    failed: int | None
    fit: FitResult | None = None


@dataclass(frozen=True)
class Confirmation:
    """``lines`` None leaves the usage for later; everything else can be saved without it.

    Confirming again: the same lines change nothing, other lines need ``corrects``. The outcome,
    the counts and the notes can always be changed.
    """

    outcome: AttemptState | None = None
    lines: tuple[UsageLine, ...] | None = None
    contents: tuple[ContentResult, ...] = ()
    notes: str | None = None
    elapsed_s: int | None = None
    # The number of the settlement being corrected.
    corrects: int | None = None


def to_confirm() -> Select[Attempt]:
    """Ended prints whose usage is missing or only partly known."""
    return select(Attempt).where(
        Attempt.merged_into_id.is_(None),
        Attempt.origin != AttemptOrigin.IMPORTED,
        Attempt.state != AttemptState.RUNNING,
        or_(Attempt.usage_confirmed.is_(False), Attempt.settlement_complete.is_(False)),
    )


def proposed_copies(state: str, copies: int) -> tuple[int | None, int | None]:
    """Good and failed copies to pre-fill. Nothing is stored until the owner confirms."""
    if state == AttemptState.SUCCEEDED:
        return copies, 0

    if state in (AttemptState.FAILED, AttemptState.CANCELLED):
        return 0, copies

    return None, None


def _stored_line(line: SettledLine) -> dict[str, Any]:
    return {
        "spool_id": str(line.spool_id) if line.spool_id else None,
        "channel": line.channel,
        "grams": None if line.grams is None else format_decimal(line.grams),
        "provenance": line.provenance,
        "after_weigh_in_g": None
        if line.after_weigh_in_g is None
        else format_decimal(line.after_weigh_in_g),
    }


def _end_by_owner(session: Session, attempt: Attempt, outcome: AttemptState) -> None:
    if attempt.state == AttemptState.RUNNING:
        now: datetime = utc_now()
        job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None

        if job is not None and attempt.printer_id is not None:
            now = signals.printer_now(session.get_one(Printer, attempt.printer_id))

        attempt.ended_after = job.last_seen_at if job else None
        attempt.ended_by = now
        # When the owner says so is not when it ended: elapsed stays unknown unless entered.
        attempt.closed_by_owner = True

    attempt.state = outcome


def _apply_contents(
    session: Session, attempt: Attempt, results: tuple[ContentResult, ...]
) -> list[FitNote]:
    """Stores the counts. Returns the verdicts that are news to the library."""
    news = []
    today = utc_now().astimezone(local_timezone()).date()
    rows = {row.revision_id: row for row in contents_of(session, attempt.id)}

    if len({result.revision_id for result in results}) != len(results):
        raise InvalidInputError("The same part is listed twice.", code="duplicate_part")

    for result in results:
        row = rows.get(result.revision_id)

        if row is None:
            raise InvalidInputError("That part was not on this plate.")

        if (result.good or 0) + (result.failed or 0) > row.copies:
            raise InvalidInputError("Good and failed copies are more than the plate held.")

        row.good = result.good
        row.failed = result.failed

        # A form that is saved again repeats its verdict: only a new one is news to the library,
        # where the owner may have said something else since.
        is_new_verdict = result.fit is not None and result.fit != (row.fit or FitResult.UNTESTED)

        if result.fit is not None:
            row.fit = result.fit

        # A simulated print proves nothing about a real part.
        if result.fit is not None and is_new_verdict and not attempt.simulated:
            news.append(
                FitNote(
                    row.revision_id, result.fit, note=None, noted_on=today, attempt_id=attempt.id
                )
            )

    session.flush()

    return news


def _check_origins(session: Session, attempt: Attempt, lines: tuple[UsageLine, ...]) -> None:
    """The owner typed the grams, weighed them or took over the plate's estimate."""
    plate = known_plate(session, attempt.plate_id)
    allowed = {Provenance.MANUAL, Provenance.MEASURED}

    if plate is not None and plate.estimate_provenance is not None:
        allowed.add(plate.estimate_provenance)

    # A confirmed amount keeps its origin, also when the plate got another estimate since.
    allowed |= {Provenance(line["provenance"]) for line in attempt.usage_lines}

    if not attempt.simulated:
        allowed.discard(Provenance.SIMULATED)

    if any(line.provenance not in allowed for line in lines):
        raise InvalidInputError(
            "Say whether the grams were typed in, weighed or taken from the plate's estimate.",
            code="origin_not_allowed",
        )


def _settle(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    request_key: str,
    also: PrintChanges,
    *,
    record_event: bool,
) -> bool:
    """Returns False when the ledger already had this usage."""
    if attempt.origin == AttemptOrigin.IMPORTED:
        raise InvalidInputError("Imported history never changes a spool.")

    lines = form.lines or ()
    _check_origins(session, attempt, lines)
    result = spools.settle_attempt(
        session,
        actor,
        Settlement(
            attempt_id=attempt.id,
            planned_run_id=attempt.planned_run_id,
            times=matching.times_of(attempt),
            lines=lines,
            request_key=f"{attempt.id}:{request_key}",
            corrects=form.corrects,
            simulated=attempt.simulated,
            label=attempt.label,
            also=also,
            record_event=record_event,
        ),
    )

    # Copied from the ledger, never from the form, so the two cannot say different things.
    attempt.usage_confirmed = True
    attempt.settlement_complete = result.complete
    attempt.settlement_number = result.number
    attempt.usage_lines = [_stored_line(line) for line in result.lines]

    return result.changed


def _says_how_it_went(form: Confirmation) -> bool:
    """A note or a duration alone does not, and neither does a part listed without an answer."""
    counted = any(
        answer is not None
        for result in form.contents
        for answer in (result.good, result.failed, result.fit)
    )

    return form.outcome is not None or form.lines is not None or counted


def confirm(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    form: Confirmation,
    request_key: str,
    *,
    record_event: bool = True,
) -> Confirmed:
    """Saves outcome, copies and usage in one transaction, spools and library included.

    The caller holds the attempt's row lock; spools are locked next and models last, as everywhere
    in this module, so two requests never wait for each other in a circle. Confirming the same
    again changes nothing.

    ``record_event`` False: the caller writes one entry about several prints, from what this
    returns.
    """
    before = answers_of(session, attempt)
    ends_undo: dict[str, str] = {}

    if form.outcome is not None:
        if form.outcome in (AttemptState.RUNNING, AttemptState.ENDED_UNKNOWN):
            raise InvalidInputError("Say whether it finished, failed or was cancelled.")

        _end_by_owner(session, attempt, form.outcome)

    if attempt.state == AttemptState.RUNNING:
        raise ConflictError("This print is still running.", code="still_running")

    # Its alerts are handled by a result, not by a note: also what the printer reported stays open
    # until the owner says how it went.
    if _says_how_it_went(form):
        ends_undo |= history.changed(*alerting.print_result_noted(session, actor, attempt))

    if form.notes is not None:
        # Only spaces is no note.
        attempt.notes = form.notes if form.notes.strip() else None

    if form.elapsed_s is not None:
        attempt.elapsed_s = form.elapsed_s

    new_verdicts = _apply_contents(session, attempt, form.contents)
    after = answers_of(session, attempt)
    usage_changed = False

    # Worked out before settling, whose entry needs it too: spools are locked before models.
    for fit_note in new_verdicts:
        ends_undo |= library.values_changed_by_fit(session, fit_note)

    if form.lines is not None:
        subject = subject_of(session, attempt)
        also = words_for_ledger(actor, attempt, subject, before, after, ends_undo)
        usage_changed = _settle(
            session, actor, attempt, form, request_key, also, record_event=record_event
        )
    elif attempt.planned_run_id is not None and not attempt.usage_confirmed:
        spools.await_settlement(session, attempt.planned_run_id, matching.times_of(attempt))

    session.flush()

    # The first answer is news, also when it agrees with what the printer reported.
    says_how_it_went = _says_how_it_went(form)
    is_first_result = says_how_it_went and history.last_result(session, attempt.id) is None
    has_news = before != after or usage_changed or is_first_result
    confirmed = Confirmed(before, after, says_how_it_went, ends_undo)

    if not has_news and attempt.reported_to_library:
        return confirmed

    attempt.updated_at = utc_now()
    facts.lock_models(session, [attempt])

    # The entry of the print says it.
    for fit_note in new_verdicts:
        library.record_fit(session, actor, fit_note, record_event=False)

    facts.report(session, attempt)

    # One act of the owner is one entry of this print, and the ledger already wrote it with
    # everything else that changed (``PrintChanges``).
    if record_event and has_news and not usage_changed:
        record_confirmed(session, actor, attempt, confirmed)

    return confirmed
