"""What the ai module has of the demo data: counting it and taking it away.

No history entry: the demo module writes one for loading and removing as a whole. What a node of the
owner made about a sample model is a real record and stays (D8, "Samples beside your own").

Pictures: the rows go here, in the transaction of the caller. A file that no row names goes in the
next clean-up, so a removal that fails half-way loses nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.orm import Session

from filamentry.ai.contracts import DetectionSource, RunStatus, TrialKind
from filamentry.ai.models import (
    Controls,
    DetectionChange,
    DetectionReport,
    DetectionSample,
    DetectionSwitch,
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


# None of these comes from the printer or the files of the owner.
_DEMO_ORIGINS = (PictureOrigin.RECORDING, PictureOrigin.SAMPLE_SET)


def _sample_runs() -> Select[UUID]:
    return select(Run.id).where(Run.sample)


def _demo_attempts() -> Select[UUID]:
    return select(DetectionSample.attempt_id).where(DetectionSample.simulated)


def _demo_trials() -> Select[UUID]:
    """The example, and trials of the sample pictures."""
    return select(Trial.id).where(or_(Trial.is_example, Trial.kind == TrialKind.SAMPLE))


def _count(session: Session, rows: Select[UUID]) -> int:
    return session.scalar(select(func.count()).select_from(rows.distinct().subquery())) or 0


def count_demo(session: Session) -> DemoAi:
    return DemoAi(
        runs=_count(session, _sample_runs()),
        suggestions=_count(session, select(Suggestion.id).where(Suggestion.sample))
        + _count(session, select(Proposal.id).where(Proposal.sample)),
        trials=_count(session, _demo_trials()),
        checked_prints=_count(session, _demo_attempts()),
    )


def remove_demo(session: Session) -> None:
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

    session.execute(delete(Run).where(Run.id.in_(run_ids)))


def _remove_recorded_checks(session: Session) -> None:
    attempt_ids = session.scalars(_demo_attempts().distinct()).all()

    for table in (DetectionReport, DetectionChange, DetectionWatch, DetectionSample):
        session.execute(delete(table).where(table.attempt_id.in_(attempt_ids)))

    # Loaded anew, detection of the recording is on again (D7).
    session.execute(delete(DetectionSwitch).where(DetectionSwitch.source == DetectionSource.DEMO))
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
        session.scalars(select(TrialRun.job_id).where(TrialRun.trial_id.in_(trial_ids))).all(),
    )
    session.execute(delete(Trial).where(Trial.id.in_(trial_ids)))
    # Never in a trial of the owner, but if one got there it goes as well.
    session.execute(delete(TrialPicture).where(TrialPicture.origin.in_(_DEMO_ORIGINS)))


def _cancel_jobs(session: Session, job_ids: Sequence[UUID | None]) -> None:
    for job_id in job_ids:
        if job_id is not None:
            request_cancel(session, job_id)
