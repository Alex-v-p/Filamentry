"""The life of one run: queued, running, then succeeded, failed, timed out or cancelled.

A run is about one thing, or about several models: then ``RunItem`` says per model whether it is
done. One request is one run and one waiting job, whatever the number of models. A job over several
models uses ``execute_over_models``.
"""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, ActivityOutcome, Actor
from filamentry.ai import history, history_text, sample_scope, service, turns
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProposalStatus,
    ProviderKind,
    RunItemState,
    RunStarter,
    RunStatus,
)
from filamentry.ai.history_text import Words
from filamentry.ai.models import Controls, Health, LibraryChange, Proposal, Run, RunItem
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    ChatRequest,
    NotConfigured,
    Refused,
    RequestFailed,
    TimedOut,
    Unreachable,
)
from filamentry.ai.replies import ask_model
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation, current_correlation_id
from filamentry.core.database import unit_of_work
from filamentry.core.errors import (
    ConflictError,
    DomainError,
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
    Feature.MEANING: "ai.meaning",
}
# Comparing the texts of the library for search by meaning (``Run.feature``).
COMPARING = Feature.MEANING
OPEN = (RunStatus.QUEUED, RunStatus.RUNNING)
UNSUCCESSFUL = (RunStatus.FAILED, RunStatus.TIMED_OUT, RunStatus.CANCELLED)

# A question and its answer, to open the answer again. On the real clock.
KEEP_QUESTIONS = timedelta(days=30)
# How soon a run that waits for a node that doesn't answer looks again.
LOOK_AGAIN_AFTER = timedelta(seconds=60)


class StopReason(StrEnum):
    """``Run.error_code`` of a run that was stopped, and the reason of its models that weren't done.

    A run that the owner cancelled himself has no error code; its models have ``CANCELLED``.
    """

    CANCELLED = "cancelled"
    AI_OFF = "ai_off"
    FEATURE_OFF = "feature_off"
    SAMPLE_AI_OFF = "sample_ai_off"
    RESTARTED = "restarted"
    REPLACED = "earlier_comparison_restored"


STOP_DETAILS = {
    StopReason.AI_OFF: "AI was turned off.",
    StopReason.FEATURE_OFF: "This part of AI was turned off.",
    StopReason.SAMPLE_AI_OFF: "The sample AI was turned off.",
    StopReason.RESTARTED: "Filamentry restarted.",
    StopReason.REPLACED: "The earlier comparison was restored.",
}


# ── Asking for a run ────────────────────────────────────────────────────────────────────────────
def create(
    session: Session,
    feature: Feature,
    *,
    request: dict[str, Any],
    model_id: UUID | None = None,
    model_ids: Sequence[UUID] = (),
    started_by: RunStarter | None = None,
    retry_of: UUID | None = None,
    correlation_id: str | None = None,
) -> Run:
    """Queues a run. One that already waits for the same feature and ``model_id`` is returned
    instead. ``model_ids`` makes it one run over several models, in this order; it then always
    waits behind what is there.

    ``correlation_id`` puts the background runs of one request in one group of the history.
    """
    controls = service.controls(session, lock=True)
    provider = service.provider_for(session, feature)

    if feature == Feature.MEANING and (comparison := open_comparison(session)) is not None:
        return comparison

    items = tuple(dict.fromkeys(model_ids))
    sample_scope.require_models(session, provider, _asked_about(request, model_id, items))

    if model_id is not None:
        waiting = session.execute(
            select(Run).where(
                Run.feature == feature, Run.model_id == model_id, Run.status == RunStatus.QUEUED
            )
        ).scalar_one_or_none()

        if waiting is not None:
            return waiting

    # A long background queue never keeps the owner from asking a question. Comparing texts for
    # search by meaning counts for neither.
    same_lane = (
        Run.feature == Feature.ASK
        if feature is Feature.ASK
        else Run.feature.not_in([Feature.ASK, COMPARING])
    )
    open_runs = session.execute(
        select(func.count()).select_from(Run).where(Run.status.in_(OPEN), same_lane)
    ).scalar_one()

    if feature != COMPARING and open_runs >= controls.queue_limit:
        raise TooManyRequestsError(
            f"The AI queue holds at most {controls.queue_limit} runs. "
            "Ask for fewer at once, or wait for some to finish.",
            code="ai_queue_full",
        )

    # Only background work goes stale while it waits; a question has a person waiting for it.
    expiry = None
    now = utc_now()

    if feature is not Feature.ASK:
        expiry = now + timedelta(seconds=controls.background_expiry_s)

    run_id = new_id()

    if feature is Feature.ASK:
        correlation_id = current_correlation_id()

    # Without an ID this starts a new group.
    with correlation(correlation_id):
        job_id = enqueue(session, JOB_KIND[feature], {"run_id": str(run_id)}, max_attempts=2)
        run = Run(
            id=run_id,
            feature=feature,
            status=RunStatus.QUEUED,
            provider_kind=provider.kind,
            model_name=_model_name(feature, provider),
            sample=provider.kind == ProviderKind.FAKE,
            model_id=model_id,
            request=request,
            inputs={},
            job_id=job_id,
            correlation_id=current_correlation_id(),
            retry_of=retry_of,
            expires_at=expiry,
            started_by=started_by,
            kept_until=now + KEEP_QUESTIONS if feature is Feature.ASK else None,
            created_at=now,
        )
        session.add(run)
        session.flush()

    session.add_all(
        RunItem(run_id=run_id, model_id=item, position=position, state=RunItemState.WAITING)
        for position, item in enumerate(items, start=1)
    )
    session.flush()

    return run


def open_comparison(session: Session, *, lock: bool = False) -> Run | None:
    """Call under the controls lock when scheduling or restoring a comparison."""
    query = (
        select(Run)
        .where(Run.feature == Feature.MEANING, Run.status.in_(OPEN))
        .order_by(Run.created_at, Run.id)
        .limit(1)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)

    return session.scalar(query)


def _model_name(feature: str, provider: AiProvider) -> str | None:
    if feature == Feature.MEANING:
        return provider.embedding_model_name()

    return provider.model_name()


def _asked_about(
    request: dict[str, Any], model_id: UUID | None, items: Sequence[UUID]
) -> set[UUID]:
    named = request.get("model_id")
    models = {*items, model_id, UUID(named) if named else None}

    return {one for one in models if one is not None}


# ── Reading ─────────────────────────────────────────────────────────────────────────────────────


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


def subject_model_id(run: Run) -> UUID | None:
    """The one model it is about; a question can be about one too."""
    asked_about = run.request.get("model_id")

    return run.model_id or (UUID(asked_about) if asked_about else None)


def items_of(session: Session, run_id: UUID) -> list[RunItem]:
    return list(
        session.scalars(select(RunItem).where(RunItem.run_id == run_id).order_by(RunItem.position))
    )


def waiting_runs(session: Session) -> list[Run]:
    """In the order in which they get their turn."""
    waiting = session.scalars(
        select(Run).where(Run.status == RunStatus.QUEUED).order_by(Run.created_at, Run.id)
    ).all()

    return sorted(waiting, key=lambda run: (run.feature != Feature.ASK, run.feature == COMPARING))


def questions_before(session: Session, run: Run) -> int:
    """How many questions, waiting or being answered, were asked before this one."""
    return session.execute(
        select(func.count())
        .select_from(Run)
        .where(Run.feature == Feature.ASK, Run.status.in_(OPEN), Run.created_at < run.created_at)
    ).scalar_one()


def longest_wait_s(session: Session, run: Run) -> int:
    """Until a waiting question starts: the call that is busy, and each question before it."""
    return (questions_before(session, run) + 1) * service.controls(session).run_timeout_s


# ── History ─────────────────────────────────────────────────────────────────────────────────────
def _models_of(session: Session, run: Run) -> list[UUID]:
    model_id = subject_model_id(run)

    return [model_id] if model_id else [item.model_id for item in items_of(session, run.id)]


def _record(
    session: Session,
    runs: Sequence[Run],
    actor: Actor,
    action: str,
    words: Words,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> None:
    """One entry in the group of these runs, whatever request it follows from.

    Several runs are the same feature for different models, asked for in one request.
    """
    first = runs[0]
    items = [history.run_item(run.id, Feature(run.feature)) for run in runs]

    # The library texts used by a meaning comparison stay out of Activity.
    if first.feature != Feature.MEANING:
        for run in runs:
            for model_id in _models_of(session, run):
                model = history.model_item(session, model_id)
                items.append(history.with_own_words(actor.type, model, words))

    with correlation(first.correlation_id):
        activity.record(
            session,
            ActivityEvent(
                actor=actor,
                action=action,
                target_type="ai_run",
                target_id=first.id if len(runs) == 1 else None,
                target_label=items[0].name,
                sentence=words.sentence,
                detail=words.detail,
                items=tuple(items),
                outcome=outcome,
                ai=history.facts_of_runs(runs),
                # With its end: a run that was put back can be cancelled again.
                dedupe_key=f"{action}:{first.id}:{first.finished_at or ''}",
            ),
        )


def note_request(session: Session, actor: Actor, started: Sequence[Run]) -> None:
    """The first entry of the group: the runs of one feature that this request started.

    Leave out a run that was waiting already: an earlier entry stands for it.
    """
    # The question never names what it was about.
    models = [
        history.model_item(session, model_id)
        for run in started
        if run.feature not in (Feature.ASK, Feature.MEANING)
        for model_id in _models_of(session, run)
    ]
    words = history_text.run_requested(Feature(started[0].feature), models)
    _record(session, started, actor, "ai.run_requested", words)


def _record_cancelled(session: Session, actor: Actor, run: Run, reason: str | None = None) -> None:
    words = history_text.run_cancelled(Feature(run.feature), reason)
    _record(session, [run], actor, "ai.run_cancelled", words, ActivityOutcome.CANCELLED)


# ── Cancelling and putting back ─────────────────────────────────────────────────────────────────
def _stop(session: Session, run: Run, reason: StopReason) -> None:
    run.status = RunStatus.CANCELLED
    run.finished_at = utc_now()

    if reason is not StopReason.CANCELLED:
        run.error_code = reason
        run.error = STOP_DETAILS[reason]

    if run.job_id:
        request_cancel(session, run.job_id)

    _close_items(session, run.id, reason)
    session.flush()


def _close_items(session: Session, run_id: UUID, reason: str) -> None:
    """The models that nobody looked at stay as they were, with why."""
    session.execute(
        update(RunItem)
        .where(RunItem.run_id == run_id, RunItem.state == RunItemState.WAITING)
        .values(state=RunItemState.NOT_DONE, reason=reason)
    )


def cancel(session: Session, actor: Actor, run_id: UUID) -> Run:
    """A reply that arrives after this is thrown away."""
    run = get(session, run_id, lock=True)

    if run.status == RunStatus.CANCELLED:
        return run

    if run.status not in OPEN:
        raise ConflictError("This run has already finished.", code="run_finished")

    _stop(session, run, StopReason.CANCELLED)
    _record_cancelled(session, actor, run)

    return run


def cancel_all(
    session: Session,
    actor: Actor,
    reason: StopReason,
    *,
    features: Collection[str] | None = None,
    only_sample: bool = False,
) -> list[UUID]:
    """Every run that waits or runs, of all features or of these, with one reason."""
    query = select(Run).where(Run.status.in_(OPEN)).order_by(Run.created_at, Run.id)

    if features is not None:
        query = query.where(Run.feature.in_(features))

    if only_sample:
        query = query.where(Run.sample)

    stopped = session.scalars(
        query.with_for_update().execution_options(populate_existing=True)
    ).all()

    for run in stopped:
        _stop(session, run, reason)
        _record_cancelled(session, actor, run, STOP_DETAILS.get(reason))

    return [run.id for run in stopped]


# Which work stops with which switch.
_SWITCH_STOPS = {
    "ask_enabled": Feature.ASK,
    "tags_enabled": Feature.TAGS,
    "summaries_enabled": Feature.SUMMARIES,
    "meaning_on": COMPARING,
}


@dataclass(frozen=True)
class SavedSettings:
    row: Controls
    cancelled: list[UUID]
    # The entry that "Undo" takes back. None: nothing changed.
    event_id: UUID | None


def save_settings(
    session: Session, actor: Actor, version_read: int, values: dict[str, Any]
) -> SavedSettings:
    """Saves the switches and limits, and cancels the work that a switch stops."""
    saved = service.save_controls(
        session,
        actor,
        version_read,
        values,
        cancel_affected=lambda turned_off: _cancel_switched_off(session, actor, turned_off),
    )
    return SavedSettings(saved.row, list(saved.cancelled), saved.event_id)


def _cancel_switched_off(session: Session, actor: Actor, turned_off: set[str]) -> list[UUID]:
    if "enabled" in turned_off:
        return cancel_all(session, actor, StopReason.AI_OFF)

    cancelled: list[UUID] = []
    features = [_SWITCH_STOPS[name] for name in turned_off if name in _SWITCH_STOPS]

    if "sample_ai_on" in turned_off:
        cancelled += cancel_all(session, actor, StopReason.SAMPLE_AI_OFF, only_sample=True)

    if features:
        cancelled += cancel_all(session, actor, StopReason.FEATURE_OFF, features=features)

    return cancelled


def put_back(session: Session, run_ids: Sequence[UUID], *, restoring_settings: bool = False) -> int:
    """Undo of cancelling: the same runs, in their old place, and their 24 hours go on.

    One that did several models goes on with those that are left. A run that isn't cancelled any
    more is left alone. No entry in the history: the undo is only in the message (D9, "Not written
    down").
    """
    # The same lock order as asking for a run and as saving the settings.
    service.controls(session, lock=True)
    cancelled = session.scalars(
        select(Run)
        .where(Run.id.in_(run_ids), Run.status == RunStatus.CANCELLED)
        .order_by(Run.created_at, Run.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    restored = 0
    restored_comparison = False

    for run in cancelled:
        if run.feature == Feature.MEANING and restored_comparison:
            continue

        # Refuses all of them while AI or their part of it is off.
        # A settings undo restores the queue even if the connection test has since failed.
        # The worker applies the current settings when it takes the restored job.
        if not restoring_settings:
            service.provider_for(session, Feature(run.feature))

        if run.feature == Feature.MEANING:
            restored_comparison = True
            while (replacement := open_comparison(session, lock=True)) is not None:
                _fold_comparison(session, run, replacement)

        _put_back(session, run)
        restored += 1

    return restored


def _fold_comparison(session: Session, original: Run, replacement: Run) -> None:
    """Move pending work before stopping the replacement and restoring the original job."""
    original_items = {item.model_id: item for item in items_of(session, original.id)}
    position = max((item.position for item in original_items.values()), default=0)

    for item in items_of(session, replacement.id):
        if item.state != RunItemState.WAITING:
            continue

        existing = original_items.get(item.model_id)
        if existing is None:
            position += 1
            session.add(
                RunItem(
                    run_id=original.id,
                    model_id=item.model_id,
                    position=position,
                    state=RunItemState.WAITING,
                )
            )
        else:
            # A model completed by the original may have changed before the replacement.
            existing.state = RunItemState.WAITING
            existing.reason = None
            existing.started_at = None
            existing.finished_at = None

    _stop(session, replacement, StopReason.REPLACED)


def _put_back(session: Session, run: Run, *, look_at: datetime | None = None) -> None:
    stop_reasons = {str(reason) for reason in StopReason} | {run.error_code}
    session.execute(
        update(RunItem)
        .where(
            RunItem.run_id == run.id,
            RunItem.state == RunItemState.NOT_DONE,
            RunItem.reason.in_([reason for reason in stop_reasons if reason]),
        )
        .values(state=RunItemState.WAITING, reason=None)
    )
    run.status = RunStatus.QUEUED
    run.started_at = None
    run.finished_at = None
    run.error_code = None
    run.error = None

    with correlation(run.correlation_id):
        run.job_id = enqueue(
            session,
            JOB_KIND[Feature(run.feature)],
            {"run_id": str(run.id)},
            # Jobs start in this order, so this is its old place.
            run_after=look_at or run.created_at,
            max_attempts=2,
        )

    session.flush()


# ── Trying again ────────────────────────────────────────────────────────────────────────────────
def retry(session: Session, actor: Actor, run_id: UUID) -> Run:
    """A new run that names the first one. Of several models it only takes those not done."""
    # The same lock order as asking for a run and as saving the settings.
    service.controls(session, lock=True)
    failed = get(session, run_id, lock=True)

    if failed.status not in UNSUCCESSFUL:
        raise ConflictError("Only a run that did not succeed can be retried.", code="not_retryable")

    return _again(session, actor, failed)


def go_on(session: Session, actor: Actor, run_id: UUID) -> Run:
    """A new run for the models that weren't done, also when the others were."""
    service.controls(session, lock=True)
    first = get(session, run_id, lock=True)

    if first.status in OPEN:
        raise ConflictError("This run hasn't finished yet.", code="run_not_finished")

    if not _models_left(session, first):
        raise ConflictError("Every model of this run is done.", code="nothing_left")

    return _again(session, actor, first)


def _models_left(session: Session, run: Run) -> list[UUID]:
    return [item.model_id for item in items_of(session, run.id) if item.state != RunItemState.DONE]


def question_replacement(session: Session, earlier_id: UUID, request: dict[str, Any]) -> Run | None:
    """Share an in-flight replacement. The save key handles replays after it finishes."""
    candidates = session.scalars(
        select(Run).where(
            Run.feature == Feature.ASK,
            Run.status.in_(OPEN),
            Run.request["replaces_run_id"].as_string() == str(earlier_id),
        )
    )
    return next((run for run in candidates if run.request == request), None)


def _again(session: Session, actor: Actor, earlier: Run) -> Run:
    if earlier.feature == Feature.ASK and earlier.kept_until is None:
        raise ConflictError("This question is no longer kept.", code="no_longer_kept")

    first_id = earlier.retry_of or earlier.id
    request = earlier.request

    if earlier.feature == Feature.ASK:
        request = {**request, "replaces_run_id": str(earlier.id)}
        replacement = question_replacement(session, earlier.id, request)

        if replacement is not None:
            return replacement

    group_id = str(new_id())
    run = create(
        session,
        Feature(earlier.feature),
        request=request,
        model_id=earlier.model_id,
        model_ids=_models_left(session, earlier),
        started_by=RunStarter.OWNER,
        retry_of=first_id,
        correlation_id=group_id,
    )

    # Another run for the same model may wait already: then nothing new was started. A question
    # always starts, in the group of its request.
    if run.correlation_id == group_id or run.feature == Feature.ASK:
        words = history_text.run_retried(Feature(run.feature))
        _record(session, [run], actor, "ai.run_retried", words)

    return run


# ── What no longer counts ───────────────────────────────────────────────────────────────────────
def drop_expired(session: Session) -> int:
    """Runs that waited longer than allowed, also when nothing could start them."""
    expired = session.scalars(
        select(Run)
        .where(
            Run.expires_at <= utc_now(),
            or_(
                Run.status == RunStatus.QUEUED,
                (Run.feature == Feature.MEANING) & (Run.status == RunStatus.RUNNING),
            ),
        )
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()

    for run in expired:
        _drop(session, run)

        if run.job_id:
            request_cancel(session, run.job_id)

    return len(expired)


def _drop(session: Session, run: Run) -> None:
    error = TimedOut("The run waited too long and was dropped.")
    finish(session, run, RunStatus.TIMED_OUT, error=error)


def forget_questions(session: Session) -> int:
    """After 30 days the text of a question goes everywhere; that it was asked stays.

    What it was about is no text of the owner, so the run keeps that.
    """
    old = session.scalars(
        select(Run)
        .where(Run.kept_until < utc_now(), Run.status.not_in(OPEN))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()

    for run in old:
        run.request = {name: run.request.get(name) for name in ("model_id", "subject")}
        run.result = None
        run.kept_until = None

    run_ids = [run.id for run in old]
    # The title of a proposed change and the filters are made from the words of the question.
    session.execute(
        update(LibraryChange)
        .where(LibraryChange.run_id.in_(run_ids))
        .values(name=None, version=LibraryChange.version + 1)
    )
    session.execute(
        update(Proposal)
        .where(Proposal.run_id.in_(run_ids))
        .values(
            value={},
            accepted_value=None,
            # Filters without a value can't be accepted any more.
            status=case(
                (Proposal.status == ProposalStatus.PENDING, ProposalStatus.SUPERSEDED),
                else_=Proposal.status,
            ),
            version=Proposal.version + 1,
        )
    )
    session.flush()

    return len(run_ids)


# ── Used by the job handlers ────────────────────────────────────────────────────────────────────
def finish(
    session: Session,
    run: Run,
    status: RunStatus,
    *,
    result: dict[str, Any] | None = None,
    error: AiError | None = None,
) -> None:
    """Without an entry for a success: what came of it has its own, such as the suggested tags."""
    now = utc_now()
    run.status = status
    run.finished_at = now

    if result is not None:
        run.result = result

    if run.kept_until is not None:
        # From the answer on, not from the question.
        run.kept_until = now + KEEP_QUESTIONS

    if error is not None:
        run.error_code = error.code
        run.error = error.detail

    _close_items(session, run.id, run.error_code or StopReason.CANCELLED)
    session.flush()

    reason = None if error is None else error.detail

    if status == RunStatus.SUCCEEDED:
        return

    if status == RunStatus.CANCELLED:
        _record_cancelled(session, APP, run, reason)
        return

    words = history_text.run_failed(Feature(run.feature), reason)
    _record(session, [run], APP, "ai.run_failed", words, ActivityOutcome.FAILED)


def start(session: Session, context: JobContext, run_id: UUID) -> tuple[Run, AiProvider] | None:
    """Marks the run as running. None when there is nothing left to do.

    A redelivered job finds the run still ``running`` and does it again.
    """
    # The same lock order as saving the settings.
    service.controls(session, lock=True)
    run = get(session, run_id, lock=True)

    # An older job of a run that was put back has nothing to do any more.
    if run.status not in OPEN or run.job_id != context.job_id:
        return None

    if run.status == RunStatus.RUNNING and run.feature == Feature.ASK:
        # Nobody waits for it any more; "Try again" is one press.
        finish(session, run, RunStatus.FAILED, error=stopped(StopReason.RESTARTED))
        return None

    if (
        (run.status == RunStatus.QUEUED or run.feature == Feature.MEANING)
        and run.expires_at is not None
        and run.expires_at <= utc_now()
    ):
        _drop(session, run)
        return None

    try:
        provider = service.provider_for(session, Feature(run.feature))
    except ServiceUnavailableError as error:
        finish(session, run, RunStatus.CANCELLED, error=_with_code(error.detail, error.code))
        return None

    if not _keep_to_scope(session, run, provider):
        return None

    run.status = RunStatus.RUNNING
    if run.started_at is None or run.feature != Feature.MEANING:
        run.started_at = utc_now()

    # The configuration may have changed while the run waited. Record who really answers.
    run.provider_kind = provider.kind
    run.model_name = _model_name(run.feature, provider)
    run.sample = provider.kind == ProviderKind.FAKE

    return run, provider


def stopped(reason: StopReason) -> AiError:
    return _with_code(STOP_DETAILS[reason], reason)


def _with_code(detail: str, code: str) -> AiError:
    error = AiError(detail)
    error.code = code

    return error


def _keep_to_scope(session: Session, run: Run, provider: AiProvider) -> bool:
    """The node may have gone since it was asked for, and the sample AI knows less. False when
    nothing is left that it may look at."""
    asked = _models_of(session, run)
    covered = sample_scope.covered_models(session, provider, asked)

    if covered == set(asked):
        return True

    if covered:
        session.execute(
            update(RunItem)
            .where(
                RunItem.run_id == run.id,
                RunItem.state == RunItemState.WAITING,
                RunItem.model_id.not_in(covered),
            )
            .values(state=RunItemState.NOT_DONE, reason=sample_scope.SAMPLE_ONLY)
        )
        return True

    refusal = sample_scope.OnlySampleModelsError()
    finish(session, run, RunStatus.FAILED, error=_with_code(refusal.detail, refusal.code))

    return False


def fail(session: Session, run_id: UUID, error: AiError) -> Run | None:
    """Records a failed model call, unless the run was cancelled in the meantime."""
    run = get(session, run_id, lock=True)

    if run.status != RunStatus.RUNNING:
        return None

    status = RunStatus.TIMED_OUT if isinstance(error, TimedOut) else RunStatus.FAILED
    finish(session, run, status, error=error)
    service.note_failure(session, error)

    return run


# ── One job over several models ─────────────────────────────────────────────────────────────────
def switched_off(session: Session, run_id: UUID, provider: AiProvider) -> StopReason | None:
    """Why a run may ask nothing more. Undoing a setting in Activity cancels no run, so a job over
    several models looks for itself.

    Call it before locking the run: the same lock order as saving the settings.
    """
    controls = service.controls(session, lock=True)
    feature = session.get_one(Run, run_id).feature

    if not controls.enabled:
        return StopReason.AI_OFF

    if not service.feature_is_on(controls, feature):
        return StopReason.FEATURE_OFF

    if sample_scope.is_limited(provider) and not controls.sample_ai_on:
        return StopReason.SAMPLE_AI_OFF

    return None


type SaveReply = Callable[[Session], None]


@dataclass(frozen=True)
class ModelStep:
    """One model of a run. ``ask`` waits for its turn, so call it without an open transaction."""

    run_id: UUID
    model_id: UUID
    provider: AiProvider
    timeout_s: int
    job: JobContext

    def ask[T: BaseModel](self, request: ChatRequest, reply_type: type[T]) -> T:
        # The run has an end of its own; cancelling is noticed at each checkpoint.
        until = utc_now() + timedelta(days=1)

        with turns.turn(
            turns.Queue.BACKGROUND,
            until=until,
            run_id=self.run_id,
            checkpoint=self.job.checkpoint,
        ):
            # The turn can be a long time coming.
            reason = self.switched_off()

            if reason is not None:
                raise stopped(reason)

            return ask_model(
                self.provider,
                request,
                reply_type,
                timeout_s=self.timeout_s,
                checkpoint=self.job.checkpoint,
            )

    def switched_off(self) -> StopReason | None:
        with unit_of_work(self.job.session_factory) as session:
            return switched_off(session, self.run_id, self.provider)

    def node_is_gone(self, failure: AiError) -> Unreachable | None:
        """After a call that failed: whether the address itself still answers."""
        # Then not even this question may leave.
        if self.switched_off() is not None:
            return None

        report = self.provider.health()

        if report.state is not AiState.UNREACHABLE:
            return None

        return Unreachable(report.detail or failure.detail)


# Asks about one model and returns what stores the reply. That is called in the transaction which
# marks the model as done, and not at all when the run was cancelled meanwhile.
type AskAboutModel = Callable[[ModelStep], SaveReply]

# The node itself, not one model: the next one would fail in the same way.
_NODE_ERRORS = (Unreachable, Refused, NotConfigured)


def execute_over_models(job: JobContext, payload: dict[str, Any], ask: AskAboutModel) -> None:
    """The handler of a run over several models. It takes a turn per model.

    A model that takes too long, or gets an error or no usable reply, counts as not done and the run
    goes on. Only a node that stops answering, cancelling, or switching AI or this part of it off
    ends it. A redelivered job goes on with the models that are left.
    """
    run_id = UUID(payload["run_id"])

    with unit_of_work(job.session_factory) as session:
        if _waits_for_node(session, job, run_id):
            return

        started = start(session, job, run_id)

        if started is None:
            return

        _, provider = started
        timeout_s = service.controls(session).run_timeout_s

    while (item := _next_item(job, run_id, provider)) is not None:
        item_id, model_id = item
        step = ModelStep(run_id, model_id, provider, timeout_s, job)
        failure: AiError | DomainError | None = None

        try:
            save = ask(step)
            is_going_on = save_item(job, run_id, item_id, save)
        except _NODE_ERRORS as error:
            _end_without_node(job, run_id, error)
            return
        except (AiError, DomainError) as error:
            # A server in front of a node that sleeps answers with an error too. Looked at first:
            # nobody asked the node about this model then.
            if isinstance(error, RequestFailed) and (gone := step.node_is_gone(error)):
                _end_without_node(job, run_id, gone)
                return

            failure = error
            is_going_on = mark_item_not_done(job, run_id, item_id, error.code)

        if not is_going_on:
            return

        # One slow model is no reason to stop, but a node that hangs would cost its time each round.
        if isinstance(failure, TimedOut) and (gone := step.node_is_gone(failure)):
            _end_without_node(job, run_id, gone)
            return

    _finish_models(job, run_id)


def own_running(session: Session, job: JobContext, run_id: UUID) -> Run | None:
    """The run, unless it was cancelled, or put back for another job, in the meantime."""
    run = get(session, run_id, lock=True)

    return run if run.status == RunStatus.RUNNING and run.job_id == job.job_id else None


def _next_item(job: JobContext, run_id: UUID, provider: AiProvider) -> tuple[UUID, UUID] | None:
    """The item and its model. Ends the run when AI, or this part of it, was turned off."""
    job.checkpoint()

    with unit_of_work(job.session_factory) as session:
        reason = switched_off(session, run_id, provider)
        run = own_running(session, job, run_id)

        if run is None:
            return None

        item = session.scalars(
            select(RunItem)
            .where(RunItem.run_id == run_id, RunItem.state == RunItemState.WAITING)
            .order_by(RunItem.position)
            .limit(1)
        ).one_or_none()

        # With every model done it only has to be closed.
        if item is None:
            return None

        if reason is not None:
            finish(session, run, RunStatus.CANCELLED, error=stopped(reason))
            return None

        item.started_at = utc_now()

        return item.id, item.model_id


def save_item(job: JobContext, run_id: UUID, item_id: UUID, save: SaveReply) -> bool:
    """The reply and "done" together. False: the run is over and the reply is thrown away."""
    with unit_of_work(job.session_factory) as session:
        if own_running(session, job, run_id) is None:
            return False

        save(session)
        item = session.get_one(RunItem, item_id)
        item.state = RunItemState.DONE
        item.finished_at = utc_now()

    return True


def mark_item_not_done(job: JobContext, run_id: UUID, item_id: UUID, reason: str) -> bool:
    with unit_of_work(job.session_factory) as session:
        if own_running(session, job, run_id) is None:
            return False

        item = session.get_one(RunItem, item_id)
        item.state = RunItemState.NOT_DONE
        item.reason = reason
        item.finished_at = utc_now()

    return True


def _waits_for_node(session: Session, job: JobContext, run_id: UUID) -> bool:
    """While the node is known not to answer, a run keeps waiting until its time is over."""
    # The same lock order as saving the settings.
    service.controls(session, lock=True)
    run = get(session, run_id, lock=True)
    health = session.get(Health, service.SINGLE_ROW)

    if run.status != RunStatus.QUEUED or run.job_id != job.job_id:
        return False

    if health is None or health.state != AiState.UNREACHABLE:
        return False

    # Not for the sample AI, or when AI was turned off: ``start`` sees to those.
    if not service.uses_node(session) or (run.expires_at and run.expires_at < utc_now()):
        return False

    _put_back(session, run, look_at=utc_now() + LOOK_AGAIN_AFTER)

    return True


def _end_without_node(job: JobContext, run_id: UUID, error: AiError) -> None:
    with unit_of_work(job.session_factory) as session:
        run = own_running(session, job, run_id)

        if run is None:
            return

        service.note_failure(session, error)
        was_answered = any(item.finished_at for item in items_of(session, run_id))

        # It fell asleep before this run got anything: then the run waits, as if it hadn't begun.
        if isinstance(error, Unreachable) and not was_answered:
            _put_back(session, run, look_at=utc_now() + LOOK_AGAIN_AFTER)
            return

        finish(session, run, RunStatus.FAILED, error=error)


def _finish_models(job: JobContext, run_id: UUID) -> None:
    with unit_of_work(job.session_factory) as session:
        run = own_running(session, job, run_id)

        if run is None:
            return

        items = items_of(session, run_id)
        reasons = {item.reason or "" for item in items if item.state == RunItemState.NOT_DONE}

        if any(item.state == RunItemState.DONE for item in items) or not reasons:
            finish(session, run, RunStatus.SUCCEEDED)
        elif reasons == {TimedOut.code}:
            error = TimedOut("The AI took too long to answer.")
            finish(session, run, RunStatus.TIMED_OUT, error=error)
        else:
            detail = "The AI gave no usable answer for any of these models."
            finish(session, run, RunStatus.FAILED, error=_with_code(detail, sorted(reasons)[0]))
