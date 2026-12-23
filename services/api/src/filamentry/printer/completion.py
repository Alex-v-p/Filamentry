"""Confirming what a print used and how it turned out. Only the owner's confirmation counts.

Grams are suggested from the plate's estimate, never from progress, and stay unknown until the
owner enters or accepts them.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError, DomainError, InvalidInputError
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.library import service as library
from filamentry.library.contracts import FitNote, FitResult
from filamentry.printer import facts, matching, signals
from filamentry.printer.contents import contents_of, known_plate
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools import service as spools
from filamentry.spools.contracts import Settlement, SlotKind, UsageLine


@dataclass(frozen=True)
class SuggestedLine:
    """``suggested_g`` is filled only for a finished print; a failed one used an unknown part."""

    channel: int
    spool_id: UUID | None
    estimate_g: Decimal | None
    suggested_g: Decimal | None
    provenance: Provenance | None
    # The plate changed since it was sliced: the grams may no longer be right.
    estimate_stale: bool


@dataclass(frozen=True)
class ContentResult:
    revision_id: UUID
    good: int | None
    failed: int | None
    fit: FitResult | None = None


@dataclass(frozen=True)
class Confirmation:
    """``lines`` None leaves the usage for later; everything else can be saved without it."""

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


def suggestion(session: Session, attempt: Attempt) -> list[SuggestedLine]:
    """One line per channel of the plate, with the spool that was in that slot at the time."""
    plate = known_plate(session, attempt.plate_id)

    if plate is None:
        return []

    loaded: dict[int, UUID | None] = {}
    at = attempt.started_at or attempt.ended_by

    if attempt.printer_id is not None and at is not None:
        loaded = {
            slot.channel: slot.spool_id
            for slot in spools.slots_at(session, attempt.printer_id, at)
            if slot.slot_kind is SlotKind.FEEDER and slot.channel is not None
        }

    succeeded = attempt.state == AttemptState.SUCCEEDED

    return [
        SuggestedLine(
            channel=requirement.channel,
            spool_id=loaded.get(requirement.channel),
            estimate_g=requirement.grams,
            suggested_g=requirement.grams if succeeded else None,
            provenance=plate.estimate_provenance,
            estimate_stale=plate.estimate_stale,
        )
        for requirement in plate.channels
    ]


def proposed_copies(state: str, copies: int) -> tuple[int | None, int | None]:
    """Good and failed copies to pre-fill. Nothing is stored until the owner confirms."""
    if state == AttemptState.SUCCEEDED:
        return copies, 0

    if state in (AttemptState.FAILED, AttemptState.CANCELLED):
        return 0, copies

    return None, None


def _stored_line(line: UsageLine) -> dict[str, Any]:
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


def _record_fit(
    session: Session, actor: Actor, attempt: Attempt, revision_id: UUID, verdict: FitResult
) -> None:
    today = utc_now().astimezone(local_timezone()).date()
    library.record_fit(
        session,
        actor,
        FitNote(revision_id, verdict, note=None, noted_on=today, attempt_id=attempt.id),
    )


def _apply_contents(
    session: Session, actor: Actor, attempt: Attempt, results: tuple[ContentResult, ...]
) -> None:
    rows = {row.revision_id: row for row in contents_of(session, attempt.id)}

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
            _record_fit(session, actor, attempt, row.revision_id, result.fit)

    session.flush()


def confirm(
    session: Session, actor: Actor, attempt: Attempt, form: Confirmation, request_key: str
) -> None:
    """Saves outcome, copies and usage in one transaction, spools and library included."""
    before = attempt.state

    if form.outcome is not None:
        if form.outcome in (AttemptState.RUNNING, AttemptState.ENDED_UNKNOWN):
            raise InvalidInputError("Say whether it finished, failed or was cancelled.")

        _end_by_owner(session, attempt, form.outcome)

    if attempt.state == AttemptState.RUNNING:
        raise ConflictError("This print is still running.", code="still_running")

    if form.notes is not None:
        attempt.notes = form.notes

    if form.elapsed_s is not None:
        attempt.elapsed_s = form.elapsed_s

    _apply_contents(session, actor, attempt, form.contents)
    attempt.updated_at = utc_now()
    session.flush()
    settles = bool(form.lines)

    if settles:
        if attempt.origin == AttemptOrigin.IMPORTED:
            raise InvalidInputError("Imported history never changes a spool.")

        assert form.lines is not None  # noqa: S101 - narrowed by settles
        result = spools.settle_attempt(
            session,
            actor,
            Settlement(
                attempt_id=attempt.id,
                planned_run_id=attempt.planned_run_id,
                times=matching.times_of(attempt),
                lines=form.lines,
                request_key=f"{attempt.id}:{request_key}",
                corrects=form.corrects,
                simulated=attempt.simulated,
            ),
        )
        attempt.usage_confirmed = True
        attempt.settlement_complete = result.complete
        attempt.settlement_number = result.number
        attempt.usage_lines = [_stored_line(line) for line in form.lines]
    elif attempt.planned_run_id is not None and not attempt.usage_confirmed:
        spools.await_settlement(session, attempt.planned_run_id, matching.times_of(attempt))

    session.flush()
    facts.report(session, attempt)
    total = facts.total_grams(attempt)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.settled" if settles else "attempt.updated",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary="Confirmed the filament a print used."
            if settles
            else "Updated how a print turned out.",
            changes={
                "state": {"from": before, "to": attempt.state},
                "grams": {"to": None if total is None else format_decimal(total)},
            },
        ),
    )


def accept_estimates(
    session: Session, actor: Actor, request_key: str
) -> tuple[list[UUID], list[tuple[UUID, str]]]:
    """Confirms every finished print whose estimate is complete. Others stay on the list."""
    accepted: list[UUID] = []
    skipped: list[tuple[UUID, str]] = []
    waiting = session.scalars(
        to_confirm()
        .where(Attempt.usage_confirmed.is_(False))
        .order_by(Attempt.ended_by, Attempt.id)
        .with_for_update()
    ).all()

    for attempt in waiting:
        if attempt.state != AttemptState.SUCCEEDED:
            skipped.append((attempt.id, "needs_your_input"))
            continue

        lines = suggestion(session, attempt)

        # Grams of unknown origin are never settled: the app would have to invent one.
        if not lines or any(
            x.spool_id is None or x.suggested_g is None or x.provenance is None for x in lines
        ):
            skipped.append((attempt.id, "estimate_incomplete"))
            continue

        if any(line.estimate_stale for line in lines):
            skipped.append((attempt.id, "estimate_outdated"))
            continue

        form = Confirmation(
            lines=tuple(
                UsageLine(
                    spool_id=line.spool_id,
                    channel=line.channel,
                    grams=line.suggested_g,
                    provenance=line.provenance,
                )
                for line in lines
                # Already true for every line, checked above; this tells the type checker.
                if line.provenance is not None
            ),
            contents=tuple(
                ContentResult(row.revision_id, *proposed_copies(attempt.state, row.copies))
                for row in contents_of(session, attempt.id)
                # A part the owner already counted keeps that answer.
                if row.good is None and row.failed is None
            ),
        )

        try:
            # One print that needs the owner's answer must not undo the others.
            with session.begin_nested():
                confirm(session, actor, attempt, form, request_key)
        except DomainError as error:
            skipped.append((attempt.id, error.code))
            continue

        accepted.append(attempt.id)

    return accepted, skipped
