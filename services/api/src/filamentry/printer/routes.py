"""HTTP routes of the printer module. Thin: validation and calls to the service.

No route sends anything to a printer. The only changes are to the app's own records, plus pausing
the app's own observation.
"""

from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError, NotFoundError, ServiceUnavailableError
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.signals import SignalState
from filamentry.printer import (
    attempt_routes,
    demo_state,
    fact_routes,
    frames,
    header_status,
    picture_rhythm,
    result_routes,
    routes_pieces,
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
    if request.length is not None and (request.paused_until is not None or not request.paused):
        raise InvalidInputError("A pause has one end: its length, or a moment.")

    def change() -> None:
        # The end is worked out once, so a repeated request doesn't make the pause longer.
        end = request.paused_until

        if request.length is not None:
            end = service.pause_end(request.length)

        service.set_monitoring(session, actor, printer_id, paused=request.paused, paused_until=end)

    change_once(
        session,
        scope=f"printer.monitoring:{printer_id}",
        key=key,
        request=request,
        operation=change,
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

    picture_rhythm.note_viewer(session, printer)

    if frame is None or camera.state is SignalState.UNAVAILABLE:
        raise ServiceUnavailableError("There is no current picture.", code="camera_unavailable")

    if frame.media_type == frames.SVG and not printer.simulated:
        raise ServiceUnavailableError("There is no usable picture.", code="camera_unavailable")

    headers = {
        **frames.safe_headers(frame.media_type, "no-store"),
        "X-Received-At": frame.received_at.isoformat(),
        "X-Frame-State": camera.state,
    }

    return Response(frame.data, media_type=frame.media_type, headers=headers)


# Before the routes of one print: a fixed word in the place of its ID comes first.
router.include_router(result_routes.router)
router.include_router(fact_routes.router)
router.include_router(attempt_routes.router)
router.include_router(routes_pieces.router)
