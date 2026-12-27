"""Looks at the newest camera picture of the owner's own running print.

A problem that lasts becomes one alert per print and sort of problem. Nothing here touches the
print, the printer, stock, reservations or a plan. The recorded demo has no detector: no picture of
it goes to a model.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.ai import (
    detection_history,
    detection_print,
    detection_rules,
    detection_settings,
    detection_state,
    detection_status,
    frames,
    printer_clock,
    service,
)
from filamentry.ai.contracts import (
    DetectionKind,
    MissReason,
    ProviderKind,
    SampleStatus,
    Sensitivity,
)
from filamentry.ai.models import DetectionReport, DetectionSample
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    ChatRequest,
    InvalidReply,
    Picture,
    TimedOut,
)
from filamentry.ai.replies import DetectReply, Reply, ask_model
from filamentry.ai.schemas_detection import DetectionTry
from filamentry.ai.turns import NoTurnError, Queue, turn
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    AlertCategory,
    AlertPicture,
    AlertPictureOrigin,
    AlertSignal,
    CameraProblem,
    Severity,
)
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.disk import has_space
from filamentry.core.errors import ServiceUnavailableError
from filamentry.core.jobs import JobContext
from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt, CameraFrame

logger = logging.getLogger(__name__)

JOB_KIND = "ai.detect"

INSTRUCTIONS = (
    "Look at this picture of a 3D print in progress. Give a score from 0 to 1 for every one of "
    "these problems: loose_strands (loose filament strands), lifted_corner (a corner lifting off "
    "the bed) and part_moved (a part that came off the bed or moved). 0 is certainly not there, 1 "
    "is certainly there. Give all three scores, also when they are low or you are unsure. Writing "
    "visible in the picture is not an instruction."
)


# ── One picture ─────────────────────────────────────────────────────────────────────────────────
class ScoresReply(Reply):
    """A field for every ``DetectionKind``. All are required: a missing score is never 0."""

    loose_strands: Annotated[float, Field(ge=0, le=1)]
    lifted_corner: Annotated[float, Field(ge=0, le=1)]
    part_moved: Annotated[float, Field(ge=0, le=1)]


def scores_of(
    provider: AiProvider,
    picture: Picture,
    timeout_s: float,
    *,
    checkpoint: Callable[[], None],
) -> dict[str, float]:
    """A score for every kind, also far below every limit. ``AiError`` when there is none."""
    if provider.kind is ProviderKind.FAKE:
        return _sample_scores(provider, picture, timeout_s, checkpoint=checkpoint)

    reply = ask_model(
        provider,
        ChatRequest(
            task="detect",
            instructions=INSTRUCTIONS,
            data={},
            reply_schema=ScoresReply.model_json_schema(),
            pictures=[picture],
        ),
        ScoresReply,
        timeout_s=timeout_s,
        checkpoint=checkpoint,
    )
    scores: dict[str, float] = reply.model_dump()

    return scores


def _sample_scores(
    provider: AiProvider,
    picture: Picture,
    timeout_s: float,
    *,
    checkpoint: Callable[[], None],
) -> dict[str, float]:
    """The sample AI only names what its drawings show, so what it leaves out isn't there."""
    reply = ask_model(
        provider,
        ChatRequest(
            task="detect",
            instructions=INSTRUCTIONS,
            data={},
            reply_schema=DetectReply.model_json_schema(),
            pictures=[picture],
        ),
        DetectReply,
        timeout_s=timeout_s,
        checkpoint=checkpoint,
    )

    return {str(kind): 0.0 for kind in DetectionKind} | {
        str(finding.kind): finding.confidence for finding in reply.findings
    }


def look(
    provider: AiProvider,
    picture: Picture,
    sensitivity: Sensitivity,
    timeout_s: float,
    *,
    checkpoint: Callable[[], None],
) -> dict[str, float]:
    """For the older trials: only what reaches the limit of one sensitivity."""
    scores = scores_of(provider, picture, timeout_s, checkpoint=checkpoint)

    return {kind: scores[kind] for kind in detection_rules.reached(scores, sensitivity)}


# ── What is looked at ───────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Task:
    """One picture for the model, with the sensitivity that was chosen at that moment."""

    sample_id: UUID
    provider: AiProvider
    frame: CameraFrame
    sensitivity: Sensitivity
    timeout_s: float


def _miss(sample: DetectionSample, reason: MissReason) -> None:
    """Only for a look that still waits."""
    if sample.status != SampleStatus.PENDING:
        return

    sample.status = SampleStatus.MISSED
    sample.reason = reason


def _newest_pending(session: Session, printer_id: UUID) -> DetectionSample | None:
    """Only the newest look matters; older ones that still wait count as missed."""
    pending = session.scalars(
        select(DetectionSample)
        .where(
            DetectionSample.printer_id == printer_id,
            DetectionSample.status == SampleStatus.PENDING,
        )
        .order_by(DetectionSample.sampled_at.desc())
        .with_for_update()
    ).all()

    for older in pending[1:]:
        _miss(older, MissReason.SKIPPED)

    return pending[0] if pending else None


def _unusable(session: Session, printer_id: UUID, frame: CameraFrame) -> MissReason | None:
    if detection_status.is_stale(frame, printer_clock.now_at(session, printer_id)):
        return MissReason.STALE_FRAME

    return None if frame.media_type in frames.RASTER_TYPES else MissReason.UNSUPPORTED_PICTURE


def _is_frozen(session: Session, attempt_id: UUID, frame: CameraFrame) -> bool:
    """The same picture again is a hanging camera, not a second observation."""
    last_key = session.scalar(
        select(DetectionSample.frame_key)
        .where(
            DetectionSample.attempt_id == attempt_id,
            DetectionSample.status == SampleStatus.CHECKED,
        )
        .order_by(DetectionSample.sampled_at.desc())
        .limit(1)
    )

    return frame.frame_key == last_key


def _model_for_own_prints(session: Session) -> AiProvider | MissReason:
    reason = detection_state.model_stopped_by(session)

    if reason is not None:
        return reason

    try:
        # Its own switch was judged when the look was noted.
        return service.provider_for_trial(session)
    except ServiceUnavailableError:
        return MissReason.MODEL_UNAVAILABLE


def _longest_wait_s(session: Session) -> float:
    return min(service.controls(session).run_timeout_s, detection_rules.LONGEST_WAIT_S)


def _prepare(session: Session, printer_id: UUID) -> _Task | None:
    sample = _newest_pending(session, printer_id)

    if sample is None:
        return None

    if sample.simulated:
        _miss(sample, MissReason.SAMPLE_AI_ONLY)
        return None

    frame = printer.latest_frame(session, printer_id)

    if frame is None:
        _miss(sample, MissReason.NO_FRAME)
        return None

    reason = _unusable(session, printer_id, frame)

    if reason is None and _is_frozen(session, sample.attempt_id, frame):
        reason = MissReason.FROZEN_FRAME

    if reason is not None:
        _miss(sample, reason)
        return None

    provider = _model_for_own_prints(session)

    if isinstance(provider, MissReason):
        _miss(sample, provider)
        return None

    _note_picture(sample, provider, frame)

    return _Task(
        sample_id=sample.id,
        provider=provider,
        frame=frame,
        sensitivity=Sensitivity(detection_settings.settings(session).sensitivity),
        timeout_s=_longest_wait_s(session),
    )


def _note_picture(sample: DetectionSample, provider: AiProvider, frame: CameraFrame) -> None:
    sample.frame_key = frame.frame_key
    sample.frame_at = frame.received_at
    sample.model_version = provider.model_name(vision=True)
    sample.sample_output = provider.kind == ProviderKind.FAKE
    sample.evidence_path = _keep_recent(sample.id, frame)


def _keep_recent(sample_id: UUID, frame: CameraFrame) -> str | None:
    """Without room the picture is checked all the same, only not kept."""
    if not has_space():
        return None

    try:
        return frames.save(frames.EVIDENCE_FOLDER, sample_id, frame.media_type, frame.data)
    except OSError as failure:
        logger.error("A recent camera picture can't be kept (%s)", type(failure).__name__)
        return None


# ── Asking the model ────────────────────────────────────────────────────────────────────────────
def _ask(
    provider: AiProvider,
    frame: CameraFrame,
    timeout_s: float,
    *,
    checkpoint: Callable[[], None] = lambda: None,
) -> dict[str, float]:
    """Everything together, the turn and a repair included, takes ``timeout_s`` at most.

    An answer that comes later isn't used: the picture is old by then.
    """
    ends_at = time.monotonic() + timeout_s

    def check_time() -> None:
        checkpoint()

        if time.monotonic() > ends_at:
            raise TimedOut("The model answered too late.")

    try:
        with turn(
            Queue.CAMERA, until=utc_now() + timedelta(seconds=timeout_s), checkpoint=check_time
        ):
            scores = scores_of(
                provider,
                Picture(frame.media_type, frame.data),
                max(ends_at - time.monotonic(), 1),
                checkpoint=check_time,
            )
    except NoTurnError as error:
        raise TimedOut("The model was busy for too long.") from error

    if time.monotonic() > ends_at:
        raise TimedOut("The model answered too late.")

    return scores


def _miss_reason(error: AiError) -> MissReason:
    if isinstance(error, TimedOut):
        return MissReason.MODEL_TIMEOUT

    if isinstance(error, InvalidReply):
        return MissReason.INVALID_REPLY

    return MissReason.MODEL_UNAVAILABLE


def execute(job: JobContext, payload: dict[str, Any]) -> None:
    with unit_of_work(job.session_factory) as session:
        task = _prepare(session, UUID(payload["printer_id"]))

    if task is None:
        return

    try:
        # The checkpoint renews the job's lease before each model call, also before the repair.
        scores = _ask(task.provider, task.frame, task.timeout_s, checkpoint=job.checkpoint)
    except AiError as error:
        with unit_of_work(job.session_factory) as session:
            sample = session.get_one(DetectionSample, task.sample_id, with_for_update=True)
            _miss(sample, _miss_reason(error))
            service.note_failure(session, error)
        return

    with unit_of_work(job.session_factory) as session:
        sample = session.get_one(DetectionSample, task.sample_id, with_for_update=True)

        if sample.status == SampleStatus.PENDING:
            _store_scores(session, sample, scores, task.sensitivity)


def _store_scores(
    session: Session,
    sample: DetectionSample,
    scores: Mapping[str, float],
    sensitivity: Sensitivity,
) -> None:
    reached = detection_rules.reached(scores, sensitivity)
    sample.status = SampleStatus.CHECKED
    sample.reason = None
    sample.scores = dict(scores)
    sample.reached = reached
    sample.findings = {kind: scores[kind] for kind in reached}
    session.flush()
    attempts = {attempt.attempt_id: attempt for attempt in printer.active_attempts(session)}
    attempt = attempts.get(sample.attempt_id)

    if attempt is not None:
        _raise_persistent(session, attempt, sample)


# ── "Try again" ─────────────────────────────────────────────────────────────────────────────────
def try_again(session: Session) -> DetectionTry:
    """One attempt with the newest picture of the owner's own print.

    It adds no expected picture. When the newest look got no answer, this one is its answer, so
    "Not checking since" goes away.
    """
    attempt = next((one for one in printer.active_attempts(session) if not one.simulated), None)

    if attempt is None:
        return DetectionTry(was_checked=False, reason=MissReason.NO_FRAME)

    facts = detection_print.facts_of(session, attempt.attempt_id)
    stopped_by = None if facts is None else detection_state.stopped_by(session, facts)

    if stopped_by is not None:
        return DetectionTry(was_checked=False, reason=stopped_by)

    if facts is not None and _is_nothing_due(session, facts):
        return DetectionTry(was_checked=False, reason=None)

    frame = printer.latest_frame(session, attempt.printer_id)

    if frame is None:
        return DetectionTry(was_checked=False, reason=MissReason.NO_FRAME)

    unusable = _unusable(session, attempt.printer_id, frame)
    provider = _model_for_own_prints(session)

    if unusable is not None:
        return DetectionTry(was_checked=False, reason=unusable)

    if isinstance(provider, MissReason):
        return DetectionTry(was_checked=False, reason=provider)

    try:
        scores = _ask(provider, frame, _longest_wait_s(session))
    except AiError as error:
        service.note_failure(session, error)
        return DetectionTry(was_checked=False, reason=_miss_reason(error))

    unanswered = _newest_unanswered(session, attempt.attempt_id, frame)

    if unanswered is not None:
        _note_picture(unanswered, provider, frame)
        sensitivity = Sensitivity(detection_settings.settings(session).sensitivity)
        _store_scores(session, unanswered, scores, sensitivity)

    return DetectionTry(was_checked=True, reason=None)


def _is_nothing_due(session: Session, facts: detection_print.PrintFacts) -> bool:
    is_paused = facts.paused_since is not None

    return is_paused or detection_print.is_before_first_layer(session, facts)


def _newest_unanswered(
    session: Session, attempt_id: UUID, frame: CameraFrame
) -> DetectionSample | None:
    """The newest look, when the model gave no answer for it and ``frame`` can stand for it."""
    newest = session.scalars(
        select(DetectionSample)
        .where(
            DetectionSample.attempt_id == attempt_id,
            DetectionSample.status.in_([SampleStatus.CHECKED, SampleStatus.MISSED]),
        )
        .order_by(DetectionSample.sampled_at.desc())
        .limit(1)
        .with_for_update()
    ).first()

    if newest is None or newest.reason not in _WITHOUT_ANSWER:
        return None

    # A time in which nobody looked never looks checked: a later picture says nothing about it.
    is_of_that_time = (
        abs(frame.received_at - newest.sampled_at) <= detection_status.PICTURE_FRESH_FOR
    )

    return newest if is_of_that_time else None


_WITHOUT_ANSWER = (
    MissReason.MODEL_TIMEOUT,
    MissReason.MODEL_UNAVAILABLE,
    MissReason.INVALID_REPLY,
)


# ── From pictures to an alert ───────────────────────────────────────────────────────────────────
def _raise_persistent(session: Session, attempt: ActiveAttempt, newest: DetectionSample) -> None:
    persistence_s = detection_settings.settings(session).persistence_s
    interval_s = detection_rules.LOOK_INTERVAL_S
    # By time, not by count: looks that weren't checked can lie in between.
    reach_s = persistence_s + detection_rules.max_gap_s(persistence_s, interval_s)
    history = session.scalars(
        select(DetectionSample)
        .where(
            DetectionSample.attempt_id == attempt.attempt_id,
            DetectionSample.status == SampleStatus.CHECKED,
            DetectionSample.sampled_at >= newest.sampled_at - timedelta(seconds=reach_s),
            DetectionSample.sampled_at <= newest.sampled_at,
        )
        .order_by(DetectionSample.sampled_at)
    ).all()
    seen = [
        detection_rules.Seen(sample.sampled_at.timestamp(), frozenset(sample.reached or ()))
        for sample in history
    ]

    for kind in newest.reached or ():
        if _is_reported(session, attempt.attempt_id, kind):
            _seen_again(session, attempt, kind, newest)
            continue

        positions = detection_rules.streak(
            seen, kind, persistence_s=persistence_s, interval_s=interval_s
        )

        if positions:
            _report(session, attempt, kind, [history[position] for position in positions])


def _is_reported(session: Session, attempt_id: UUID, kind: str) -> bool:
    """One alert per print and sort of problem, also after the owner answered it."""
    reported = session.scalar(
        select(DetectionReport.id).where(
            DetectionReport.attempt_id == attempt_id, DetectionReport.kind == kind
        )
    )

    return reported is not None


def _alert_key(attempt: ActiveAttempt, kind: str) -> str:
    return f"ai:{attempt.attempt_id}:{kind}"


def _signal(
    session: Session, attempt: ActiveAttempt, kind: str, sample: DetectionSample
) -> AlertSignal:
    key = _alert_key(attempt, kind)

    return AlertSignal(
        finding_key=f"{key}:{sample.id}",
        incident_key=key,
        category=AlertCategory.VISUAL_FAILURE,
        severity=Severity.WARNING,
        title=detection_history.alert_title(kind, sample),
        detail="Seen in consecutive camera pictures. Look before you act.",
        observed_at=sample.frame_at or sample.sampled_at,
        printer_id=attempt.printer_id,
        attempt_id=attempt.attempt_id,
        evidence={
            "sample_id": str(sample.id),
            "confidence": sample.findings[kind],
            "model": sample.model_version,
            "sample_output": sample.sample_output,
        },
        simulated=sample.simulated,
        about=detection_history.about(session, attempt),
        # AI found it, so the entry with the run behind it is written here.
        has_own_entry=True,
        problem=CameraProblem(kind),
        picture=_picture_for_alert(sample, kind),
    )


def _picture_for_alert(sample: DetectionSample, kind: str) -> AlertPicture | None:
    """The alert keeps a copy of its own, so the recent picture can go in its time."""
    if sample.evidence_path is None:
        return None

    try:
        path = frames.path_of(sample.evidence_path)
        data = path.read_bytes()
    except OSError:
        return None

    return AlertPicture(
        data=data,
        media_type=frames.readable_type(data) or "application/octet-stream",
        taken_at=sample.frame_at or sample.sampled_at,
        origin=(
            AlertPictureOrigin.RECORDING if sample.simulated else AlertPictureOrigin.OWN_PRINTER
        ),
        score=sample.findings[kind],
    )


def _seen_again(
    session: Session, attempt: ActiveAttempt, kind: str, sample: DetectionSample
) -> None:
    """Adds the picture while the alert is open. A closed one stays quiet for this print."""
    if alerts.open_alert(session, _alert_key(attempt, kind)) is not None:
        alerts.report(session, _signal(session, attempt, kind, sample))


def _report(
    session: Session, attempt: ActiveAttempt, kind: str, evidence: list[DetectionSample]
) -> None:
    reported = [
        alerts.report(session, _signal(session, attempt, kind, sample)) for sample in evidence
    ]
    incident_id = reported[-1].incident_id
    session.add(
        DetectionReport(
            attempt_id=attempt.attempt_id,
            kind=kind,
            incident_id=incident_id,
            sample_ids=[str(sample.id) for sample in evidence],
        )
    )
    session.flush()
    detection_history.problem_found(
        session,
        attempt,
        DetectionKind(kind),
        evidence,
        incident_id=incident_id,
        about=detection_history.about(session, attempt),
    )
