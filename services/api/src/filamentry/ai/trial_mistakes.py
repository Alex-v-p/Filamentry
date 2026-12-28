"""What detection got wrong in a trial, row by row (docs/design/D7.md, "What one row on C27 stands
for"). A row holds exactly its own pictures."""

from collections import Counter
from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.ai import detection_settings, trial_pictures, trial_sample, trial_state
from filamentry.ai.contracts import DetectionKind, MissReason, Sensitivity, TrialKind, TrialLabel
from filamentry.ai.models import TrialPicture, TrialScore
from filamentry.ai.schemas_trials import DetectionSaid, MistakeSort, TrialMistake, TrialMistakes
from filamentry.ai.trial_figures import Failure, FalseAlarm
from filamentry.core.errors import NotFoundError


def listed(
    session: Session,
    trial_id: UUID,
    sensitivity: Sensitivity,
    show: MistakeSort | None,
    *,
    limit: int,
    offset: int,
) -> TrialMistakes:
    """Missed failures first, then false alarms, each by time."""
    trial = trial_state.get(session, trial_id)
    run = trial_state.result_run(session, trial.id)

    if run is None:
        raise NotFoundError("This trial has no result yet.", code="no_result")

    in_order = trial_state.in_order(session, trial.id)
    places = {row.id: place for place, row in enumerate(in_order)}
    scores = trial_state.scores_of(session, run.id)
    rows = trial_state.in_run(in_order, scores)
    persistence_s = detection_settings.settings(session).persistence_s
    figures = trial_state.count(rows, scores, sensitivity, persistence_s)
    missed = [failure for failure in figures.failures if not failure.is_found]
    chosen: list[Failure | FalseAlarm] = []

    if show is not MistakeSort.FALSE_ALARM:
        chosen += missed

    if show is not MistakeSort.MISSED:
        chosen += figures.false_alarms

    is_sample = trial.kind == TrialKind.SAMPLE

    return TrialMistakes(
        items=[
            _mistake(one, [rows[place] for place in one.pictures], scores, places, is_sample)
            for one in chosen[offset : offset + limit]
        ],
        total=len(chosen),
        limit=limit,
        offset=offset,
        sensitivity=sensitivity,
        missed=len(missed),
        false_alarms=len(figures.false_alarms),
    )


def _mistake(
    one: Failure | FalseAlarm,
    rows: Sequence[TrialPicture],
    scores: Mapping[UUID, TrialScore],
    places: Mapping[UUID, int],
    is_sample: bool,
) -> TrialMistake:
    said, said_kind, said_in = _said(one) if isinstance(one, Failure) else (None, None, None)
    reasons = Counter(scores[row.id].reason for row in rows if scores[row.id].reason)
    reason = reasons.most_common(1)[0][0] if reasons else None

    return TrialMistake(
        sort=MistakeSort.MISSED if isinstance(one, Failure) else MistakeSort.FALSE_ALARM,
        kind=one.kind,
        # In the order in which they come up, each once.
        labels=[TrialLabel(label) for label in dict.fromkeys(row.label for row in rows) if label],
        pictures=[trial_pictures.shown(row, places[row.id]) for row in rows],
        not_checked=sum(scores[row.id].scores is None for row in rows),
        not_checked_reason=None if reason is None else MissReason(reason),
        said=said,
        said_kind=said_kind,
        said_in=said_in,
        explanation=_explanation(rows) if is_sample else None,
    )


def _said(failure: Failure) -> tuple[DetectionSaid, DetectionKind | None, int | None]:
    """The first that applies (C28.37), with the problem and the number of pictures it is about."""
    if failure.other_kinds:
        kind, count = max(failure.other_kinds.items(), key=lambda one: one[1])

        return DetectionSaid.OTHER_PROBLEM, kind, count

    if failure.recognised:
        return DetectionSaid.TOO_SHORT, failure.kind, failure.recognised

    if not failure.checked:
        return DetectionSaid.NOTHING_CHECKED, None, None

    if failure.checked < len(failure.pictures):
        return DetectionSaid.PARTLY_CHECKED, None, failure.checked

    return DetectionSaid.NOTHING_WRONG, None, None


def _explanation(rows: Sequence[TrialPicture]) -> str | None:
    known = trial_sample.explanations()

    return next((known[row.file_name] for row in rows if row.file_name in known), None)
