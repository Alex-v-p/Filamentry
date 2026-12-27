"""Coverage, settings and switches of camera detection, and saving pictures of a print."""

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import FileResponse

from filamentry.ai import (
    detection,
    detection_page,
    detection_settings,
    detection_state,
    detection_status,
    frames,
    saved_prints,
    service,
)
from filamentry.ai.contracts import DetectionSource, ProviderKind
from filamentry.ai.models import DetectionSample
from filamentry.ai.schemas_detection import (
    CoverageOut,
    DeletedPictures,
    DetectionOut,
    DetectionPage,
    DetectionSettingsOut,
    DetectionSettingsUpdate,
    DetectionSwitchOut,
    DetectionSwitchUpdate,
    DetectionTry,
    PrintCoverageOut,
    SampleOut,
    SavedPrintOut,
    SavedPrints,
    SavePrintRequest,
)
from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

router = APIRouter()


@router.get("/detection/page")
def get_detection_page(session: SessionDep) -> DetectionPage:
    """Everything on the page Camera detection."""
    return detection_page.page(session)


@router.get("/detection/prints/{attempt_id}")
def get_print_coverage(attempt_id: UUID, session: SessionDep) -> PrintCoverageOut:
    """The one place with a percentage: for Printer, Alerts and the print check."""
    return detection_page.coverage_of(session, attempt_id)


@router.put("/detection/settings")
def update_detection_settings(
    body: DetectionSettingsUpdate, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> DetectionSettingsOut:
    return run_once(
        session,
        scope="ai.detection_settings",
        key=key,
        request=body,
        result_type=DetectionSettingsOut,
        operation=lambda: DetectionSettingsOut.model_validate(
            detection_settings.update_settings(session, actor, body)
        ),
    )


@router.put("/detection/switch")
def switch_detection(
    body: DetectionSwitchUpdate, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> DetectionSwitchOut:
    """Refused with a ``DetectionBlock`` as its code, such as ``trial_needed``."""
    return run_once(
        session,
        scope="ai.detection_switch",
        key=key,
        request=body,
        result_type=DetectionSwitchOut,
        operation=lambda: detection_page.switch_out(
            session, detection_settings.update_switch(session, actor, body)
        ),
    )


@router.post("/detection/try-again")
def try_detection_again(session: SessionDep, actor: OwnerDep, key: IdempotencyKey) -> DetectionTry:
    """One attempt with the newest picture."""
    return run_once(
        session,
        scope="ai.detection_try",
        key=key,
        request={},
        result_type=DetectionTry,
        operation=lambda: detection.try_again(session),
    )


# ── "Save pictures of my next print" ────────────────────────────────────────────────────────────
@router.get("/saved-prints")
def list_saved_prints(session: SessionDep) -> SavedPrints:
    return saved_prints.listed(session)


@router.post("/saved-prints", status_code=201)
def save_next_print(
    body: SavePrintRequest, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> SavedPrintOut:
    """Refused with a ``SaveBlock`` as its code."""
    return run_once(
        session,
        scope="ai.save_next_print",
        key=key,
        request=body,
        result_type=SavedPrintOut,
        operation=lambda: saved_prints.save_next(session, actor, body),
    )


@router.post("/saved-prints/{saved_print_id}/stop")
def stop_saving_print(
    saved_print_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> SavedPrintOut:
    """Stops saving pictures. The print itself goes on: nothing is sent to a printer."""
    return run_once(
        session,
        scope=f"ai.stop_saving_print:{saved_print_id}",
        key=key,
        request={},
        result_type=SavedPrintOut,
        operation=lambda: saved_prints.stop(session, actor, saved_print_id),
    )


@router.post("/saved-prints/{saved_print_id}/delete")
def delete_saved_pictures(
    saved_print_id: UUID, session: SessionDep, actor: OwnerDep, key: IdempotencyKey
) -> DeletedPictures:
    return run_once(
        session,
        scope=f"ai.delete_saved_pictures:{saved_print_id}",
        key=key,
        request={},
        result_type=DeletedPictures,
        operation=lambda: DeletedPictures(
            deleted=saved_prints.delete(session, actor, saved_print_id)
        ),
    )


# ── The older routes, until ``/detection/page`` takes over ──────────────────────────────────────
def _coverage_out(session: SessionDep, attempt_id: UUID) -> CoverageOut:
    return CoverageOut.model_validate(detection_status.coverage(session, attempt_id))


@router.get("/detection/attempts/{attempt_id}")
def get_coverage(attempt_id: UUID, session: SessionDep) -> CoverageOut:
    """How much of one print was checked, also after it ended."""
    return _coverage_out(session, attempt_id)


def _followed_source(session: SessionDep) -> DetectionSource:
    is_demo = printer.source_state(session).kind is SourceKind.DEMO

    return DetectionSource.DEMO if is_demo else DetectionSource.OWN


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
        enabled=detection_state.is_on(session, _followed_source(session)),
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
