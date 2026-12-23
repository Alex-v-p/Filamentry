"""Detection coverage, evidence pictures and the trial on stored frames."""

from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse

from filamentry.ai import detection_status, frames, service, trials
from filamentry.ai.answers import MAX_DURATION_S
from filamentry.ai.contracts import DetectionKind, Feature, ProviderKind
from filamentry.ai.models import DetectionSample, Trial
from filamentry.ai.schemas import CoverageOut, DetectionOut, SampleOut, TrialCreate, TrialOut
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.printer import service as printer

router = APIRouter()


def _coverage_out(session: SessionDep, attempt_id: UUID) -> CoverageOut:
    return CoverageOut.model_validate(detection_status.coverage(session, attempt_id))


@router.get("/detection/attempts/{attempt_id}")
def get_coverage(attempt_id: UUID, session: SessionDep) -> CoverageOut:
    """How much of one print was checked, also after it ended."""
    return _coverage_out(session, attempt_id)


@router.get("/detection")
def get_detection(session: SessionDep) -> DetectionOut:
    status = service.status(session)
    attempts = []

    for attempt in printer.active_attempts(session):
        coverage = _coverage_out(session, attempt.attempt_id)
        attempts.append(
            coverage.model_copy(update={"printer_id": attempt.printer_id, "label": attempt.label})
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
    rows, total = detection_status.samples(session, attempt_id, limit=limit, offset=offset)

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
        headers={
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
            # Without this a browser may still show the picture after sign-out.
            "Cache-Control": "private, no-store",
        },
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


@router.post("/uploads/trials/{trial_id}/frames")
def add_trial_frame(
    trial_id: UUID,
    session: SessionDep,
    key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    offset_s: Annotated[int, Form(ge=0, le=MAX_DURATION_S)],
    expected: Annotated[DetectionKind | None, Form()] = None,
) -> TrialOut:
    """One labelled frame; ``expected`` is left out for a fine one."""
    data = file.file.read(trials.MAX_FRAME_BYTES + 1)
    change_once(
        session,
        scope=f"ai.trial_frame:{trial_id}",
        key=key,
        request={"offset_s": offset_s, "expected": expected, "sha256": sha256(data).hexdigest()},
        operation=lambda: trials.add_frame(session, trial_id, offset_s, expected, data),
    )
    session.flush()

    return _trial_out(session, trials.get(session, trial_id))


@router.post("/trials/{trial_id}/run")
def run_trial(
    trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> TrialOut:
    return run_once(
        session,
        scope=f"ai.run_trial:{trial_id}",
        key=key,
        request={},
        result_type=TrialOut,
        operation=lambda: _trial_out(session, trials.start(session, actor, trial_id)),
    )


@router.delete("/trials/{trial_id}", status_code=204)
def delete_trial(trial_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> None:
    change_once(
        session,
        scope=f"ai.delete_trial:{trial_id}",
        key=key,
        request={},
        operation=lambda: trials.delete(session, actor, trial_id),
    )
