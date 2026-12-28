"""What the history says about trials, in the words of docs/design/D9.md, "What is written down".

Labels, leaving out and single pictures have no row there, so they get no entry.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, ActivityOutcome, Actor, Wording
from filamentry.activity.sentences import counted
from filamentry.ai import history_text
from filamentry.ai.contracts import MissReason, Sensitivity
from filamentry.ai.models import Trial, TrialRun
from filamentry.ai.trial_figures import TrialFigures

# There is one at a time and it has no name of its own.
_THE_TRIAL = "the trial"

_SENSITIVITY = {Sensitivity.LOW: "Low", Sensitivity.NORMAL: "Medium", Sensitivity.HIGH: "High"}

_STOPPED = {
    MissReason.AI_OFF: "AI was off",
    MissReason.NO_PICTURE_MODEL: "There was no model that reads pictures",
    MissReason.MODEL_TIMEOUT: "The model answered too late",
    MissReason.INVALID_REPLY: "The model gave no usable answer",
    MissReason.NO_FRAME: "There were no pictures to look at",
    MissReason.NOT_RUN: "Filamentry stopped unexpectedly",
}


def started(session: Session, actor: Actor, trial: Trial, run: TrialRun) -> None:
    _record(
        session,
        actor,
        trial,
        "detection.trial_started",
        history_text.trial_started(run.total).sentence,
        run=run,
    )


def pictures_added(session: Session, actor: Actor, trial: Trial, count: int) -> None:
    _record(
        session,
        actor,
        trial,
        "detection.trial_pictures_added",
        t"Added {counted(count, 'picture')} to {_THE_TRIAL}",
    )


def cancelled(session: Session, actor: Actor, trial: Trial, run: TrialRun) -> None:
    _record(
        session,
        actor,
        trial,
        "detection.trial_cancelled",
        t"Cancelled {_THE_TRIAL}",
        outcome=ActivityOutcome.CANCELLED,
        run=run,
    )


def deleted(session: Session, actor: Actor, trial: Trial) -> None:
    _record(
        session,
        actor,
        trial,
        "detection.trial_deleted",
        history_text.trial_deleted().sentence,
    )


def finished(
    session: Session,
    trial: Trial,
    run: TrialRun,
    figures: TrialFigures,
    sensitivity: Sensitivity,
) -> None:
    _record(
        session,
        APP,
        trial,
        "detection.trial_finished",
        t"Finished {_THE_TRIAL}",
        detail=result_in_words(figures, sensitivity),
        run=run,
    )


def stopped(session: Session, trial: Trial, run: TrialRun, reason: MissReason) -> None:
    why = _STOPPED.get(reason, "The model stopped answering")
    _record(
        session,
        APP,
        trial,
        "detection.trial_failed",
        t"Couldn't finish {_THE_TRIAL}",
        detail=f"{why}, at {run.done:,} of {run.total:,} pictures.",
        outcome=ActivityOutcome.FAILED,
        run=run,
    )


def result_in_words(figures: TrialFigures, sensitivity: Sensitivity) -> str:
    """What there was nothing to measure on is said in words, never as 0."""
    if figures.failures_found is None:
        lines = ["No failure in these pictures."]
    else:
        failures = counted(len(figures.failures), "failure")
        lines = [f"{_SENSITIVITY[sensitivity]} found {figures.failures_found:,} of {failures}."]

    if figures.false_alarm_count is None:
        lines.append("No pictures without a failure.")
    else:
        alarms = counted(figures.false_alarm_count, "false alarm")
        lines.append(f"{alarms} in {_time(figures.fine_s)}.")

    if figures.not_checked:
        lines.append(f"Not checked: {counted(figures.not_checked, 'picture')}.")

    return " ".join(lines)


def _time(seconds: int) -> str:
    if 0 < seconds < 60:
        return f"{seconds} s"

    hours, minutes = divmod(seconds // 60, 60)
    parts = [f"{hours:,} h" if hours else "", f"{minutes} min" if minutes or not hours else ""]

    return " ".join(part for part in parts if part)


def _record(
    session: Session,
    actor: Actor,
    trial: Trial,
    action: str,
    sentence: Wording,
    *,
    detail: Wording | None = None,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
    run: TrialRun | None = None,
) -> UUID:
    ai = None

    if run is not None:
        ai = {"capability": "detection", "model": run.model_version, "sample": run.sample}

    return activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="ai_trial",
            target_id=trial.id,
            sentence=sentence,
            detail=detail,
            outcome=outcome,
            facts={"kind": trial.kind},
            ai=ai,
        ),
    )
