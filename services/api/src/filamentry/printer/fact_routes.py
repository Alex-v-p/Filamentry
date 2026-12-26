"""Routes for what is known about prints and the connection. They read; nothing reaches a printer.

``look_now`` only moves the time of the app's own next look.
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.printer import (
    attempts,
    candidates,
    connection,
    diagnostic_file,
    frames,
    kept_pictures,
    page,
    picture_rhythm,
    print_list,
    print_page,
    stretches,
)
from filamentry.printer.contracts import OwnerResult
from filamentry.printer.fact_schemas import (
    ConnectionDetails,
    ModelCandidates,
    PrinterPage,
    PrintOrder,
    PrintPage,
    PrintsPage,
    StretchView,
)

router = APIRouter()


@router.get("/page", response_model=PrinterPage)
def get_page(session: SessionDep) -> PrinterPage:
    """Asking for it says that somebody looks, so a picture comes every few seconds."""
    printer = page.followed(session)

    if printer is not None:
        picture_rhythm.note_viewer(session, printer)

    return page.current(session)


@router.get("/prints", response_model=PrintsPage)
def list_prints(
    session: SessionDep,
    text: Annotated[str | None, Query(max_length=200)] = None,
    result: Annotated[list[OwnerResult] | None, Query()] = None,
    first_day: date | None = None,
    last_day: date | None = None,
    needs_you: bool = False,
    without_model: bool = False,
    by_hand: bool = False,
    order: PrintOrder = PrintOrder.NEWEST,
    limit: Limit = 24,
    offset: Offset = 0,
) -> PrintsPage:
    wanted = print_list.PrintFilter(
        text=text,
        results=tuple(result or ()),
        first_day=first_day,
        last_day=last_day,
        needs_you=needs_you,
        without_model=without_model,
        by_hand=by_hand,
    )

    return print_list.prints_page(session, wanted, order, limit=limit, offset=offset)


@router.get("/prints/{attempt_id}", response_model=PrintPage)
def get_print(session: SessionDep, attempt_id: UUID) -> PrintPage:
    return print_page.print_page(session, attempt_id)


@router.get("/attempts/{attempt_id}/candidates", response_model=ModelCandidates)
def list_model_candidates(
    session: SessionDep, attempt_id: UUID, model_id: UUID | None = None
) -> ModelCandidates:
    """Which models this print may be of. ``model_id``: only that one, which the owner looked up."""
    return candidates.candidates_for(session, attempt_id, model_id)


@router.get("/attempts/{attempt_id}/timeline", response_model=Page[StretchView])
def get_timeline(
    session: SessionDep, attempt_id: UUID, limit: Limit = 24, offset: Offset = 0
) -> Page[StretchView]:
    """What happened between the start and the end, in order. Both ends stand with the print."""
    present_id = attempts.present_id(session, attempt_id)
    rows, total = stretches.page_of(session, present_id, limit=limit, offset=offset)

    return Page(
        items=[StretchView.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/attempts/{attempt_id}/camera-picture",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}, "image/svg+xml": {}}}},
)
def get_kept_picture(session: SessionDep, attempt_id: UUID) -> Response:
    """The last camera picture of this print."""
    attempt = attempts.get_attempt(session, attempts.present_id(session, attempt_id))
    kept = kept_pictures.picture_of(attempt)

    if kept is None:
        raise NotFoundError("No camera picture of this print.", code="no_camera_picture")

    # Until shortly after the end a newer one takes its place.
    headers = frames.safe_headers(kept.media_type, "private, no-cache")

    return Response(kept.data, media_type=kept.media_type, headers=headers)


@router.get("/printers/{printer_id}/connection", response_model=ConnectionDetails)
def get_connection(session: SessionDep, printer_id: UUID) -> ConnectionDetails:
    return connection.details(session, printer_id)


@router.get(
    "/printers/{printer_id}/diagnostic-file",
    response_class=Response,
    responses={200: {"content": {"text/plain": {}}}},
)
def get_diagnostic_file(session: SessionDep, printer_id: UUID) -> Response:
    name, data = diagnostic_file.make(session, printer_id)

    return Response(
        data,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/printers/{printer_id}/look-now", status_code=204)
def look_now(session: SessionDep, key: IdempotencyKey, printer_id: UUID) -> None:
    """ "Try now": one look of the app beside its planned ones."""
    change_once(
        session,
        scope=f"printer.look_now:{printer_id}",
        key=key,
        request={},
        operation=lambda: connection.look_now(session, printer_id),
    )
