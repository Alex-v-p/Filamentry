"""What the AI settings show: the switches with what works, the node, the latest runs, one run.

Only codes, things and numbers. The question, notes and texts of a model never get here.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.orm import Session

from filamentry.ai import node_test, runs, sample_scope, service
from filamentry.ai.contracts import (
    AiState,
    ChangeState,
    DetectionSource,
    ProposalStatus,
    RunItemState,
    RunStarter,
    RunStatus,
    SampleStatus,
    SuggestionState,
    TrialRunState,
)
from filamentry.ai.models import (
    Controls,
    DetectionSample,
    DetectionSwitch,
    DetectionWatch,
    Health,
    LibraryChange,
    Proposal,
    Run,
    RunItem,
    Suggestion,
    TrialRun,
)
from filamentry.ai.providers import is_node_set_up
from filamentry.ai.schemas import (
    AiBlock,
    AiNode,
    AiPart,
    AiPartState,
    AiSettingsPage,
    LatestRuns,
    RunButton,
    RunDetails,
    RunItemOut,
    RunResultLink,
    RunRow,
    RunSort,
    RunSubject,
    UsedThings,
)
from filamentry.core.errors import NotFoundError
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintAnswers, SourceKind

WAITING_SHOWN = 20
RECENT_SHOWN = 4

# The names of the switches on the page -> the columns of ``Controls``.
SETTING_COLUMNS = {
    "ai_on": "enabled",
    "answers_on": "ask_enabled",
    "tags_on": "tags_enabled",
    "descriptions_on": "summaries_enabled",
    "meaning_on": "meaning_on",
    "sample_ai_on": "sample_ai_on",
    "tags_for_new_models": "auto_generate",
    "accept_ai_tags": "auto_accept_tags",
    "queue_limit": "queue_limit",
    "run_timeout_s": "run_timeout_s",
    "background_expiry_s": "background_expiry_s",
}

_SORT = {
    "ask": RunSort.QUESTION,
    "tags": RunSort.TAGS,
    "summaries": RunSort.DESCRIPTION,
    runs.COMPARING: RunSort.MEANING,
}
_FEATURE_OF_PART = {
    AiPart.ANSWERS: "ask",
    AiPart.TAGS: "tags",
    AiPart.DESCRIPTIONS: "summaries",
    AiPart.MEANING: "meaning",
    AiPart.DETECTION: "detection",
}


# ── The settings ────────────────────────────────────────────────────────────────────────────────
def settings_page(session: Session) -> AiSettingsPage:
    row = service.controls(session)
    values = {name: getattr(row, column) for name, column in SETTING_COLUMNS.items()}
    # A node that was set up later ends the sample AI, whatever was saved before.
    values["sample_ai_on"] = sample_scope.is_on(session, row)
    values["ai_on"] = row.enabled and (is_node_set_up() or values["sample_ai_on"])

    return AiSettingsPage(
        **values,
        version=row.version,
        parts=_parts(session, row),
        node=_node(session, row),
        has_sample_ai=sample_scope.exists(session),
        ai_saved_on=row.enabled,
    )


def _node(session: Session, row: Controls) -> AiNode:
    settings = get_settings()
    is_set_up = is_node_set_up()
    has_sample = sample_scope.is_on(session, row)
    health = session.get(Health, service.SINGLE_ROW)
    # What was found out about the node before it was taken away says nothing any more.
    known = health if is_set_up else None

    if not is_set_up and not has_sample:
        state = AiState.NOT_CONFIGURED
    elif not row.enabled:
        state = AiState.SWITCHED_OFF
    elif has_sample:
        state = AiState.READY
    elif known is None or known.state == AiState.SWITCHED_OFF:
        # Not checked since AI was turned on again.
        state = AiState.UNKNOWN
    else:
        state = AiState(known.state)

    return AiNode(
        name="Sample AI" if has_sample else settings.ai_display_name,
        state=state,
        state_since=known.state_since if known and known.state == state else None,
        checked_at=known.checked_at if known else None,
        text_model=settings.ai_text_model if is_set_up else None,
        picture_model=settings.ai_vision_model if is_set_up else None,
        embedding_model=settings.ai_embedding_model if is_set_up else None,
        test=node_test.last_test(known),
    )


def _parts(session: Session, row: Controls) -> list[AiPartState]:
    source = printer.source_state(session).kind

    return [
        AiPartState(
            part=part,
            is_on=_is_detection_on(session, source)
            if part is AiPart.DETECTION
            else bool(getattr(row, service.SWITCHES[feature])),
            # The findings of the recording come with it: they need no AI at all (D7).
            blocked_by=None
            if part is AiPart.DETECTION and source is SourceKind.DEMO
            else blocked_by(session, row, feature),
        )
        for part, feature in _FEATURE_OF_PART.items()
    ]


def _is_detection_on(session: Session, source: SourceKind) -> bool:
    """On from the start for the recording, off for an own printer. The two share no switch."""
    of = DetectionSource.DEMO if source is SourceKind.DEMO else DetectionSource.OWN
    switch = session.get(DetectionSwitch, str(of))

    return switch.is_on if switch else source is SourceKind.DEMO


def blocked_by(session: Session, row: Controls, feature: str) -> AiBlock | None:
    """Why this can't work now, whatever its own switch says. The weightiest reason."""
    settings = get_settings()

    if sample_scope.is_on(session, row):
        if not row.enabled:
            return AiBlock.AI_OFF

        return AiBlock.SAMPLE_ONLY if feature == "detection" else None

    if not is_node_set_up():
        return AiBlock.NOT_SET_UP

    if not row.enabled:
        return AiBlock.AI_OFF

    health = session.get(Health, service.SINGLE_ROW)
    state = health.state if health else AiState.UNKNOWN

    if state == AiState.REFUSED:
        return AiBlock.NOT_ALLOWED

    if feature == "detection" and not settings.ai_vision_model:
        return AiBlock.NO_PICTURE_MODEL

    if feature == "meaning" and not settings.ai_embedding_model:
        return AiBlock.NOT_SET_UP

    if state == AiState.UNREACHABLE:
        return AiBlock.NO_ANSWER

    return AiBlock.TEST_FAILED if service.failed_step(session, feature) else None


# ── Rows ────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Around:
    """What the rows need beside their runs, read once for all of them."""

    subjects: dict[UUID, RunSubject]
    done: Counter[UUID]
    total: Counter[UUID]
    places: dict[UUID, int]
    blocks: dict[str, AiBlock | None]


def _around(session: Session, shown: Sequence[Run]) -> _Around:
    done: Counter[UUID] = Counter()
    total: Counter[UUID] = Counter()
    only_model: dict[UUID, UUID] = {}

    for item in session.scalars(select(RunItem).where(RunItem.run_id.in_([r.id for r in shown]))):
        total[item.run_id] += 1
        done[item.run_id] += item.state == RunItemState.DONE
        only_model[item.run_id] = item.model_id

    asked_about = {run.id: runs.subject_model_id(run) for run in shown}

    for run_id, model_id in only_model.items():
        if total[run_id] == 1:
            asked_about[run_id] = asked_about[run_id] or model_id

    named = models_by_id(session, [one for one in asked_about.values() if one])
    row = service.controls(session)

    return _Around(
        subjects={
            run_id: named[model_id]
            for run_id, model_id in asked_about.items()
            if model_id is not None and model_id in named
        },
        done=done,
        total=total,
        places={run.id: place for place, run in enumerate(runs.waiting_runs(session), start=1)},
        blocks={
            feature: blocked_by(session, row, feature) for feature in {run.feature for run in shown}
        },
    )


def models_by_id(session: Session, model_ids: Iterable[UUID]) -> dict[UUID, RunSubject]:
    """By the name they have now. One that is gone is left out."""
    return {
        one.id: RunSubject(kind="model", id=one.id, name=one.name, is_demo=one.is_demo)
        for one in library.model_summaries(session, list(dict.fromkeys(model_ids)))
    }


def _button(run: Run, around: _Around) -> RunButton:
    if run.status in runs.OPEN:
        return RunButton.CANCEL

    if 0 < around.done[run.id] < around.total[run.id]:
        return RunButton.CONTINUE

    # The text of an old question is gone, so there is nothing to ask again.
    is_forgotten = run.feature == "ask" and run.kept_until is None

    if run.status in runs.UNSUCCESSFUL and not is_forgotten:
        return RunButton.TRY_AGAIN

    return RunButton.DETAILS


# A node that doesn't answer is no reason: the new run waits for it.
_KEEPS_FROM_TRYING = (
    AiBlock.AI_OFF,
    AiBlock.NOT_SET_UP,
    AiBlock.NOT_ALLOWED,
    AiBlock.TEST_FAILED,
)


def _stop_reason(run: Run) -> str | None:
    if run.error_code:
        return run.error_code

    return runs.StopReason.CANCELLED if run.status == RunStatus.CANCELLED else None


def _row(run: Run, around: _Around) -> RunRow:
    button = _button(run, around)
    block = around.blocks[run.feature]
    needs_ai = button in (RunButton.TRY_AGAIN, RunButton.CONTINUE)
    total = around.total[run.id]

    return RunRow(
        id=run.id,
        sort=_SORT[run.feature],
        status=RunStatus(run.status),
        subject=around.subjects.get(run.id),
        asked_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        place=around.places.get(run.id),
        done=around.done[run.id] if total else None,
        total=total or None,
        stop_reason=_stop_reason(run),
        button=button,
        button_off=block if needs_ai and block in _KEEPS_FROM_TRYING else None,
        sample=run.sample,
    )


def rows_of(session: Session, shown: Sequence[Run]) -> list[RunRow]:
    around = _around(session, shown)

    return [_row(run, around) for run in shown]


def row_of(session: Session, run: Run) -> RunRow:
    return rows_of(session, [run])[0]


# ── Latest runs ─────────────────────────────────────────────────────────────────────────────────
def latest_runs(session: Session, *, all_waiting: bool = False) -> LatestRuns:
    """Every running one, those that wait in their order, those that turning AI off just stopped,
    then the newest others of every kind."""
    running = session.scalars(
        select(Run).where(Run.status == RunStatus.RUNNING).order_by(Run.created_at, Run.id)
    ).all()
    waiting = runs.waiting_runs(session)
    stopped: Sequence[Run] = []

    if not service.controls(session).enabled:
        stopped = session.scalars(
            select(Run)
            .where(Run.status == RunStatus.CANCELLED, Run.error_code == runs.StopReason.AI_OFF)
            .order_by(Run.finished_at.desc(), Run.created_at, Run.id)
            .limit(WAITING_SHOWN)
        ).all()

    others = session.scalars(
        select(Run)
        .where(Run.status.not_in(runs.OPEN), Run.id.not_in([run.id for run in stopped]))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(RECENT_SHOWN)
    ).all()
    trials = _trial_rows(session)
    recent = [
        *rows_of(session, others),
        *(row for row in trials if row.status is not RunStatus.RUNNING),
        *_camera_rows(session),
    ]
    recent.sort(key=lambda row: row.asked_at, reverse=True)

    return LatestRuns(
        running=[
            *rows_of(session, running),
            *(row for row in trials if row.status is RunStatus.RUNNING),
        ],
        waiting=rows_of(session, waiting if all_waiting else waiting[:WAITING_SHOWN]),
        waiting_total=len(waiting),
        stopped_by_ai_off=rows_of(session, stopped),
        recent=recent[:RECENT_SHOWN],
    )


def _looks(is_counted: ColumnElement[bool]) -> ColumnElement[int]:
    return func.sum(case((is_counted, DetectionSample.looks), else_=0))


def _camera_rows(session: Session) -> list[RunRow]:
    """One row per print: "Checked 51 pictures". The recording has no real detector, so it makes
    none (D7)."""
    began_at = func.min(DetectionSample.created_at)
    counted = session.execute(
        select(
            DetectionSample.attempt_id,
            began_at,
            func.max(DetectionSample.created_at),
            _looks(DetectionSample.status == SampleStatus.CHECKED),
            _looks(DetectionSample.status != SampleStatus.NOT_COUNTED),
            func.bool_or(DetectionSample.sample_output),
        )
        .where(DetectionSample.simulated.is_(False))
        .group_by(DetectionSample.attempt_id)
        .having(_looks(DetectionSample.status == SampleStatus.CHECKED) > 0)
        .order_by(began_at.desc())
        .limit(RECENT_SHOWN)
    ).all()
    attempt_ids = [row[0] for row in counted]
    prints = printer.print_answers(session, attempt_ids)
    going_on = set(
        session.scalars(
            select(DetectionWatch.attempt_id).where(
                DetectionWatch.attempt_id.in_(attempt_ids), DetectionWatch.ended_at.is_(None)
            )
        )
    )

    return [
        RunRow(
            id=None,
            sort=RunSort.CAMERA_CHECKS,
            status=RunStatus.RUNNING if attempt_id in going_on else RunStatus.SUCCEEDED,
            subject=_print_subject(prints.get(attempt_id)),
            asked_at=first_at,
            started_at=first_at,
            finished_at=None if attempt_id in going_on else last_at,
            place=None,
            done=checked,
            total=expected,
            stop_reason=None,
            button=RunButton.DETAILS,
            button_off=None,
            sample=sample,
        )
        for attempt_id, first_at, last_at, checked, expected, sample in counted
    ]


def _print_subject(answers: PrintAnswers | None) -> RunSubject | None:
    if answers is None:
        return None

    return RunSubject(
        kind="print",
        id=answers.attempt_id,
        name=answers.name or "",
        is_demo=answers.simulated,
    )


_TRIAL_STATUS = {
    TrialRunState.RUNNING: RunStatus.RUNNING,
    TrialRunState.STOPPED: RunStatus.FAILED,
    TrialRunState.FINISHED: RunStatus.SUCCEEDED,
    TrialRunState.CANCELLED: RunStatus.CANCELLED,
}


def _trial_rows(session: Session) -> list[RunRow]:
    """A trial is started, cancelled and continued on its own page, so its row only leads there."""
    newest = session.scalars(
        select(TrialRun)
        # The finished example was never run.
        .where(or_(TrialRun.state != TrialRunState.FINISHED, TrialRun.started_at.is_not(None)))
        .order_by((TrialRun.state == TrialRunState.RUNNING).desc(), TrialRun.created_at.desc())
        .limit(RECENT_SHOWN + 1)
    )

    return [_trial_row(trial) for trial in newest]


def _trial_row(trial: TrialRun) -> RunRow:
    return RunRow(
        id=trial.id,
        sort=RunSort.TRIAL,
        status=_TRIAL_STATUS[TrialRunState(trial.state)],
        subject=None,
        asked_at=trial.created_at,
        started_at=trial.started_at,
        finished_at=trial.finished_at,
        place=None,
        done=trial.done,
        total=trial.total,
        stop_reason=trial.stop_reason,
        button=RunButton.DETAILS,
        button_off=None,
        sample=trial.sample,
    )


# ── One run ─────────────────────────────────────────────────────────────────────────────────────
def details(session: Session, run_id: UUID) -> RunDetails:
    run = session.get(Run, run_id)

    if run is None:
        return _trial_details(session, run_id)

    items = runs.items_of(session, run_id)
    names = models_by_id(session, [item.model_id for item in items])

    return RunDetails(
        **row_of(session, run).model_dump(),
        model_name=run.model_name,
        started_by=RunStarter(run.started_by) if run.started_by else None,
        drops_at=run.expires_at if run.status == RunStatus.QUEUED else None,
        took_s=_took_s(run.started_at, run.finished_at),
        used=_used(run),
        items=[
            RunItemOut(
                model_id=item.model_id,
                name=names[item.model_id].name if item.model_id in names else None,
                state=RunItemState(item.state),
                reason=item.reason,
            )
            for item in items
        ],
        came_of_it=_came_of_it(session, run_id),
        result=_result(session, run),
        first_try_id=run.retry_of,
    )


def _trial_details(session: Session, run_id: UUID) -> RunDetails:
    trial = session.get(TrialRun, run_id)

    if trial is None:
        raise NotFoundError("This AI run does not exist.")

    return RunDetails(
        **_trial_row(trial).model_dump(),
        model_name=trial.model_version,
        started_by=RunStarter.OWNER,
        drops_at=None,
        took_s=_took_s(trial.started_at, trial.finished_at),
        used=[UsedThings(kind="picture", count=trial.total)],
        items=[],
        came_of_it=None,
        result=None,
        first_try_id=None,
    )


def _took_s(started_at: datetime | None, finished_at: datetime | None) -> int | None:
    if started_at is None or finished_at is None:
        return None

    return round((finished_at - started_at).total_seconds())


def _used(run: Run) -> list[UsedThings]:
    """``Run.inputs`` holds lists of IDs, such as ``revision_ids``: only how many there are."""
    return [
        UsedThings(kind=name.removesuffix("_ids"), count=len(ids))
        for name, ids in run.inputs.items()
        if name.endswith("_ids") and isinstance(ids, list) and ids
    ]


_WAITS = {ProposalStatus.PENDING, SuggestionState.OPEN, ChangeState.OPEN, ChangeState.SAVING}
_TAKEN = {ProposalStatus.ACCEPTED, SuggestionState.ACCEPTED, SuggestionState.CHANGED}


def _came_of_it(session: Session, run_id: UUID) -> str | None:
    """A code. None: it proposed nothing, or what it proposed was replaced by a newer run."""
    change = session.scalar(select(LibraryChange.state).where(LibraryChange.run_id == run_id))

    if change is not None:
        return "not_decided" if change in _WAITS else change

    states = {
        *session.scalars(select(Suggestion.state).where(Suggestion.run_id == run_id)),
        *session.scalars(select(Proposal.status).where(Proposal.run_id == run_id)),
    }

    if states & _WAITS:
        return "not_decided"

    if states & _TAKEN:
        return "accepted"

    return "rejected" if ProposalStatus.REJECTED in states else None


def _result(session: Session, run: Run) -> RunResultLink | None:
    """What "Show result" opens. None: there is no result, or it is no longer kept."""
    if run.feature == "tags":
        made = select(Suggestion.id).where(Suggestion.run_id == run.id).limit(1)
        older = select(Proposal.id).where(Proposal.run_id == run.id).limit(1)
        has_tags = session.scalar(made) or session.scalar(older)

        return RunResultLink.TAGS if has_tags else None

    if run.feature == "summaries":
        text = select(Proposal.id).where(Proposal.run_id == run.id).limit(1)

        return RunResultLink.DESCRIPTION if session.scalar(text) else None

    if run.feature != "ask" or run.result is None or run.status != RunStatus.SUCCEEDED:
        return None

    if session.scalar(select(LibraryChange.id).where(LibraryChange.run_id == run.id)):
        return RunResultLink.CHANGE

    is_filters = run.result.get("outcome") == "filters" or any(
        run.result.get(name) for name in ("library_filter", "plate_filter")
    )

    return RunResultLink.FILTERS if is_filters else RunResultLink.ANSWER
