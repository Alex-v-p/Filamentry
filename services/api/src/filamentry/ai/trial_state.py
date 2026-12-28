"""What every part of the trial reads: which trials there are, their pictures in order, and their
runs. Nothing is changed here."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.ai.contracts import DetectionKind, Sensitivity, TrialKind, TrialRunState
from filamentry.ai.detection_rules import THRESHOLDS
from filamentry.ai.models import Trial, TrialPicture, TrialRun, TrialScore
from filamentry.ai.trial_figures import (
    PICTURE_S,
    Fine,
    Label,
    TrialFigures,
    trial_figures,
)
from filamentry.ai.trial_figures import TrialPicture as CountedPicture
from filamentry.core.errors import ConflictError, NotFoundError

RESULT = "result"
NEW = "new"

TRIAL_RUNS = "trial_runs"
SAMPLE_PICTURES = "sample_pictures"

_OPEN = (TrialRunState.RUNNING, TrialRunState.STOPPED)
_LOCK_ID = int.from_bytes(hashlib.sha256(b"ai:trials").digest()[:8], signed=True)


def hold(session: Session) -> None:
    """One change to the trials at a time, until the transaction ends. Not for reading, and not for
    storing what a run finds: labels are saved meanwhile."""
    session.execute(select(func.pg_advisory_xact_lock(_LOCK_ID)))


# ── Trials ──────────────────────────────────────────────────────────────────────────────────────
def get(session: Session, trial_id: UUID) -> Trial:
    trial = session.get(Trial, trial_id, populate_existing=True)

    # Without a place it is a trial of the older routes.
    if trial is None or trial.place is None:
        raise NotFoundError("This trial does not exist.")

    return trial


def get_own(session: Session, trial_id: UUID) -> Trial:
    """For every change to pictures or labels: the sample pictures belong to the app."""
    trial = get(session, trial_id)

    if trial.kind != TrialKind.OWN:
        raise ConflictError("The sample pictures can't be changed.", code=SAMPLE_PICTURES)

    return trial


def with_result(session: Session) -> Trial | None:
    return session.scalars(select(Trial).where(Trial.place == RESULT)).one_or_none()


def new_of(session: Session, kind: TrialKind) -> Trial | None:
    return session.scalars(
        select(Trial).where(Trial.place == NEW, Trial.kind == kind)
    ).one_or_none()


def new(session: Session) -> Trial | None:
    """Own pictures wait while a sample trial goes on, so that one comes first."""
    return new_of(session, TrialKind.SAMPLE) or new_of(session, TrialKind.OWN)


# ── Runs ────────────────────────────────────────────────────────────────────────────────────────
def is_running(session: Session) -> bool:
    found = session.scalar(
        select(TrialRun.id).where(TrialRun.state == TrialRunState.RUNNING).limit(1)
    )

    return found is not None


def require_no_run(session: Session) -> None:
    if is_running(session):
        raise ConflictError("Wait until the trial is ready, or cancel it.", code=TRIAL_RUNS)


def open_run(session: Session, trial_id: UUID) -> TrialRun | None:
    """The one that goes on, or stopped and can go on."""
    return session.scalars(
        select(TrialRun)
        .where(TrialRun.trial_id == trial_id, TrialRun.state.in_(_OPEN))
        .order_by(TrialRun.created_at.desc(), TrialRun.id.desc())
        .limit(1)
    ).one_or_none()


def result_run(session: Session, trial_id: UUID) -> TrialRun | None:
    """The newest finished one. The example has no times: nothing ran here."""
    return session.scalars(
        select(TrialRun)
        .where(TrialRun.trial_id == trial_id, TrialRun.state == TrialRunState.FINISHED)
        .order_by(TrialRun.finished_at.desc().nulls_last(), TrialRun.id.desc())
        .limit(1)
    ).one_or_none()


def scores_of(session: Session, run_id: UUID) -> dict[UUID, TrialScore]:
    rows = session.scalars(select(TrialScore).where(TrialScore.run_id == run_id))

    return {row.picture_id: row for row in rows}


# ── Pictures ────────────────────────────────────────────────────────────────────────────────────
def in_order(session: Session, trial_id: UUID) -> list[TrialPicture]:
    """By the time they were taken; those that don't say it come after, by name.

    ``position`` counts only for the sample pictures, which have an order of their own.
    """
    rows = session.scalars(
        select(TrialPicture).where(
            TrialPicture.trial_id == trial_id, TrialPicture.removed_at.is_(None)
        )
    ).all()

    return sorted(rows, key=_place)


def _place(row: TrialPicture) -> tuple[float, int, list[tuple[int, str]], UUID]:
    taken_at = float("inf") if row.taken_at is None else row.taken_at.timestamp()

    return taken_at, row.position, _name_parts(row.file_name or ""), row.id


def _name_parts(name: str) -> list[tuple[int, str]]:
    """``cam-2`` comes before ``cam-10``."""
    return [
        (int(digits), "") if digits else (-1, text)
        for digits, text in re.findall(r"([0-9]{1,18})|([^0-9]+)", name.casefold())
    ]


def takes_part(row: TrialPicture) -> bool:
    """Whether it goes to the model."""
    return row.label is not None and not row.skipped and not row.left_out


def label_of(row: TrialPicture) -> Label | None:
    if row.label is None:
        return None

    return Fine.NOTHING_WRONG if row.label == Fine.NOTHING_WRONG else DetectionKind(row.label)


# ── Counting ────────────────────────────────────────────────────────────────────────────────────
def in_run(rows: Sequence[TrialPicture], scores: Mapping[UUID, TrialScore]) -> list[TrialPicture]:
    """Without those that would take part now but weren't in that run: they weren't "not
    checked" either."""
    return [row for row in rows if row.id in scores or not takes_part(row)]


def count(
    rows: Sequence[TrialPicture],
    scores: Mapping[UUID, TrialScore],
    sensitivity: Sensitivity,
    persistence_s: int,
) -> TrialFigures:
    """The positions in the answer are those in ``rows``."""
    return trial_figures(
        _counted(rows, scores), limit=THRESHOLDS[sensitivity], persistence_s=persistence_s
    )


def _counted(
    rows: Sequence[TrialPicture], scores: Mapping[UUID, TrialScore]
) -> list[CountedPicture]:
    counted = []
    at_s = -float(PICTURE_S)

    for row in rows:
        at_s = at_s + PICTURE_S if row.taken_at is None else row.taken_at.timestamp()
        found = scores[row.id].scores if row.id in scores else None
        counted.append(
            CountedPicture(
                at_s=at_s,
                label=label_of(row),
                scores=(
                    None if found is None else {kind: float(found[kind]) for kind in DetectionKind}
                ),
                skipped=row.skipped,
                left_out=row.left_out,
            )
        )

    return counted
