"""HTTP routes of the printer module. Thin: validation and calls to the service.

No route sends anything to a printer. The only changes are to the app's own records, plus pausing
the app's own observation.
"""

from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError, ServiceUnavailableError
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.signals import SignalState
from filamentry.printer import (
    attempt_routes,
    demo_state,
    fact_routes,
    frames,
    header_status,
    result_routes,
    service,
    signals,
    views,
)
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import Capability, CapabilitySupport
from filamentry.printer.models import Observation, Printer
from filamentry.printer.schemas import (
    DemoState,
    HeaderStatus,
    MonitoringRequest,
    ObservationView,
    PrinterView,
)

router = APIRouter(prefix="/printer", tags=["printer"])

# A picture can be opened directly: an SVG must never run as part of the app.
_SVG_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'"


@router.get("/demo-state", response_model=DemoState)
def get_demo_state(session: SessionDep) -> DemoState:
    return demo_state.current(session)


@router.get("/status", response_model=HeaderStatus | None)
def get_status(session: SessionDep) -> HeaderStatus | None:
    """The printer status in the header of every page. Null when no printer is set up."""
    return header_status.current(session)


@router.get("/printers", response_model=Page[PrinterView])
def list_printers(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[PrinterView]:
    total = session.scalar(select(func.count(Printer.id))) or 0
    printers = session.scalars(select(Printer).order_by(Printer.key).limit(limit).offset(offset))

    return Page(
        items=[views.printer_view(session, printer) for printer in printers],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/printers/{printer_id}", response_model=PrinterView)
def get_printer(session: SessionDep, printer_id: UUID) -> PrinterView:
    return views.printer_view(session, service.get_printer(session, printer_id))


@router.put("/printers/{printer_id}/monitoring", response_model=PrinterView)
def set_monitoring(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    printer_id: UUID,
    request: MonitoringRequest,
) -> PrinterView:
    change_once(
        session,
        scope=f"printer.monitoring:{printer_id}",
        key=key,
        request=request,
        operation=lambda: service.set_monitoring(
            session,
            actor,
            printer_id,
            paused=request.paused,
            paused_until=request.paused_until,
        ),
    )

    return views.printer_view(session, service.get_printer(session, printer_id))


@router.get("/printers/{printer_id}/observations", response_model=Page[ObservationView])
def list_observations(
    session: SessionDep, printer_id: UUID, limit: Limit = 100, offset: Offset = 0
) -> Page[ObservationView]:
    service.get_printer(session, printer_id)
    of_printer = Observation.printer_id == printer_id
    total = session.scalar(select(func.count(Observation.id)).where(of_printer)) or 0
    rows = session.scalars(
        select(Observation)
        .where(of_printer)
        .order_by(Observation.observed_at.desc())
        .limit(limit)
        .offset(offset)
    )

    return Page(
        items=[ObservationView.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/printers/{printer_id}/camera/frame",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}, frames.SVG: {}}}},
)
def get_camera_frame(session: SessionDep, printer_id: UUID) -> Response:
    printer = service.get_printer(session, printer_id)

    if printer.capabilities.get(Capability.CAMERA) == CapabilitySupport.UNSUPPORTED:
        raise NotFoundError("This printer has no camera.", code="camera_unsupported")

    now = signals.printer_now(printer)
    camera = views.camera_view(session, printer, now, get_printer_settings())
    frame = service.latest_frame(session, printer_id)

    if frame is None or camera.state is SignalState.UNAVAILABLE:
        raise ServiceUnavailableError("There is no current picture.", code="camera_unavailable")

    headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Received-At": frame.received_at.isoformat(),
        "X-Frame-State": camera.state,
    }

    if frame.media_type == frames.SVG:
        if not printer.simulated:
            raise ServiceUnavailableError("There is no usable picture.", code="camera_unavailable")

        headers["Content-Security-Policy"] = _SVG_POLICY

    return Response(frame.data, media_type=frame.media_type, headers=headers)


# Before the routes of one print: a fixed word in the place of its ID comes first.
router.include_router(result_routes.router)
router.include_router(fact_routes.router)
router.include_router(attempt_routes.router)
