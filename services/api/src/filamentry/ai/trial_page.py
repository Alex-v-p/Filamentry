"""The page of the trial: the one with a result, the new one beside it, and starting or deleting
one. Every figure is counted at the moment of reading, for all three sensitivities."""

from collections import Counter
from collections.abc import Mapping, Sequence
from itertools import pairwise
from statistics import median
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.ai import (
    detection_settings,
    saved_prints,
    service,
    trial_history,
    trial_runs,
    trial_sample,
    trial_state,
)
from filamentry.ai.contracts import (
    DetectionSource,
    MissReason,
    SavedPrintState,
    Sensitivity,
    TrialKind,
    TrialRunState,
)
from filamentry.ai.models import Trial, TrialPicture, TrialRun, TrialScore
from filamentry.ai.schemas_detection import DetectionBlock, TrialNote
from filamentry.ai.schemas_trials import (
    KindFound,
    MissedPictures,
    SensitivityFigures,
    TrialBlock,
    TrialCounts,
    TrialPage,
    TrialResultOut,
    TrialState,
    TrialView,
)
from filamentry.ai.trial_figures import TrialFigures
from filamentry.ai.trial_intake import Gate
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

_STILL_SAVING = (SavedPrintState.WAITING, SavedPrintState.SAVING)

# Why the switch of an own printer can't be turned on, in the codes of this page.
_SWITCH_BLOCKS = {
    DetectionBlock.TRIAL_NEEDED: TrialBlock.EXAMPLE_ONLY,
    DetectionBlock.AI_OFF: TrialBlock.AI_OFF,
    DetectionBlock.NOT_SET_UP: TrialBlock.NOT_SET_UP,
    DetectionBlock.NO_PICTURE_MODEL: TrialBlock.NO_PICTURE_MODEL,
    DetectionBlock.TEST_FAILED: TrialBlock.NO_PICTURE_MODEL,
    DetectionBlock.NO_CAMERA: TrialBlock.NO_CAMERA,
    DetectionBlock.NO_PRINTER: TrialBlock.NO_PRINTER,
}


def page(session: Session) -> TrialPage:
    with_result = trial_state.with_result(session)
    new = trial_state.new(session)

    return TrialPage(
        with_result=None if with_result is None else view(session, with_result),
        new=None if new is None else view(session, new),
        sample_pictures=len(trial_sample.sample_pictures()),
        has_saved_pictures=any(
            one.pictures and one.state not in _STILL_SAVING
            for one in saved_prints.listed(session).items
        ),
    )


# ── Starting and deleting ───────────────────────────────────────────────────────────────────────
def start_new(session: Session, kind: TrialKind) -> TrialPage:
    """One new trial beside the result. Choosing the same kind again changes nothing.

    Own pictures that were added already stay while the sample pictures are chosen. Choosing own
    pictures again takes away the sample trial that has no result.
    """
    trial_state.hold(session)
    trial_state.require_no_run(session)

    if kind is TrialKind.OWN:
        unused_sample = trial_state.new_of(session, TrialKind.SAMPLE)

        if unused_sample is not None:
            trial_runs.delete_trial(session, unused_sample)

    if trial_state.new_of(session, kind) is None:
        _create(session, kind, trial_state.NEW)

    return page(session)


def _create(session: Session, kind: TrialKind, place: str) -> Trial:
    sensitivity, persistence_s = detection_settings.rule_now(session)
    trial = Trial(
        kind=kind,
        is_example=False,
        place=place,
        # Only the older routes look at these.
        name="",
        status="",
        interval_s=30,
        sensitivity=sensitivity,
        persistence_s=persistence_s,
    )
    session.add(trial)
    session.flush()

    if kind is TrialKind.SAMPLE:
        Gate(session, trial).admit_sample_set()

    return trial


def delete(session: Session, actor: Actor, trial_id: UUID) -> TrialPage:
    """Its pictures and result, for good. Detection stays as it is, and so does another trial."""
    trial_state.hold(session)
    trial = trial_state.get(session, trial_id)
    trial_state.require_no_run(session)
    trial_history.deleted(session, actor, trial)
    trial_runs.delete_trial(session, trial)

    return page(session)


def load_example(session: Session) -> None:
    """With the demo data. A result of the owner is never replaced by the example."""
    trial_state.hold(session)

    if trial_state.with_result(session) is not None:
        return

    trial = _create(session, TrialKind.SAMPLE, trial_state.RESULT)
    trial.is_example = True
    count = len(trial_sample.sample_pictures())
    # Without times: nothing ran here.
    run = TrialRun(
        trial_id=trial.id, state=TrialRunState.FINISHED, sample=True, done=count, total=count
    )
    session.add(run)
    session.flush()
    trial_runs.use_example(session, trial, run)


# ── One trial ───────────────────────────────────────────────────────────────────────────────────
def view(session: Session, trial: Trial) -> TrialView:
    rows = trial_state.in_order(session, trial.id)
    current = trial_state.open_run(session, trial.id)
    result = trial_state.result_run(session, trial.id)
    scores = {} if result is None else trial_state.scores_of(session, result.id)
    is_running = trial_state.is_running(session)

    return TrialView(
        id=trial.id,
        kind=TrialKind(trial.kind),
        is_example=trial.is_example,
        state=_state(current, result),
        counts=_counts(session, rows, result, scores),
        usual_gap_s=_usual_gap_s(rows),
        current_run=None if current is None else trial_runs.run_out(session, current),
        result=None if result is None else _result(session, rows, result, scores),
        expected_run_s=trial_runs.expected_s(
            session, sum(trial_state.takes_part(row) for row in rows)
        ),
        run_blocked_by=trial_runs.blocked_by(session, trial, rows),
        change_blocked_by=TrialBlock.TRIAL_RUNS if is_running else None,
    )


def _state(current: TrialRun | None, result: TrialRun | None) -> TrialState:
    if current is not None:
        is_running = current.state == TrialRunState.RUNNING

        return TrialState.RUNNING if is_running else TrialState.STOPPED

    return TrialState.PREPARING if result is None else TrialState.RESULT


def _counts(
    session: Session,
    rows: Sequence[TrialPicture],
    result: TrialRun | None,
    scores: Mapping[UUID, TrialScore],
) -> TrialCounts:
    """From the labels of now, whatever a run said."""
    persistence_s = detection_settings.settings(session).persistence_s
    labels = trial_state.count(rows, {}, Sensitivity.NORMAL, persistence_s)
    since_result = 0

    if result is not None:
        since_result = sum(
            row.added_after_run_id == result.id
            or (trial_state.takes_part(row) and row.id not in scores)
            for row in rows
        )

    return TrialCounts(
        pictures=len(rows),
        labelled=labels.sent,
        not_labelled=labels.not_labelled,
        skipped=labels.skipped,
        left_out=labels.left_out,
        without_time=sum(row.taken_at is None for row in rows),
        single_problem_pictures=labels.single_problem_pictures,
        failures=len(labels.failures),
        added_since_result=since_result,
    )


def _usual_gap_s(rows: Sequence[TrialPicture]) -> int | None:
    moments = [row.taken_at for row in rows if row.taken_at is not None]
    gaps = [(later - earlier).total_seconds() for earlier, later in pairwise(moments)]

    return round(median(gaps)) if gaps else None


# ── Its result ──────────────────────────────────────────────────────────────────────────────────
def _result(
    session: Session,
    rows: Sequence[TrialPicture],
    run: TrialRun,
    scores: Mapping[UUID, TrialScore],
) -> TrialResultOut:
    persistence_s = detection_settings.settings(session).persistence_s
    in_run = trial_state.in_run(rows, scores)
    counted = {one: trial_state.count(in_run, scores, one, persistence_s) for one in Sensitivity}
    # The same pictures were checked, whatever counts as a problem.
    checked = counted[Sensitivity.NORMAL]
    reasons = Counter(
        MissReason(scores[row.id].reason or MissReason.NOT_RUN)
        for row in in_run
        if trial_state.takes_part(row) and scores[row.id].scores is None
    )
    model = service.status(session).vision_model

    return TrialResultOut(
        run=trial_runs.run_out(session, run),
        checked=checked.checked,
        not_checked=checked.not_checked,
        not_checked_reasons=[
            MissedPictures(reason=reason, count=count) for reason, count in reasons.most_common()
        ],
        figures=[
            _figures(one, figures, _turn_on_blocked_by(session, one))
            for one, figures in counted.items()
        ],
        persistence_s=persistence_s,
        model_changed_since=(
            run.model_version is not None and model is not None and run.model_version != model
        ),
    )


def _figures(
    sensitivity: Sensitivity, figures: TrialFigures, turn_on_blocked_by: TrialBlock | None
) -> SensitivityFigures:
    return SensitivityFigures(
        sensitivity=sensitivity,
        problem_pictures=figures.problem_pictures,
        not_recognised=figures.not_recognised,
        failures=len(figures.failures),
        failures_found=figures.failures_found,
        failures_not_checked=figures.failures_not_checked,
        by_kind=[
            KindFound(kind=kind, failures=failures, found=found)
            for kind, (found, failures) in figures.found_by_kind().items()
        ],
        usual_delay_s=figures.usual_delay_s,
        false_alarms=figures.false_alarm_count,
        fine_s=figures.fine_s,
        false_alarms_per_hour=figures.false_alarms_per_hour,
        turn_on_blocked_by=turn_on_blocked_by,
    )


def _turn_on_blocked_by(session: Session, sensitivity: Sensitivity) -> TrialBlock | None:
    """For the printer that is followed now. The recording needs no AI and no trial."""
    followed = printer.source_state(session)

    if followed.printer_id is None:
        return TrialBlock.NO_PRINTER

    source = DetectionSource.DEMO if followed.kind is SourceKind.DEMO else DetectionSource.OWN
    is_on = detection_settings.switch(session, source).is_on

    if is_on and detection_settings.settings(session).sensitivity == sensitivity:
        return TrialBlock.IN_USE

    block = detection_settings.blocked_by(session, source)

    return None if block is None else _SWITCH_BLOCKS[block]


def note(session: Session) -> TrialNote | None:
    """What Camera detection quotes of the trial with a result."""
    trial = trial_state.with_result(session)
    run = None if trial is None else trial_state.result_run(session, trial.id)

    if trial is None or run is None:
        return None

    settings = detection_settings.settings(session)
    sensitivity = Sensitivity(settings.sensitivity)
    scores = trial_state.scores_of(session, run.id)
    rows = trial_state.in_run(trial_state.in_order(session, trial.id), scores)
    figures = trial_state.count(rows, scores, sensitivity, settings.persistence_s)

    return TrialNote(
        kind=TrialKind(trial.kind),
        is_example=trial.is_example,
        sensitivity=sensitivity,
        failures_found=figures.failures_found,
        failures=len(figures.failures),
        false_alarms=figures.false_alarm_count,
        fine_s=figures.fine_s,
    )
