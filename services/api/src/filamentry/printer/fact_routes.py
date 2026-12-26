"""Routes for what is known about prints and the connection. They read; nothing reaches a printer.

``look_now`` only moves the time of the app's own next look.
"""

from datetime import date
from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Query, Response

from filamentry.core.database import SessionDep
from filamentry.core.errors import DomainError
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.printer import attempts, candidates, page, print_list, print_page, stretches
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


class NotBuiltYetError(DomainError):
    status = 501
    code = "not_built_yet"
    title = "Not there yet"


def _not_built_yet() -> NoReturn:
    raise NotBuiltYetError("This part of the printer isn't there yet.")


@router.get("/page", response_model=PrinterPage)
def get_page(session: SessionDep) -> PrinterPage:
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
    _not_built_yet()


@router.get("/printers/{printer_id}/connection", response_model=ConnectionDetails)
def get_connection(session: SessionDep, printer_id: UUID) -> ConnectionDetails:
    _not_built_yet()


@router.get(
    "/printers/{printer_id}/diagnostic-file",
    response_class=Response,
    responses={200: {"content": {"text/plain": {}}}},
)
def get_diagnostic_file(session: SessionDep, printer_id: UUID) -> Response:
    _not_built_yet()


@router.post("/printers/{printer_id}/look-now", status_code=204)
def look_now(session: SessionDep, key: IdempotencyKey, printer_id: UUID) -> None:
    change_once(
        session,
        scope=f"printer.look_now:{printer_id}",
        key=key,
        request={},
        operation=_not_built_yet,
    )
