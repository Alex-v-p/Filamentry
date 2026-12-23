"""Usage suggested from the plate's estimate, and accepting it for many prints at once."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import DomainError
from filamentry.core.signals import Provenance
from filamentry.printer import facts, history
from filamentry.printer.completion import (
    Confirmation,
    ContentResult,
    confirm,
    proposed_copies,
    to_confirm,
)
from filamentry.printer.contents import contents_of, known_plate, used_channels
from filamentry.printer.contracts import AttemptState
from filamentry.printer.estimates_history import AcceptedEstimate, record_accepted
from filamentry.printer.history_reservations import ReservedFilament
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotKind, UsageLine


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


def suggestion(session: Session, attempt: Attempt) -> list[SuggestedLine]:
    """One line per filament the plate uses, with the spool that was in that slot at the time."""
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
        for requirement in used_channels(plate)
    ]


def _accepted_form(session: Session, attempt: Attempt) -> Confirmation | str:
    """The estimate as the owner's answer, or the reason why the owner has to answer."""
    if attempt.state != AttemptState.SUCCEEDED:
        return "needs_your_input"

    lines = []
    suggested = suggestion(session, attempt)

    for line in suggested:
        # Grams of unknown origin are never settled: the app would have to invent one.
        if line.spool_id is None or line.suggested_g is None or line.provenance is None:
            return "estimate_incomplete"

        lines.append(
            UsageLine(
                spool_id=line.spool_id,
                channel=line.channel,
                grams=line.suggested_g,
                provenance=line.provenance,
            )
        )

    if not lines:
        return "estimate_incomplete"

    if any(line.estimate_stale for line in suggested):
        return "estimate_outdated"

    return Confirmation(
        lines=tuple(lines),
        contents=tuple(
            ContentResult(row.revision_id, *proposed_copies(attempt.state, row.copies))
            for row in contents_of(session, attempt.id)
            # A part the owner already counted keeps that answer.
            if row.good is None and row.failed is None
        ),
    )


def _end_order(attempt: Attempt) -> tuple[bool, datetime, UUID]:
    """In the order the prints ended; those without a known end come last."""
    return attempt.ended_by is None, attempt.ended_by or attempt.created_at, attempt.id


def accept_estimates(
    session: Session, actor: Actor, request_key: str
) -> tuple[list[UUID], list[tuple[UUID, str]]]:
    """Confirms every finished print whose estimate is complete. Others stay on the list.

    This is one act of the owner, so all prints that were saved share one entry.
    """
    accepted: list[AcceptedEstimate] = []
    skipped: list[tuple[UUID, str]] = []
    forms: list[tuple[Attempt, Confirmation]] = []
    # Prints, then spools, then models, each in ID order: see ``completion.confirm``.
    waiting = session.scalars(
        to_confirm()
        .where(Attempt.usage_confirmed.is_(False))
        .order_by(Attempt.id)
        .with_for_update()
    ).all()

    for attempt in sorted(waiting, key=_end_order):
        form = _accepted_form(session, attempt)

        if isinstance(form, str):
            skipped.append((attempt.id, form))
        else:
            forms.append((attempt, form))

    spools.lock_for_settlements(
        session,
        [attempt.planned_run_id for attempt, _ in forms if attempt.planned_run_id is not None],
        [
            line.spool_id
            for _, form in forms
            for line in form.lines or ()
            if line.spool_id is not None
        ],
    )
    facts.lock_models(session, [attempt for attempt, _ in forms])

    for attempt, form in forms:
        reserved = history.reserved_for(session, attempt.planned_run_id)

        try:
            # One print that needs the owner's answer must not undo the others.
            with session.begin_nested():
                confirmed = confirm(session, actor, attempt, form, request_key, record_event=False)
        except DomainError as error:
            skipped.append((attempt.id, error.code))
            continue

        unused = _no_longer_reserved(session, attempt, reserved)
        accepted.append(AcceptedEstimate(attempt, confirmed, unused))

    record_accepted(session, actor, accepted)

    return [one.attempt.id for one in accepted], skipped


def _no_longer_reserved(
    session: Session, attempt: Attempt, before: Sequence[ReservedFilament]
) -> list[ReservedFilament]:
    """What became free on spools that the print didn't use."""
    used = {spool.id for spool in history.used_spools(session, attempt)}
    still_reserved = {one.spool.id for one in history.reserved_for(session, attempt.planned_run_id)}

    return [one for one in before if one.spool.id not in used | still_reserved]
