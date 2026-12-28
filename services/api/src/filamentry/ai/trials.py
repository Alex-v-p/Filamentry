"""The older trials (``/ai/trials``): labelled frames, one sensitivity. ``trial_*`` replaces them.

Creates no incident, attempt or ledger row.
"""

import time
from dataclasses import asdict
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, ActivityOutcome, Actor
from filamentry.ai import detection, detection_rules, frames, history_text, service
from filamentry.ai.contracts import DetectionKind, ProviderKind, Sensitivity
from filamentry.ai.history_text import Words
from filamentry.ai.models import Trial, TrialFrame
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    InvalidReply,
    Picture,
    TimedOut,
)
from filamentry.ai.turns import Queue, turn
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
)
from filamentry.core.ids import new_id
from filamentry.core.jobs import JobContext, JobGivesWay, PermanentJobError, enqueue

JOB_KIND = "ai.trial"
DRAFT = "draft"
QUEUED = "queued"
FINISHED = "finished"
FAILED = "failed"
MAX_FRAME_BYTES = 10 * 1024 * 1024
MAX_FRAMES = 5000
MAX_ATTEMPTS = 3
# This many in a row means the model is not coming back, rather than one hard picture.
MAX_TIMEOUTS_IN_A_ROW = 3
# A trial can take hours. After each round, other background work that waits goes first.
ROUND_S = 300


def create(
    session: Session,
    name: str,
    interval_s: int,
    sensitivity: Sensitivity,
    persistence_s: int,
) -> Trial:
    trial = Trial(
        name=name,
        status=DRAFT,
        interval_s=interval_s,
        sensitivity=sensitivity,
        persistence_s=persistence_s,
    )
    session.add(trial)
    session.flush()

    return trial


def _record(
    session: Session,
    actor: Actor,
    trial: Trial,
    action: str,
    words: Words,
    *,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="ai_trial",
            target_id=trial.id,
            target_label=trial.name,
            sentence=words.sentence,
            detail=words.detail,
            outcome=outcome,
            ai={"capability": "detection", "model": trial.model_version},
        ),
    )


def fail(session: Session, trial: Trial, reason: str) -> None:
    """It can be started again; what was checked is kept."""
    trial.status = FAILED
    words = history_text.trial_failed(reason)
    _record(session, APP, trial, "detection.trial_failed", words, outcome=ActivityOutcome.FAILED)


def get(session: Session, trial_id: UUID, *, lock: bool = False) -> Trial:
    trial = session.get(Trial, trial_id, with_for_update=lock, populate_existing=lock)

    if trial is None:
        raise NotFoundError("This trial does not exist.")

    return trial


def list_trials(session: Session, limit: int, offset: int) -> tuple[list[Trial], int]:
    total = session.execute(select(func.count()).select_from(Trial)).scalar_one()
    rows = session.execute(
        select(Trial).order_by(Trial.created_at.desc()).limit(limit).offset(offset)
    ).scalars()

    return list(rows), total


def frame_count(session: Session, trial_id: UUID) -> int:
    return session.execute(
        select(func.count()).select_from(TrialFrame).where(TrialFrame.trial_id == trial_id)
    ).scalar_one()


def add_frame(
    session: Session,
    trial_id: UUID,
    offset_s: int,
    expected: DetectionKind | None,
    data: bytes,
) -> None:
    """One labelled frame. The same offset again replaces nothing and changes nothing."""
    trial = get(session, trial_id, lock=True)

    if trial.status != DRAFT:
        raise ConflictError("This trial has already started.", code="trial_started")

    if len(data) > MAX_FRAME_BYTES or frame_count(session, trial_id) >= MAX_FRAMES:
        raise PayloadTooLargeError("The frame or the trial is too large.")

    if not data:
        raise InvalidInputError("The frame is empty.")

    taken = session.execute(
        select(TrialFrame.id).where(
            TrialFrame.trial_id == trial_id, TrialFrame.offset_s == offset_s
        )
    ).scalar_one_or_none()

    if taken:
        return

    frame_id = new_id()
    # A damaged upload stays in the trial: it counts as "not checked".
    media_type = frames.readable_type(data) or "application/octet-stream"
    session.add(
        TrialFrame(
            id=frame_id,
            trial_id=trial_id,
            offset_s=offset_s,
            expected=expected,
            media_type=media_type,
            path=frames.save(f"trials/{trial_id}", frame_id, media_type, data),
        )
    )


def start(session: Session, actor: Actor, trial_id: UUID) -> Trial:
    trial = get(session, trial_id, lock=True)

    if trial.status in (QUEUED, FINISHED):
        return trial

    picture_count = frame_count(session, trial_id)

    if not picture_count:
        raise InvalidInputError("Add frames before starting the trial.")

    # Refuses now, with the reason, when the model cannot be used at all.
    provider = service.provider_for_trial(session)
    trial.status = QUEUED
    _note_provider(session, trial, provider)
    trial.job_id = enqueue(
        session,
        JOB_KIND,
        {"trial_id": str(trial.id)},
        dedupe_key=f"{JOB_KIND}:{trial.id}",
        max_attempts=MAX_ATTEMPTS,
    )
    words = history_text.trial_started(picture_count)
    _record(session, actor, trial, "detection.trial_started", words)

    return trial


def _note_provider(session: Session, trial: Trial, provider: AiProvider) -> None:
    """One trial measures one model: a change of model throws the earlier findings away."""
    used = (provider.kind, provider.model_name(vision=True))

    if trial.provider_kind and (trial.provider_kind, trial.model_version) != used:
        session.execute(
            update(TrialFrame)
            .where(TrialFrame.trial_id == trial.id)
            .values(checked=None, findings=None)
        )

    trial.provider_kind, trial.model_version = used


def delete(session: Session, actor: Actor, trial_id: UUID) -> None:
    """Removes the trial and its stored pictures."""
    trial = get(session, trial_id, lock=True)
    paths = session.execute(
        select(TrialFrame.path).where(TrialFrame.trial_id == trial_id)
    ).scalars()

    for path in paths:
        frames.delete(path)

    session.delete(trial)
    _record(session, actor, trial, "detection.trial_deleted", history_text.trial_deleted())


def _retry_later(job: JobContext, trial_id: UUID, error: AiError) -> None:
    """On the last attempt the trial fails. It can be started again; checked frames are kept."""
    if job.attempt < MAX_ATTEMPTS:
        return

    with unit_of_work(job.session_factory) as session:
        trial = session.get(Trial, trial_id, with_for_update=True)

        # Deleted, or already closed as an orphan.
        if trial is not None and trial.status == QUEUED:
            fail(session, trial, error.detail)


def execute(job: JobContext, payload: dict[str, Any]) -> None:
    trial_id = UUID(payload["trial_id"])

    unavailable: str | None = None

    with unit_of_work(job.session_factory) as session:
        trial = session.get(Trial, trial_id)

        if trial is None or trial.status != QUEUED:
            return

        try:
            provider = service.provider_for_trial(session)
            _note_provider(session, trial, provider)
        except ServiceUnavailableError as error:
            # Raising inside the transaction would take the new status back.
            unavailable = error.detail
            fail(session, trial, unavailable)

        sensitivity = Sensitivity(trial.sensitivity)
        timeout_s = service.controls(session).run_timeout_s
        waiting = session.execute(
            select(TrialFrame.id, TrialFrame.path, TrialFrame.media_type)
            .where(TrialFrame.trial_id == trial_id, TrialFrame.checked.is_(None))
            .order_by(TrialFrame.offset_s)
        ).all()

    if unavailable:
        raise PermanentJobError(unavailable)

    timeouts_in_a_row = 0
    round_ends_at = time.monotonic() + ROUND_S

    for frame_id, path, media_type in waiting:
        job.checkpoint()
        findings = None
        fake = provider.kind == ProviderKind.FAKE

        if media_type in frames.RASTER_TYPES or (fake and media_type == "image/svg+xml"):
            try:
                picture = Picture(media_type, frames.path_of(path).read_bytes())

                # One model call at a time, and a question or a camera check goes first.
                with turn(
                    Queue.BACKGROUND,
                    until=utc_now() + timedelta(days=1),
                    checkpoint=job.checkpoint,
                ):
                    findings = detection.look(
                        provider, picture, sensitivity, timeout_s, checkpoint=job.checkpoint
                    )

                timeouts_in_a_row = 0
            except InvalidReply, OSError:
                findings = None
            except TimedOut as error:
                timeouts_in_a_row += 1

                if timeouts_in_a_row >= MAX_TIMEOUTS_IN_A_ROW:
                    _retry_later(job, trial_id, error)
                    raise
            except AiError as error:
                # The model is away: try again later instead of counting every frame unchecked.
                _retry_later(job, trial_id, error)
                raise

        with unit_of_work(job.session_factory) as session:
            frame = session.get(TrialFrame, frame_id)

            if frame:
                frame.checked = findings is not None
                frame.findings = findings

        # After a stored frame, so every round makes progress. It is no failed attempt either.
        if time.monotonic() >= round_ends_at:
            raise JobGivesWay

    with unit_of_work(job.session_factory) as session:
        _finish(session, trial_id)


def _finish(session: Session, trial_id: UUID) -> None:
    trial = session.get(Trial, trial_id, with_for_update=True)

    if trial is None or trial.status != QUEUED:
        return

    rows = session.execute(
        select(TrialFrame).where(TrialFrame.trial_id == trial_id).order_by(TrialFrame.offset_s)
    ).scalars()
    figures = detection_rules.trial_figures(
        [
            detection_rules.TrialFrameResult(
                offset_s=row.offset_s,
                expected=row.expected,
                checked=bool(row.checked),
                found=frozenset(row.findings or {}),
            )
            for row in rows
        ],
        persistence_s=trial.persistence_s,
        interval_s=trial.interval_s,
    )
    trial.result = asdict(figures)
    trial.status = FINISHED
    words = history_text.trial_finished(figures)
    _record(session, APP, trial, "detection.trial_finished", words)
