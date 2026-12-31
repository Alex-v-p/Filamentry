"""What the ai module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. What a node of the
owner made about a sample model is a real record and stays (D8, "Samples beside your own"). So does
its trial over the sample pictures, which belong to the app (D7). Only the example and what the
sample AI ran go.

Pictures: the rows go here, in the transaction of the caller. A file that no row names goes in the
next clean-up, so a removal that fails half-way loses nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.ai import detection_demo, detection_print
from filamentry.ai.contracts import RunStatus
from filamentry.ai.models import (
    Controls,
    DetectionChange,
    DetectionReport,
    DetectionSample,
    DetectionWatch,
    LibraryChange,
    Proposal,
    Run,
    SavedPicture,
    SavedPrint,
    Suggestion,
    Trial,
    TrialPicture,
    TrialRun,
)
from filamentry.ai.pictures import PictureOrigin
from filamentry.core.jobs import request_cancel


@dataclass(frozen=True)
class DemoAi:
    """What goes with the demo data."""

    runs: int  # by the sample AI
    suggestions: int
    trials: int
    checked_prints: int


def _sample_runs() -> Select[UUID]:
    return select(Run.id).where(Run.sample)


def _checked_demo_prints(session: Session) -> Select[UUID]:
    """The recording gets no looks of its own, only the moments when checking went on or off."""
    return select(DetectionChange.attempt_id).where(
        DetectionChange.attempt_id.in_(detection_print.demo_prints(session)),
        DetectionChange.stopped_by.is_(None),
    )


def _demo_trials() -> Select[UUID]:
    """The example and what the sample AI ran, unless the owner's node ran it too."""
    by_sample_ai = select(TrialRun.trial_id).where(TrialRun.sample)
    by_own_node = select(TrialRun.trial_id).where(TrialRun.sample.is_(False))

    return select(Trial.id).where(
        or_(Trial.is_example, Trial.id.in_(by_sample_ai)), Trial.id.not_in(by_own_node)
    )


def _count(session: Session, rows: Select[UUID]) -> int:
    return session.scalar(select(func.count()).select_from(rows.distinct().subquery())) or 0


def count_demo(session: Session) -> DemoAi:
    return DemoAi(
        runs=_count(session, _sample_runs()),
        suggestions=_count(session, select(Suggestion.id).where(Suggestion.sample))
        + _count(session, select(Proposal.id).where(Proposal.sample)),
        trials=_count(session, _demo_trials()),
        checked_prints=_count(session, _checked_demo_prints(session)),
    )


def remove_demo(session: Session) -> None:
    """Before the printer module removes its part: that knows which prints are of the demo."""
    # A fresh demo starts with the sample AI off.
    session.execute(
        update(Controls)
        .where(Controls.sample_ai_on)
        .values(sample_ai_on=False, version=Controls.version + 1)
    )
    _remove_sample_output(session)
    _remove_recorded_checks(session)
    _remove_trials(session)
    session.flush()


def _remove_sample_output(session: Session) -> None:
    sample_runs = session.scalars(select(Run).where(Run.sample).with_for_update()).all()
    _cancel_jobs(
        session,
        [run.job_id for run in sample_runs if run.status in (RunStatus.QUEUED, RunStatus.RUNNING)],
    )
    run_ids = [run.id for run in sample_runs]

    for table in (LibraryChange, Suggestion, Proposal):
        session.execute(delete(table).where(table.run_id.in_(run_ids)))

    # Those that came with the demo data have no run.
    session.execute(delete(Suggestion).where(Suggestion.sample))
    session.execute(delete(Run).where(Run.id.in_(run_ids)))


def _remove_recorded_checks(session: Session) -> None:
    recorded_looks = select(DetectionSample.attempt_id).where(DetectionSample.simulated)
    attempt_ids = {
        *detection_print.demo_prints(session),
        # Of an earlier version, which did note looks at the recording.
        *session.scalars(recorded_looks),
    }
    detection_demo.remove_demo(session, attempt_ids)

    for table in (DetectionReport, DetectionWatch, DetectionSample):
        session.execute(delete(table).where(table.attempt_id.in_(attempt_ids)))

    recorded = select(SavedPicture.saved_print_id).where(
        SavedPicture.origin == PictureOrigin.RECORDING
    )
    session.execute(
        delete(SavedPrint).where(
            or_(SavedPrint.id.in_(recorded), SavedPrint.attempt_id.in_(attempt_ids))
        )
    )


def _remove_trials(session: Session) -> None:
    trial_ids = session.scalars(_demo_trials()).all()
    _cancel_jobs(
        session,
        session.scalars(select(TrialRun.job_id).where(TrialRun.sample)).all(),
    )
    session.execute(delete(Trial).where(Trial.id.in_(trial_ids)))

    # What is left was run by the owner's node, and only that is kept of it.
    session.execute(delete(TrialRun).where(TrialRun.sample))
    session.execute(update(Trial).where(Trial.is_example).values(is_example=False))

    # Never in a trial of the owner, but if one got there it goes as well.
    session.execute(delete(TrialPicture).where(TrialPicture.origin == PictureOrigin.RECORDING))


def _cancel_jobs(session: Session, job_ids: Sequence[UUID | None]) -> None:
    for job_id in job_ids:
        if job_id is not None:
            request_cancel(session, job_id)
