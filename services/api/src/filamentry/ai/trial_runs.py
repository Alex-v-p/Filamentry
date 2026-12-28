"""Running a trial: every picture that takes part goes to the owner's model once.

A run only looks at stored pictures. It makes no alert and touches no print, spool, reservation or
plan. What the model didn't answer is "not checked" with its reason, never "nothing wrong". The old
result stays until the new one is ready.
"""

import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import Actor
from filamentry.ai import (
    detection,
    detection_rules,
    detection_settings,
    pictures,
    sample_scope,
    service,
    trial_history,
    trial_intake,
    trial_sample,
    trial_state,
)
from filamentry.ai.contracts import (
    AiState,
    Feature,
    MissReason,
    ProviderKind,
    Sensitivity,
    TrialKind,
    TrialRunState,
)
from filamentry.ai.models import Trial, TrialPicture, TrialRun, TrialScore
from filamentry.ai.providers.base import AiError, AiProvider, InvalidReply, Picture, TimedOut
from filamentry.ai.schemas_trials import TrialBlock, TrialRunOut
from filamentry.ai.turns import NoTurnError, Queue, turn
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, NotFoundError, ServiceUnavailableError
from filamentry.core.jobs import Job, JobContext, JobGivesWay, JobStatus, enqueue, request_cancel

JOB_KIND = "ai.trial_run"

LEAST_LABELLED = 50
LEAST_FAILURES = 3

# A run can take hours. After each round, other background work that waits goes first.
ROUND_S = 300
# It waits this long for its turn: questions and camera checks go first, however many there are.
_LONGEST_QUEUE = timedelta(days=1)
# Fewer say little about the usual speed: the first one also loads the model.
_ENOUGH_PICTURES = 5

# The model gave no answer at all. An answer that can't be used is one, so the model is there.
_NO_ANSWER = frozenset({MissReason.MODEL_TIMEOUT, MissReason.MODEL_UNAVAILABLE})

_BLOCKED = {
    TrialBlock.AI_OFF: "It needs AI, and AI is off.",
    TrialBlock.NOT_SET_UP: "No AI is set up that can look at pictures.",
    TrialBlock.NO_ANSWER: "The AI node doesn't answer.",
    TrialBlock.NO_PICTURE_MODEL: "No model that reads pictures is set up.",
    TrialBlock.SAMPLE_AI: "The sample AI can't check your own pictures.",
    TrialBlock.TOO_FEW_LABELS: f"Label at least {LEAST_LABELLED} pictures first.",
    TrialBlock.TOO_FEW_FAILURES: (
        f"At least {LEAST_FAILURES} failures of 2 pictures or more are needed."
    ),
    TrialBlock.TRIAL_RUNS: "Wait until the trial is ready, or cancel it.",
}


# ── Whether it can run ──────────────────────────────────────────────────────────────────────────
def blocked_by(session: Session, trial: Trial, rows: Sequence[TrialPicture]) -> TrialBlock | None:
    if trial_state.is_running(session):
        return TrialBlock.TRIAL_RUNS

    return _model_block(session, trial) or _label_block(session, trial, rows)


def _model_block(session: Session, trial: Trial) -> TrialBlock | None:
    controls = service.controls(session)

    if not controls.enabled:
        return TrialBlock.AI_OFF

    if sample_scope.is_on(session, controls):
        return None if trial.kind == TrialKind.SAMPLE else TrialBlock.SAMPLE_AI

    status = service.status(session)

    if status.provider_kind != ProviderKind.OPENAI_COMPATIBLE or status.state is AiState.REFUSED:
        return TrialBlock.NOT_SET_UP

    if status.vision_model is None or service.failed_step(session, Feature.DETECTION):
        return TrialBlock.NO_PICTURE_MODEL

    return TrialBlock.NO_ANSWER if status.state is AiState.UNREACHABLE else None


def _label_block(session: Session, trial: Trial, rows: Sequence[TrialPicture]) -> TrialBlock | None:
    if trial.kind == TrialKind.SAMPLE:
        return None

    if sum(trial_state.takes_part(row) for row in rows) < LEAST_LABELLED:
        return TrialBlock.TOO_FEW_LABELS

    persistence_s = detection_settings.settings(session).persistence_s
    labels = trial_state.count(rows, {}, Sensitivity.NORMAL, persistence_s)

    return TrialBlock.TOO_FEW_FAILURES if len(labels.failures) < LEAST_FAILURES else None


def _require_can_run(session: Session, trial: Trial) -> list[TrialPicture]:
    trial_intake.expel_demo_pictures(session, trial)
    rows = trial_state.in_order(session, trial.id)
    block = blocked_by(session, trial, rows)

    if block is not None:
        raise ConflictError(_BLOCKED[block], code=block)

    return [row for row in rows if trial_state.takes_part(row)]


# ── Starting, cancelling, going on ──────────────────────────────────────────────────────────────
def start(session: Session, actor: Actor, trial_id: UUID) -> TrialRunOut:
    trial_state.hold(session)
    trial = trial_state.get(session, trial_id)
    taking_part = _require_can_run(session, trial)
    stopped = trial_state.open_run(session, trial.id)

    if stopped is not None:
        _throw_away(session, stopped)

    controls = service.controls(session)
    is_sample = sample_scope.is_on(session, controls)
    run = TrialRun(
        trial_id=trial.id,
        state=TrialRunState.RUNNING,
        # The sample AI has no model: its result is the example.
        model_version=None if is_sample else service.status(session).vision_model,
        sample=is_sample,
        done=0,
        total=len(taking_part),
    )
    session.add(run)
    session.flush()
    _ask_worker(session, run)
    trial_history.started(session, actor, trial, run)

    return run_out(session, run)


def _ask_worker(session: Session, run: TrialRun) -> None:
    run.job_id = enqueue(
        session, JOB_KIND, {"run_id": str(run.id)}, dedupe_key=f"{JOB_KIND}:{run.id}"
    )
    session.flush()


def cancel(session: Session, actor: Actor, trial_id: UUID) -> TrialRunOut:
    """Throws away this run, also one that stopped. An older result stays."""
    trial_state.hold(session)
    trial = trial_state.get(session, trial_id)
    run = _locked_open_run(session, trial.id)

    if run is None:
        return run_out(session, _newest_run(session, trial.id))

    _throw_away(session, run)
    trial_history.cancelled(session, actor, trial, run)

    return run_out(session, run)


def _throw_away(session: Session, run: TrialRun) -> None:
    if run.job_id is not None:
        request_cancel(session, run.job_id)

    run.state = TrialRunState.CANCELLED
    run.finished_at = run.finished_at or utc_now()
    session.execute(delete(TrialScore).where(TrialScore.run_id == run.id))
    session.flush()


def _locked_open_run(session: Session, trial_id: UUID) -> TrialRun | None:
    found = trial_state.open_run(session, trial_id)

    if found is None:
        return None

    # The worker may have finished it in between.
    run = session.get_one(TrialRun, found.id, with_for_update=True, populate_existing=True)

    return run if run.state in (TrialRunState.RUNNING, TrialRunState.STOPPED) else None


def _newest_run(session: Session, trial_id: UUID) -> TrialRun:
    run = session.scalars(
        select(TrialRun)
        .where(TrialRun.trial_id == trial_id)
        .order_by(TrialRun.created_at.desc(), TrialRun.id.desc())
        .limit(1)
    ).one_or_none()

    if run is None:
        raise NotFoundError("This trial hasn't run yet.")

    return run


def go_on(session: Session, trial_id: UUID) -> TrialRunOut:
    """With the pictures that are left; from the beginning when another model answers now."""
    trial_state.hold(session)
    trial = trial_state.get(session, trial_id)
    run = _locked_open_run(session, trial.id)

    if run is None:
        raise ConflictError("There is no stopped trial to go on with.", code="not_stopped")

    # A second press, on another device for example.
    if run.state == TrialRunState.RUNNING:
        return run_out(session, run)

    taking_part = _require_can_run(session, trial)

    # Only the time at work counts for how long it took.
    if run.started_at is not None and run.finished_at is not None:
        run.started_at += utc_now() - run.finished_at

    run.state = TrialRunState.RUNNING
    run.stop_reason = None
    run.finished_at = None
    # A node can have been set up since the sample AI stopped.
    run.sample = sample_scope.is_on(session, service.controls(session))
    _use_model(session, run, None if run.sample else service.status(session).vision_model)
    _count_done(session, run, taking_part)
    _ask_worker(session, run)

    return run_out(session, run)


def _use_model(session: Session, run: TrialRun, model: str | None) -> None:
    """One run is about one model, so another one throws the earlier scores away."""
    if run.model_version == model:
        return

    session.execute(delete(TrialScore).where(TrialScore.run_id == run.id))
    run.model_version = model
    run.started_at = None if run.started_at is None else utc_now()


def _count_done(session: Session, run: TrialRun, taking_part: Sequence[TrialPicture]) -> None:
    """Labels can change meanwhile, so the total can too."""
    scores = trial_state.scores_of(session, run.id)
    run.done = len(scores)
    run.total = run.done + sum(row.id not in scores for row in taking_part)


# ── The worker ──────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Step:
    """One picture for the model."""

    run_id: UUID
    picture_id: UUID
    provider: AiProvider
    timeout_s: float
    media_type: str
    sha256: str
    path: str | None
    sample_name: str | None


def execute(job: JobContext, payload: dict[str, Any]) -> None:
    run_id = UUID(payload["run_id"])
    round_ends_at = time.monotonic() + ROUND_S

    while (step := _next_step(job, run_id)) is not None:
        found = _look(job, step)

        with unit_of_work(job.session_factory) as session:
            _store(session, step, found)

        # After a stored picture, so every round makes progress. It is no failed attempt either.
        if time.monotonic() >= round_ends_at:
            raise JobGivesWay


def _next_step(job: JobContext, run_id: UUID) -> _Step | None:
    """The first picture without an answer. None: the run is over, for whatever reason."""
    job.checkpoint()

    with unit_of_work(job.session_factory) as session:
        # The same order as a change of the owner: first the trials, then the run.
        trial_state.hold(session)
        run = session.get(TrialRun, run_id, with_for_update=True)

        if run is None or run.state != TrialRunState.RUNNING:
            return None

        trial = session.get_one(Trial, run.trial_id)
        run.started_at = run.started_at or utc_now()
        provider = _provider(session, run)

        if isinstance(provider, MissReason):
            _stop(session, trial, run, provider)
            return None

        if provider is None:
            use_example(session, trial, run)
            _finish(session, trial, run)
            return None

        _use_model(session, run, provider.model_name(vision=True))
        rows = [
            row for row in trial_state.in_order(session, trial.id) if trial_state.takes_part(row)
        ]
        scores = trial_state.scores_of(session, run.id)
        waiting = next((place for place, row in enumerate(rows) if row.id not in scores), None)
        _count_done(session, run, rows)
        unanswered = _unanswered(rows[:waiting], scores)

        if len(unanswered) >= detection_rules.UNANSWERED_IN_A_ROW:
            reason = MissReason(unanswered[0].reason or MissReason.MODEL_UNAVAILABLE)
            _stop_unanswered(session, trial, run, rows, unanswered, reason)
            return None

        if waiting is None and all(score.scores is None for score in scores.values()):
            # Nothing was checked, so there is no result to put in the place of the old one.
            reason = _usual_reason(scores.values())
            _stop_unanswered(session, trial, run, rows, scores.values(), reason)
            return None

        if waiting is None:
            _finish(session, trial, run)
            return None

        return _step_of(session, run, rows[waiting], provider)


def _provider(session: Session, run: TrialRun) -> AiProvider | MissReason | None:
    """Looked up for every picture: the owner can turn AI off meanwhile. None: the sample AI, which
    has the example and looks at nothing."""
    controls = service.controls(session)

    if not controls.enabled:
        return MissReason.AI_OFF

    if run.sample:
        is_on = sample_scope.is_on(session, controls)

        return None if is_on else MissReason.MODEL_UNAVAILABLE

    if service.failed_step(session, Feature.DETECTION):
        return MissReason.NO_PICTURE_MODEL

    try:
        provider = service.provider_for_trial(session)
    except ServiceUnavailableError:
        return MissReason.MODEL_UNAVAILABLE

    return MissReason.NO_PICTURE_MODEL if provider.model_name(vision=True) is None else provider


def _step_of(session: Session, run: TrialRun, row: TrialPicture, provider: AiProvider) -> _Step:
    return _Step(
        run_id=run.id,
        picture_id=row.id,
        provider=provider,
        # As for a running print: an answer that comes later would be of no use there.
        timeout_s=min(service.controls(session).run_timeout_s, detection_rules.LONGEST_WAIT_S),
        media_type=row.media_type,
        sha256=row.sha256,
        path=row.path,
        sample_name=row.file_name if row.path is None else None,
    )


def _look(job: JobContext, step: _Step) -> dict[str, float] | MissReason:
    """The scores, or why there are none. Holds no transaction."""
    data = _data_of(step)

    if data is None:
        return MissReason.NO_FRAME

    until = utc_now() + _LONGEST_QUEUE

    try:
        with turn(Queue.BACKGROUND, until=until, run_id=step.run_id, checkpoint=job.checkpoint):
            return _ask(job, step, Picture(step.media_type, data))
    except NoTurnError:
        return MissReason.MODEL_TIMEOUT
    except AiError as error:
        reason = _reason_of(error)

        with unit_of_work(job.session_factory) as session:
            service.note_failure(session, error)

        return reason


def _ask(job: JobContext, step: _Step, picture: Picture) -> dict[str, float]:
    """A repair of the answer is part of the same time."""
    ends_at = time.monotonic() + step.timeout_s

    def check_time() -> None:
        job.checkpoint()

        if time.monotonic() > ends_at:
            raise TimedOut("The model answered too late.")

    scores = detection.scores_of(step.provider, picture, step.timeout_s, checkpoint=check_time)

    if time.monotonic() > ends_at:
        raise TimedOut("The model answered too late.")

    return scores


def _data_of(step: _Step) -> bytes | None:
    """None: the file is gone, or isn't the picture that was let in."""
    try:
        if step.path is None:
            data = trial_sample.data_of(step.sample_name or "")
        else:
            data = pictures.path_of(step.path).read_bytes()
    except OSError, KeyError:
        return None

    return data if pictures.file_hash(data) == step.sha256 else None


def _reason_of(error: AiError) -> MissReason:
    if isinstance(error, TimedOut):
        return MissReason.MODEL_TIMEOUT

    if isinstance(error, InvalidReply):
        return MissReason.INVALID_REPLY

    return MissReason.MODEL_UNAVAILABLE


def _store(session: Session, step: _Step, found: dict[str, float] | MissReason) -> None:
    """Nothing, when the run was cancelled or its pictures went meanwhile."""
    run = session.get(TrialRun, step.run_id, with_for_update=True)

    if run is None or run.state != TrialRunState.RUNNING:
        return

    # A job that was delivered twice.
    if session.get(TrialScore, (run.id, step.picture_id)) is not None:
        return

    if session.get(TrialPicture, step.picture_id) is None:
        return

    is_checked = not isinstance(found, MissReason)
    session.add(
        TrialScore(
            run_id=run.id,
            picture_id=step.picture_id,
            scores=found if is_checked else None,
            reason=None if is_checked else found,
        )
    )
    run.done += 1


# ── How it ends ─────────────────────────────────────────────────────────────────────────────────
def _unanswered(rows: Sequence[TrialPicture], scores: dict[UUID, TrialScore]) -> list[TrialScore]:
    """The pictures in a row, up to the last one, for which the model gave no answer.

    From what is stored, so it also counts when the work was handed to another worker in between.
    """
    found: list[TrialScore] = []

    for row in reversed(rows):
        score = scores[row.id]

        if score.reason not in _NO_ANSWER:
            break

        found.append(score)

    return found


def _usual_reason(scores: Iterable[TrialScore]) -> MissReason:
    """Why most pictures weren't checked. Without any, the owner skipped them all meanwhile."""
    reasons = Counter(sorted(score.reason for score in scores if score.reason is not None))

    return MissReason(reasons.most_common(1)[0][0]) if reasons else MissReason.NO_FRAME


def _stop_unanswered(
    session: Session,
    trial: Trial,
    run: TrialRun,
    rows: Sequence[TrialPicture],
    unanswered: Iterable[TrialScore],
    reason: MissReason,
) -> None:
    """What was checked stays. These pictures get another chance when it goes on."""
    for score in unanswered:
        session.delete(score)

    session.flush()
    _count_done(session, run, rows)
    _stop(session, trial, run, reason)


def _stop(session: Session, trial: Trial, run: TrialRun, reason: MissReason) -> None:
    run.state = TrialRunState.STOPPED
    run.stop_reason = reason
    run.finished_at = utc_now()
    session.flush()
    trial_history.stopped(session, trial, run, reason)


def use_example(session: Session, trial: Trial, run: TrialRun) -> None:
    prepared = trial_sample.prepared_scores()
    session.execute(delete(TrialScore).where(TrialScore.run_id == run.id))
    session.add_all(
        TrialScore(
            run_id=run.id,
            picture_id=row.id,
            scores=prepared[row.file_name or ""].scores,
            reason=prepared[row.file_name or ""].reason,
        )
        for row in trial_state.in_order(session, trial.id)
    )
    session.flush()
    run.done = run.total


def _finish(session: Session, trial: Trial, run: TrialRun) -> None:
    """Now the new result takes the place of the old one."""
    run.state = TrialRunState.FINISHED
    run.finished_at = utc_now()
    trial.is_example = run.sample
    old = trial_state.with_result(session)

    if old is not None and old.id != trial.id:
        delete_trial(session, old)

    trial.place = trial_state.RESULT
    earlier = select(TrialRun.id).where(TrialRun.trial_id == trial.id, TrialRun.id != run.id)
    # The runs themselves stay in the list of AI runs.
    session.execute(delete(TrialScore).where(TrialScore.run_id.in_(earlier)))
    session.flush()

    settings = detection_settings.settings(session)
    sensitivity = Sensitivity(settings.sensitivity)
    scores = trial_state.scores_of(session, run.id)
    rows = trial_state.in_run(trial_state.in_order(session, trial.id), scores)
    figures = trial_state.count(rows, scores, sensitivity, settings.persistence_s)
    trial_history.finished(session, trial, run, figures, sensitivity)


def delete_trial(session: Session, trial: Trial) -> None:
    paths = session.scalars(
        select(TrialPicture.path).where(
            TrialPicture.trial_id == trial.id, TrialPicture.path.is_not(None)
        )
    ).all()
    session.delete(trial)
    session.flush()
    pictures.delete_after_commit(session, [path for path in paths if path])


def close_orphaned(factory: sessionmaker[Session]) -> None:
    """A run whose job gave up (the worker died, or a bug) must not look busy for ever."""
    with unit_of_work(factory) as session:
        trial_state.hold(session)
        orphans = session.scalars(
            select(TrialRun)
            .join(Job, Job.id == TrialRun.job_id)
            .where(
                TrialRun.state == TrialRunState.RUNNING,
                Job.status.in_([JobStatus.FAILED, JobStatus.CANCELLED]),
            )
            .with_for_update(of=TrialRun)
        ).all()

        for run in orphans:
            _stop(session, session.get_one(Trial, run.trial_id), run, MissReason.NOT_RUN)


# ── How long it takes ───────────────────────────────────────────────────────────────────────────
def run_out(session: Session, run: TrialRun) -> TrialRunOut:
    per_picture = _seconds_per_picture(session, run.model_version, now=utc_now())
    is_going = run.state == TrialRunState.RUNNING and not run.sample
    left_s = None

    if is_going and per_picture is not None:
        left_s = round(per_picture * (run.total - run.done))

    return TrialRunOut(
        id=run.id,
        state=TrialRunState(run.state),
        model_version=run.model_version,
        sample=run.sample,
        done=run.done,
        total=run.total,
        stop_reason=None if run.stop_reason is None else MissReason(run.stop_reason),
        started_at=run.started_at,
        finished_at=run.finished_at,
        left_s=left_s,
    )


def expected_s(session: Session, picture_count: int) -> int | None:
    """At the usual speed of the present model. None: it hasn't looked at enough pictures yet."""
    status = service.status(session)

    if status.sample or not picture_count:
        return None

    per_picture = _seconds_per_picture(session, status.vision_model, now=utc_now())

    return None if per_picture is None else max(1, round(per_picture * picture_count))


def _seconds_per_picture(session: Session, model: str | None, *, now: datetime) -> float | None:
    """From the newest run of this model that got somewhere, the present one included."""
    if model is None:
        return None

    run = session.scalars(
        select(TrialRun)
        .where(
            TrialRun.model_version == model,
            TrialRun.sample.is_(False),
            TrialRun.state != TrialRunState.CANCELLED,
            TrialRun.started_at.is_not(None),
            TrialRun.done >= _ENOUGH_PICTURES,
        )
        .order_by(TrialRun.created_at.desc(), TrialRun.id.desc())
        .limit(1)
    ).one_or_none()

    if run is None or run.started_at is None:
        return None

    took = (run.finished_at or now) - run.started_at

    return max(took.total_seconds(), 0) / run.done
