"""Detection coverage, evidence pictures and the trial on stored frames."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from filamentry.ai import detection_status, frames, service, trials
from filamentry.ai.contracts import DetectionKind, Feature, ProviderKind
from filamentry.ai.models import DetectionSample, Trial
from filamentry.ai.schemas import CoverageOut, DetectionOut, SampleOut, TrialCreate, TrialOut
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.printer import service as printer

router = APIRouter()


@router.get("/detection")
def get_detection(session: SessionDep) -> DetectionOut:
    status = service.status(session)
    attempts = []

    for attempt in printer.active_attempts(session):
        coverage = detection_status.coverage(session, attempt.attempt_id)
        attempts.append(
            CoverageOut(
                attempt_id=attempt.attempt_id,
                printer_id=attempt.printer_id,
                label=attempt.label,
                verdict=coverage.verdict,
                checked=coverage.checked,
                expected=coverage.expected,
                missed_reasons=coverage.missed_reasons,
                last_usable_frame_at=coverage.last_usable_frame_at,
                possible_issues=coverage.possible_issues,
            )
        )

    return DetectionOut(
        enabled=service.feature_is_on(service.controls(session), Feature.DETECTION),
        model_state=status.state,
        sample=status.provider_kind == ProviderKind.FAKE,
        attempts=attempts,
    )


def _sample_out(sample: DetectionSample) -> SampleOut:
    return SampleOut.model_validate(
        {
            **{name: getattr(sample, name, None) for name in SampleOut.model_fields},
            "has_picture": sample.evidence_path is not None,
        }
    )


@router.get("/detection/samples")
def list_samples(
    attempt_id: UUID, session: SessionDep, limit: Limit = 20, offset: Offset = 0
) -> Page[SampleOut]:
    """The evidence sequence, newest first."""
    query = select(DetectionSample).where(DetectionSample.attempt_id == attempt_id)
    total = session.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = session.execute(
        query.order_by(DetectionSample.sampled_at.desc()).limit(limit).offset(offset)
    ).scalars()

    return Page(items=[_sample_out(row) for row in rows], total=total, limit=limit, offset=offset)


@router.get("/detection/samples/{sample_id}/frame", response_class=FileResponse)
def get_sample_frame(sample_id: UUID, session: SessionDep) -> FileResponse:
    sample = session.get(DetectionSample, sample_id)

    if sample is None or sample.evidence_path is None:
        raise NotFoundError("This picture is no longer kept.")

    path = frames.path_of(sample.evidence_path)

    if not path.is_file():
        raise NotFoundError("This picture is no longer kept.")

    # A drawing from the replay can hold scripts, so the browser may never run it.
    return FileResponse(
        path,
        headers={"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"},
    )


def _trial_out(session: SessionDep, trial: Trial) -> TrialOut:
    out = TrialOut.model_validate(trial)

    return out.model_copy(update={"frame_count": trials.frame_count(session, trial.id)})


@router.post("/trials", status_code=201)
def create_trial(
    body: TrialCreate, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialOut:
    return run_once(
        session,
        scope="ai.trials",
        key=key,
        request=body,
        result_type=TrialOut,
        operation=lambda: _trial_out(
            session,
            trials.create(
                session,
                actor,
                body.name,
                body.interval_s,
                body.sensitivity,
                body.persistence_s,
            ),
        ),
    )


@router.get("/trials")
def list_trials(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[TrialOut]:
    rows, total = trials.list_trials(session, limit, offset)
    items = [_trial_out(session, row) for row in rows]

    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/trials/{trial_id}")
def get_trial(trial_id: UUID, session: SessionDep) -> TrialOut:
    return _trial_out(session, trials.get(session, trial_id))


@router.post("/trials/{trial_id}/frames")
def add_trial_frame(
    trial_id: UUID,
    session: SessionDep,
    file: Annotated[UploadFile, File()],
    offset_s: Annotated[int, Form(ge=0)],
    expected: Annotated[DetectionKind | None, Form()] = None,
) -> TrialOut:
    """One labelled frame; ``expected`` is left out for a fine one."""
    data = file.file.read(trials.MAX_FRAME_BYTES + 1)
    trials.add_frame(session, trial_id, offset_s, expected, data)
    session.flush()

    return _trial_out(session, trials.get(session, trial_id))


@router.post("/trials/{trial_id}/run")
def run_trial(trial_id: UUID, session: SessionDep) -> TrialOut:
    return _trial_out(session, trials.start(session, trial_id))


@router.delete("/trials/{trial_id}", status_code=204)
def delete_trial(trial_id: UUID, session: SessionDep, actor: OwnerDep) -> None:
    trials.delete(session, actor, trial_id)
