"""The history entry about a problem that the camera detector found."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    ActivityEvent,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
)
from filamentry.ai import history, history_text
from filamentry.ai.contracts import DetectionKind
from filamentry.ai.models import DetectionSample
from filamentry.library import service as library
from filamentry.printer.contracts import ActiveAttempt

_TITLES = {
    "loose_strands": "Possible loose strands",
    "lifted_corner": "Possible lifted corner",
    "part_moved": "Possible part off the bed",
}


def alert_title(kind: str, sample: DetectionSample) -> str:
    """What the alert is called after this picture."""
    return f"{_TITLES[kind]} (sample AI)" if sample.sample_output else _TITLES[kind]


def about(session: Session, attempt: ActiveAttempt) -> tuple[LinkedItem, ...]:
    """The print, and the models on its plate as far as they are known."""
    revisions = library.revision_refs(session, [one.revision_id for one in attempt.contents])
    models = {ref.model_id: ref.model_name for ref in revisions.values()}

    return (
        LinkedItem("attempt", attempt.attempt_id, attempt.label or None),
        *(LinkedItem("model", model_id, name) for model_id, name in models.items()),
    )


def problem_found(
    session: Session,
    attempt: ActiveAttempt,
    kind: DetectionKind,
    evidence: list[DetectionSample],
    *,
    incident_id: UUID,
    about: tuple[LinkedItem, ...],
) -> None:
    """The one entry about this alert, on the clock of its pictures."""
    newest = evidence[-1]
    model = newest.model_version or "vision model"
    is_simulated = any(sample.simulated for sample in evidence)
    words = history_text.problem_found(
        kind,
        about[0],
        found_by="Sample AI, no real detection" if newest.sample_output else model,
        picture_count=len(evidence),
        simulated=is_simulated,
    )
    items = [history.with_own_words(ActorType.AI, item, words) for item in about]
    activity.record(
        session,
        ActivityEvent(
            actor=Actor(ActorType.AI, model),
            action="detection.finding_raised",
            target_type="attempt",
            target_id=attempt.attempt_id,
            target_label=attempt.label,
            sentence=words.sentence,
            detail=words.detail,
            items=(*items, LinkedItem("alert", incident_id, alert_title(kind, newest))),
            outcome=ActivityOutcome.SEEN,
            ai={
                "capability": "detection",
                "model": model,
                "sample": newest.sample_output,
                "references": [str(sample.id) for sample in evidence],
            },
            occurred_at=newest.frame_at or newest.sampled_at,
            sample=is_simulated,
            dedupe_key=f"detection:{attempt.attempt_id}:{kind}",
        ),
    )
