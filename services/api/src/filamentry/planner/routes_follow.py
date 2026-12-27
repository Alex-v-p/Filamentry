"""Routes of the accepted plan while it runs.

What the owner marks here is written down about a print that he started himself. No route starts,
stops or changes anything on a printer.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset
from filamentry.planner import marks, reminders
from filamentry.planner.calendar_file import calendar_file
from filamentry.planner.follow import page, plates, risk
from filamentry.planner.schemas_follow import (
    KeepShortSpool,
    LinkPrint,
    MarkedView,
    MarkStarted,
    MissedVisit,
    NewReminder,
    NoteSaved,
    PageView,
    PlannerPlateFilter,
    PlateSort,
    PlatesView,
    PrintEndsAt,
    ReminderView,
    RiskView,
    StartFactsView,
)

router = APIRouter(prefix="/planner", tags=["planner"])

_CALENDAR = "text/calendar; charset=utf-8"


# --- Reading --------------------------------------------------------------------------------------


@router.get("/page")
def get_page(session: SessionDep) -> PageView:
    """The planner page, on the times that are expected now."""
    return page.read_page(session)


@router.get("/plates")
def list_plates(
    session: SessionDep,
    q: Annotated[str, Query(max_length=200)] = "",
    chosen: Annotated[PlannerPlateFilter, Query(alias="filter")] = PlannerPlateFilter.ALL,
    sort: PlateSort = PlateSort.PLAN,
    limit: Limit = 24,
    offset: Offset = 0,
) -> PlatesView:
    return plates.list_plates(
        session, search=q, chosen=chosen, sort=sort, limit=limit, offset=offset
    )


@router.get("/risk")
def get_risk(session: SessionDep, plate: UUID | None = None) -> RiskView:
    """Whether a second try of the next plate would have a spool."""
    return risk.read_risk(session, plate)


@router.get(
    "/calendar.ics", response_class=Response, responses={200: {"content": {"text/calendar": {}}}}
)
def get_calendar_file(session: SessionDep) -> Response:
    file = calendar_file(session)

    return Response(
        file.text,
        media_type=_CALENDAR,
        headers={"Content-Disposition": f'attachment; filename="{file.name}"'},
    )


# --- Marks ----------------------------------------------------------------------------------------


@router.get("/runs/{run_id}/started")
def get_start_facts(session: SessionDep, run_id: UUID) -> StartFactsView:
    """What the form of "Mark as started" goes by."""
    return marks.start_facts(session, run_id)


@router.post("/runs/{run_id}/started", status_code=201)
def mark_started(
    session: SessionDep, key: IdempotencyKey, run_id: UUID, request: MarkStarted
) -> MarkedView:
    """Writes down that the owner started this plate. It starts nothing."""
    return run_once(
        session,
        scope=f"planner.runs.started:{run_id}",
        key=key,
        request=request,
        result_type=MarkedView,
        operation=lambda: marks.mark_started(
            session, OWNER, run_id, started_at=request.started_at, spools=request.spools
        ),
    )


@router.post("/prints/{attempt_id}/link")
def link_print(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: LinkPrint
) -> NoteSaved:
    """ "It's one of my plates"."""
    return run_once(
        session,
        scope=f"planner.prints.link:{attempt_id}",
        key=key,
        request=request,
        result_type=NoteSaved,
        operation=lambda: NoteSaved(
            event_id=marks.link_print(session, OWNER, attempt_id, request.run_id)
        ),
    )


@router.post("/prints/{attempt_id}/outside")
def leave_print_outside(session: SessionDep, key: IdempotencyKey, attempt_id: UUID) -> NoteSaved:
    """ "Leave it out of the plan"."""
    return run_once(
        session,
        scope=f"planner.prints.outside:{attempt_id}",
        key=key,
        request={},
        result_type=NoteSaved,
        operation=lambda: NoteSaved(event_id=marks.leave_outside(session, OWNER, attempt_id)),
    )


@router.post("/prints/{attempt_id}/ends")
def say_when_print_ends(
    session: SessionDep, key: IdempotencyKey, attempt_id: UUID, request: PrintEndsAt
) -> NoteSaved:
    """What the owner says about the end of a print that the app can't see."""
    return run_once(
        session,
        scope=f"planner.prints.ends:{attempt_id}",
        key=key,
        request=request,
        result_type=NoteSaved,
        operation=lambda: NoteSaved(
            event_id=marks.say_when_it_ends(session, OWNER, attempt_id, request.ends_at)
        ),
    )


@router.post("/visits/{run_id}/missed", status_code=204)
def answer_missed_visit(
    session: SessionDep, key: IdempotencyKey, run_id: UUID, request: MissedVisit
) -> None:
    change_once(
        session,
        scope=f"planner.visits.missed:{run_id}",
        key=key,
        request=request,
        operation=lambda: marks.answer_missed_visit(
            session, OWNER, run_id, request.planned_at, request.answer
        ),
    )


@router.post("/reminders", status_code=201)
def add_reminder(session: SessionDep, key: IdempotencyKey, request: NewReminder) -> ReminderView:
    return run_once(
        session,
        scope="planner.reminders",
        key=key,
        request=request,
        result_type=ReminderView,
        operation=lambda: reminders.add_reminder(
            session, OWNER, request.attempt_id, request.spool_id, run_id=request.run_id
        ),
    )


@router.post("/reminders/{reminder_id}/remove", status_code=204)
def remove_reminder(session: SessionDep, key: IdempotencyKey, reminder_id: UUID) -> None:
    """Undo of "Remind me after Frame"."""
    change_once(
        session,
        scope=f"planner.reminders.remove:{reminder_id}",
        key=key,
        request={},
        operation=lambda: reminders.remove_reminder(session, reminder_id),
    )


@router.post("/runs/{run_id}/keep-out")
def keep_run_out(session: SessionDep, key: IdempotencyKey, run_id: UUID) -> NoteSaved:
    """ "Keep it left out": the note about room in the plan doesn't come back."""
    return run_once(
        session,
        scope=f"planner.runs.keep_out:{run_id}",
        key=key,
        request={},
        result_type=NoteSaved,
        operation=lambda: NoteSaved(event_id=marks.keep_out(session, OWNER, run_id)),
    )


@router.post("/runs/{run_id}/keep-risk")
def keep_run_risk(session: SessionDep, key: IdempotencyKey, run_id: UUID) -> NoteSaved:
    """ "Keep the plan" with a plate that has no spool for a second try."""
    return run_once(
        session,
        scope=f"planner.runs.keep_risk:{run_id}",
        key=key,
        request={},
        result_type=NoteSaved,
        operation=lambda: NoteSaved(event_id=marks.keep_risk(session, OWNER, run_id)),
    )


@router.post("/spools/{spool_id}/keep-plan")
def keep_plan_with_short_spool(
    session: SessionDep, key: IdempotencyKey, spool_id: UUID, request: KeepShortSpool
) -> NoteSaved:
    """ "Keep my plan" with a spool that a weighing left short. That weight doesn't ask again."""
    return run_once(
        session,
        scope=f"planner.spools.keep_plan:{spool_id}",
        key=key,
        request=request,
        result_type=NoteSaved,
        operation=lambda: NoteSaved(
            event_id=marks.keep_short_spool(session, OWNER, spool_id, request.weighed_at)
        ),
    )
