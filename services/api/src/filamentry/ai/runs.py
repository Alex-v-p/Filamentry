"""The life of one run: queued, running, then succeeded, failed, timed out or cancelled."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, ActivityOutcome, Actor, ActorType
from filamentry.ai import service
from filamentry.ai.contracts import Feature, ProviderKind, RunStatus
from filamentry.ai.models import Run
from filamentry.ai.providers.base import AiError, AiProvider, TimedOut
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation, current_correlation_id
from filamentry.core.errors import (
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    TooManyRequestsError,
)
from filamentry.core.ids import new_id
from filamentry.core.jobs import JobContext, enqueue, request_cancel

JOB_KIND = {
    Feature.ASK: "ai.ask",
    Feature.TAGS: "ai.tags",
    Feature.SUMMARIES: "ai.summaries",
}
OPEN = (RunStatus.QUEUED, RunStatus.RUNNING)


def create(
    session: Session,
    feature: Feature,
    *,
    request: dict[str, Any],
    model_id: UUID | None = None,
    retry_of: UUID | None = None,
) -> Run:
    """Queues a run. One that already waits for the same feature and model is returned instead."""
    provider = service.provider_for(session, feature)
    controls = service.controls(session, lock=True)

    if model_id is not None:
        waiting = session.execute(
            select(Run).where(
                Run.feature == feature, Run.model_id == model_id, Run.status == RunStatus.QUEUED
            )
        ).scalar_one_or_none()

        if waiting is not None:
            return waiting

    # A long background queue never keeps the owner from asking a question.
    same_lane = Run.feature == Feature.ASK if feature is Feature.ASK else Run.feature != Feature.ASK
    open_runs = session.execute(
        select(func.count()).select_from(Run).where(Run.status.in_(OPEN), same_lane)
    ).scalar_one()

    if open_runs >= controls.queue_limit:
        raise TooManyRequestsError(
            f"The AI queue holds at most {controls.queue_limit} runs. "
            "Ask for fewer at once, or wait for some to finish.",
            code="ai_queue_full",
        )

    # Only background work goes stale while it waits; a question has a person waiting for it.
    expiry = None

    if feature is not Feature.ASK:
        expiry = utc_now() + timedelta(seconds=controls.background_expiry_s)

    run_id = new_id()

    with correlation(current_correlation_id() if feature is Feature.ASK else str(new_id())):
        job_id = enqueue(session, JOB_KIND[feature], {"run_id": str(run_id)}, max_attempts=2)
        run = Run(
            id=run_id,
            feature=feature,
            status=RunStatus.QUEUED,
            provider_kind=provider.kind,
            model_name=provider.model_name(),
            sample=provider.kind == ProviderKind.FAKE,
            model_id=model_id,
            request=request,
            inputs={},
            job_id=job_id,
            correlation_id=current_correlation_id(),
            retry_of=retry_of,
            expires_at=expiry,
        )
        session.add(run)
        session.flush()

    return run


def get(session: Session, run_id: UUID, *, lock: bool = False) -> Run:
    run = session.get(Run, run_id, with_for_update=lock, populate_existing=lock)

    if run is None:
        raise NotFoundError("This AI run does not exist.")

    return run


def list_runs(
    session: Session, *, status: RunStatus | None, limit: int, offset: int
) -> tuple[list[Run], int]:
    query = select(Run)

    if status is not None:
        query = query.where(Run.status == status)

    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = session.execute(
        query.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit).offset(offset)
    ).scalars()

    return list(rows), total


def _record(session: Session, run: Run, actor: Actor, action: str, summary: str) -> None:
    outcomes = {
        RunStatus.FAILED: ActivityOutcome.FAILED,
        RunStatus.TIMED_OUT: ActivityOutcome.FAILED,
        RunStatus.CANCELLED: ActivityOutcome.CANCELLED,
    }
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="ai_run",
            target_id=run.id,
            summary=summary,
            outcome=outcomes.get(RunStatus(run.status), ActivityOutcome.SUCCEEDED),
            ai={
                "capability": run.feature,
                "model": run.model_name,
                "sample": run.sample,
                "references": run.inputs,
            },
            dedupe_key=f"{action}:{run.id}",
        ),
    )


def cancel(session: Session, actor: Actor, run_id: UUID) -> Run:
    """A reply that arrives after this is thrown away."""
    run = get(session, run_id, lock=True)

    if run.status == RunStatus.CANCELLED:
        return run

    if run.status not in OPEN:
        raise ConflictError("This run has already finished.", code="run_finished")

    run.status = RunStatus.CANCELLED
    run.finished_at = utc_now()

    if run.job_id:
        request_cancel(session, run.job_id)

    with correlation(run.correlation_id):
        _record(session, run, actor, "ai.run_cancelled", "Cancelled an AI run")

    return run


def retry(session: Session, actor: Actor, run_id: UUID) -> Run:
    failed = get(session, run_id, lock=True)

    if failed.status not in (RunStatus.FAILED, RunStatus.TIMED_OUT, RunStatus.CANCELLED):
        raise ConflictError("Only a run that did not succeed can be retried.", code="not_retryable")

    run = create(
        session,
        Feature(failed.feature),
        request=failed.request,
        model_id=failed.model_id,
        retry_of=failed.id,
    )
    _record(session, run, actor, "ai.run_retried", "Retried an AI run")

    return run


# ── Used by the job handlers ────────────────────────────────────────────────────────────────────
def finish(
    session: Session,
    run: Run,
    status: RunStatus,
    *,
    result: dict[str, Any] | None = None,
    error: AiError | None = None,
) -> None:
    run.status = status
    run.finished_at = utc_now()

    if result is not None:
        run.result = result

    if error is not None:
        run.error_code = error.code
        run.error = error.detail

    session.flush()
    actor = Actor(ActorType.AI, run.model_name or run.provider_kind)
    _record(session, run, actor, "ai.run_finished", f"AI run {status.replace('_', ' ')}")


def start(session: Session, context: JobContext, run_id: UUID) -> tuple[Run, AiProvider] | None:
    """Marks the run as running. None when there is nothing left to do.

    A redelivered job finds the run still ``running`` and does it again.
    """
    run = get(session, run_id, lock=True)

    if run.status not in OPEN:
        return None

    if run.status == RunStatus.QUEUED and run.expires_at and run.expires_at < utc_now():
        finish(
            session,
            run,
            RunStatus.TIMED_OUT,
            error=TimedOut("The run waited too long and was dropped."),
        )
        return None

    try:
        provider = service.provider_for(session, Feature(run.feature))
    except ServiceUnavailableError as error:
        finish(session, run, RunStatus.CANCELLED, error=AiError(error.detail))
        return None

    run.status = RunStatus.RUNNING
    run.started_at = utc_now()
    # The configuration may have changed while the run waited. Record who really answers.
    run.provider_kind = provider.kind
    run.model_name = provider.model_name()
    run.sample = provider.kind == ProviderKind.FAKE

    return run, provider


def fail(session: Session, run_id: UUID, error: AiError) -> Run | None:
    """Records a failed model call, unless the run was cancelled in the meantime."""
    run = get(session, run_id, lock=True)

    if run.status != RunStatus.RUNNING:
        return None

    status = RunStatus.TIMED_OUT if isinstance(error, TimedOut) else RunStatus.FAILED
    finish(session, run, status, error=error)
    service.note_failure(session, error)

    return run
