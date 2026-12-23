"""Linking an attempt to a plate, its copies and a planned run. Every link can be undone."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.imports import service as imports
from filamentry.imports.contracts import ExternalJobHint, MatchCandidate, PlateRequirement
from filamentry.printer import facts
from filamentry.printer.contents import known_plate, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt, Job, Match
from filamentry.spools import service as spools
from filamentry.spools.contracts import AttemptTimes

EXACT_PAYLOAD = "exact_payload"
BY_OWNER = "owner"
NOT_IN_LIBRARY = "not_in_library"


def plate_of(session: Session, plate_id: UUID) -> PlateRequirement:
    plate = known_plate(session, plate_id)

    if plate is None:
        raise NotFoundError("This plate does not exist.")

    return plate


def active_match(session: Session, attempt_id: UUID) -> Match | None:
    return session.scalars(
        select(Match).where(Match.attempt_id == attempt_id, Match.undone_at.is_(None))
    ).one_or_none()


def times_of(attempt: Attempt) -> AttemptTimes:
    return AttemptTimes(
        started_at=attempt.started_at,
        ended_after=attempt.ended_after,
        ended_by=attempt.ended_by,
    )


def candidates(session: Session, attempt: Attempt) -> list[MatchCandidate]:
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    hint = ExternalJobHint(
        label=attempt.label,
        payload_sha256=job.payload_sha256 if job else None,
        duration_s=job.nominal_duration_s if job else attempt.elapsed_s,
    )

    return imports.match_candidates(session, hint)


def link_run(session: Session, attempt: Attempt, planned_run_id: UUID) -> None:
    if attempt.planned_run_id == planned_run_id:
        return

    # A simulated or historical print must never move a real reservation or balance.
    if attempt.simulated or attempt.origin == AttemptOrigin.IMPORTED:
        raise InvalidInputError(
            "A simulated or imported print cannot be a planned print.", code="not_a_real_print"
        )

    holder = session.scalars(
        select(Attempt).where(Attempt.planned_run_id == planned_run_id)
    ).one_or_none()

    if holder is not None:
        raise ConflictError(
            "That planned print already belongs to another attempt.", code="run_already_linked"
        )

    if attempt.planned_run_id is not None:
        unlink_run(session, attempt)

    attempt.planned_run_id = planned_run_id
    session.flush()
    spools.link_run(session, attempt.id, planned_run_id)

    if attempt.state != AttemptState.RUNNING and not attempt.usage_confirmed:
        spools.await_settlement(session, planned_run_id, times_of(attempt))


def unlink_run(session: Session, attempt: Attempt) -> None:
    if attempt.planned_run_id is None:
        return

    spools.unlink_run(session, attempt.id, attempt.planned_run_id)
    attempt.planned_run_id = None
    session.flush()


def _end_active_match(session: Session, attempt: Attempt) -> Match | None:
    match = active_match(session, attempt.id)

    if match is None:
        return None

    match.undone_at = utc_now()
    session.flush()

    return match


def apply_match(
    session: Session,
    actor: Actor,
    attempt: Attempt,
    *,
    plate_id: UUID | None,
    method: str,
    evidence: dict[str, Any] | None = None,
    planned_run_id: UUID | None = None,
    keep_contents: bool = False,
) -> None:
    """``plate_id`` None says that the job is not in the library, which is a valid answer.

    ``keep_contents`` leaves the attempt's own contents alone instead of taking the plate's.
    """
    current = active_match(session, attempt.id)
    previous_plate_id = None if current is None else current.plate_id

    # Confirming the same answer again keeps the contents, the counted results and the run link.
    is_same_answer = (
        current is not None
        and current.plate_id == plate_id
        and (plate_id is not None or current.method == method)
    )

    if current is not None and is_same_answer:
        if planned_run_id is not None:
            link_run(session, attempt, planned_run_id)
        return

    plate = None if plate_id is None else plate_of(session, plate_id)
    # A planned run belongs to the answer it was linked under: a new answer releases it.
    if _end_active_match(session, attempt) is not None and attempt.planned_run_id != planned_run_id:
        unlink_run(session, attempt)

    session.add(
        Match(
            attempt_id=attempt.id,
            plate_id=plate_id,
            method=method,
            evidence=evidence or {},
            confirmed_by="app" if actor == APP else "owner",
        )
    )
    attempt.plate_id = plate_id

    if not keep_contents:
        copies = {}

        # A job outside the library certainly holds nothing from it.
        known = plate is None

        if plate is not None and plate.contents_known:
            copies = {item.revision_id: item.copies for item in plate.contents}
            # An object that nobody linked yet can be another copy of any part.
            known = not plate.unassigned_objects

        replace_contents(session, attempt, copies, known=known)

    if planned_run_id is not None:
        link_run(session, attempt, planned_run_id)

    facts.report_again(session, attempt)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.matched",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary="Marked a print as not in the library."
            if plate is None
            else f"Matched a print to plate {plate.name}.",
            changes={
                "plate_id": {
                    "from": str(previous_plate_id) if previous_plate_id else None,
                    "to": str(plate_id) if plate_id else None,
                }
            },
        ),
    )


def undo_match(session: Session, actor: Actor, attempt: Attempt) -> None:
    """Also releases the planned run, which a print logged by name can have without a match."""
    match = _end_active_match(session, attempt)

    if match is None and attempt.planned_run_id is None:
        return

    previous_plate_id = None if match is None else match.plate_id
    unlink_run(session, attempt)
    attempt.plate_id = None
    replace_contents(session, attempt, {}, known=False)
    facts.report_again(session, attempt)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="attempt.unmatched",
            target_type="attempt",
            target_id=attempt.id,
            target_label=attempt.label,
            summary="Undid the match of a print.",
            changes={
                "plate_id": {
                    "from": str(previous_plate_id) if previous_plate_id else None,
                    "to": None,
                }
            },
        ),
    )


def match_automatically(session: Session, attempt: Attempt) -> None:
    """Only one exact, identical payload is certain enough. Anything else waits for the owner."""
    exact = [candidate for candidate in candidates(session, attempt) if candidate.exact]

    if len(exact) != 1:
        return

    apply_match(
        session,
        APP,
        attempt,
        plate_id=exact[0].plate_id,
        method=EXACT_PAYLOAD,
        evidence={"score": exact[0].score, "reasons": list(exact[0].reasons)},
    )
