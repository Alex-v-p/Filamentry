"""Whether a running print is checked now, else why not; and the moments when that changed.

``coverage_rules`` tells the reasons in the bar from these moments.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.ai import detection_print, service
from filamentry.ai.contracts import AiState, DetectionSource, Feature, MissReason, ProviderKind
from filamentry.ai.coverage_rules import look_due_at
from filamentry.ai.detection_print import PrintFacts
from filamentry.ai.models import DetectionChange, DetectionSample, DetectionSwitch
from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.printer import service as printer


def is_on(session: Session, source: DetectionSource) -> bool:
    row = session.get(DetectionSwitch, source)

    # The findings of the recording come with it, so only the owner turns it off.
    return source is DetectionSource.DEMO if row is None else row.is_on


def stopped_by(session: Session, facts: PrintFacts) -> MissReason | None:
    """None: this print is being checked. The switch goes before every other reason."""
    if not is_on(session, facts.source):
        return MissReason.DETECTION_OFF

    if facts.is_demo:
        return None

    if facts.is_unwatched_now:
        return MissReason.WATCHING_PAUSED

    return model_stopped_by(session)


def model_stopped_by(session: Session) -> MissReason | None:
    """Why the owner's model can't look at pictures. That it doesn't answer isn't known here."""
    status = service.status(session)

    if status.state is AiState.SWITCHED_OFF:
        return MissReason.AI_OFF

    if status.provider_kind == ProviderKind.FAKE:
        return MissReason.SAMPLE_AI_ONLY

    # "Without the picture step camera detection stops" (D8): it would say "nothing seen" of
    # pictures that the model may never have seen.
    can_read = status.vision_model and not service.failed_step(session, Feature.DETECTION)

    return None if can_read else MissReason.NO_PICTURE_MODEL


def note_running_prints(session: Session, source: DetectionSource) -> None:
    for attempt in printer.active_attempts(session):
        if detection_print.source_of(simulated=attempt.simulated) is not source:
            continue

        facts = detection_print.facts_of(session, attempt.attempt_id)

        if facts is not None:
            note(session, facts)


def note(session: Session, facts: PrintFacts) -> MissReason | None:
    """Writes down a change since the last time, and returns what stops checking now.

    The first row of a print says how it was when it began.
    """
    reason = stopped_by(session, facts)
    known = changes_of(session, [facts.attempt_id])

    if known and known[-1].stopped_by == reason:
        return reason

    # Two changes at one moment of a recording: the last one counts.
    session.execute(
        insert(DetectionChange)
        .values(
            id=new_id(),
            attempt_id=facts.attempt_id,
            at=_changed_at(session, facts, known, reason),
            stopped_by=reason,
            created_at=utc_now(),
        )
        .on_conflict_do_update(
            index_elements=[DetectionChange.attempt_id, DetectionChange.at],
            set_={"stopped_by": reason},
        )
        .execution_options(populate_existing=True)
    )

    return reason


def _changed_at(
    session: Session,
    facts: PrintFacts,
    known: list[DetectionChange],
    reason: MissReason | None,
) -> datetime:
    """Now; or a moment earlier, when a look came due since the last round.

    Nobody takes that look any more, and it is missed for this reason too.
    """
    if facts.is_demo or reason is None:
        return facts.now

    due_at = look_due_at(facts.started_at or facts.first_status_at, facts.now)

    if due_at is None or (known and due_at <= known[-1].at):
        return facts.now

    is_noted = session.scalar(
        select(DetectionSample.id).where(
            DetectionSample.attempt_id == facts.attempt_id, DetectionSample.sampled_at >= due_at
        )
    )

    return due_at if is_noted is None else facts.now


def changes_of(session: Session, record_ids: list[UUID]) -> list[DetectionChange]:
    return list(
        session.scalars(
            select(DetectionChange)
            .where(DetectionChange.attempt_id.in_(record_ids))
            .order_by(DetectionChange.at)
            .execution_options(populate_existing=True)
        )
    )


def checking_since(changes: list[DetectionChange]) -> datetime | None:
    """When checking went on after it had stopped. None: it was on from the first round."""
    return changes[-1].at if len(changes) > 1 else None
