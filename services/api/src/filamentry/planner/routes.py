"""HTTP routes of the planner module. Thin: validation and calls to the service."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.settings import get_settings as app_settings
from filamentry.planner import service, settings_effect
from filamentry.planner.contracts import ProjectsShown
from filamentry.planner.schemas import (
    DatesChange,
    DatesRemoved,
    DatesRequest,
    DatesSaved,
    DatesView,
    ItemAdded,
    ItemRequest,
    PlanItemView,
    PlateRemoved,
    ProjectChange,
    ProjectOpened,
    ProjectStopped,
    SaveResult,
    SettingsRequest,
    SettingsSaved,
    SettingsView,
    StopPreviewView,
    UndoView,
)

router = APIRouter(prefix="/planner", tags=["planner"])


def _settings_view(session: SessionDep) -> SettingsView:
    return SettingsView.of(
        service.get_preferences(session),
        timezone=app_settings().timezone,
        today=service.today(session),
        plan_effect=settings_effect.plan_effect(session),
        never_fit=settings_effect.never_fit(session),
    )


@router.get("/settings")
def get_settings(session: SessionDep) -> SettingsView:
    return _settings_view(session)


@router.put("/settings")
def update_settings(
    session: SessionDep, key: IdempotencyKey, request: SettingsRequest
) -> SettingsSaved:
    def save() -> SaveResult:
        wanted = request.to_values(service.get_preferences(session))
        event_id = service.save_preferences(session, OWNER, wanted, version=request.version)

        return SaveResult(event_id=event_id)

    saved = run_once(
        session,
        scope="planner.settings",
        key=key,
        request=request,
        result_type=SaveResult,
        operation=save,
    )

    return SettingsSaved(**dict(_settings_view(session)), event_id=saved.event_id)


# --- Dates ----------------------------------------------------------------------------------------


@router.get("/dates")
def list_dates(session: SessionDep, limit: Limit = 100, offset: Offset = 0) -> Page[DatesView]:
    """Without the past ones, sorted by start."""
    found = service.list_dates(session)

    return Page(
        items=[DatesView.of(dates) for dates in found[offset : offset + limit]],
        total=len(found),
        limit=limit,
        offset=offset,
    )


def _dates_saved(session: SessionDep, date_id: UUID, event_id: UUID | None) -> DatesSaved:
    """Stored as the answer: a repeat gets it too when the dates are gone by then."""
    dates = DatesView.of(service.get_dates(session, date_id))

    return DatesSaved(**dict(dates), event_id=event_id)


@router.post("/dates", status_code=201)
def add_dates(session: SessionDep, key: IdempotencyKey, request: DatesRequest) -> DatesSaved:
    def add() -> DatesSaved:
        return _dates_saved(session, *service.add_dates(session, OWNER, request.to_values()))

    return run_once(
        session,
        scope="planner.dates.add",
        key=key,
        request=request,
        result_type=DatesSaved,
        operation=add,
    )


@router.put("/dates/{date_id}")
def change_dates(
    session: SessionDep, key: IdempotencyKey, date_id: UUID, request: DatesChange
) -> DatesSaved:
    def save() -> DatesSaved:
        event_id = service.change_dates(
            session, OWNER, date_id, request.to_values(), version=request.version
        )

        return _dates_saved(session, date_id, event_id)

    return run_once(
        session,
        scope=f"planner.dates.change:{date_id}",
        key=key,
        request=request,
        result_type=DatesSaved,
        operation=save,
    )


@router.delete("/dates/{date_id}")
def remove_dates(session: SessionDep, key: IdempotencyKey, date_id: UUID) -> DatesRemoved:
    return run_once(
        session,
        scope=f"planner.dates.remove:{date_id}",
        key=key,
        request={},
        result_type=DatesRemoved,
        operation=lambda: DatesRemoved(event_id=service.remove_dates(session, OWNER, date_id)),
    )


# --- The planning list ----------------------------------------------------------------------------


@router.get("/items")
def list_items(
    session: SessionDep,
    show: ProjectsShown = ProjectsShown.OPEN,
    limit: Limit = 24,
    offset: Offset = 0,
) -> Page[PlanItemView]:
    """The open projects, or the finished and stopped ones, newest first."""
    found, total = service.list_items(session, shown=show, limit=limit, offset=offset)

    return Page(
        items=[PlanItemView.of(item) for item in found], total=total, limit=limit, offset=offset
    )


@router.post("/items", status_code=201)
def add_item(session: SessionDep, key: IdempotencyKey, request: ItemRequest) -> ItemAdded:
    """Adds one item. Nothing is reserved. A 409 has one of the codes of ``ItemRefusal``."""
    return run_once(
        session,
        scope="planner.items.add",
        key=key,
        request=request,
        result_type=ItemAdded,
        operation=lambda: ItemAdded.model_validate(
            service.add_item(session, OWNER, request.to_item())
        ),
    )


@router.get("/items/{project_id}/stop")
def preview_stop(session: SessionDep, project_id: UUID) -> StopPreviewView:
    """What stopping it would free and leave alone. Changes nothing."""
    return StopPreviewView.of(service.preview_stop(session, project_id))


@router.post("/items/{project_id}/stop")
def stop_project(
    session: SessionDep, key: IdempotencyKey, project_id: UUID, request: ProjectChange
) -> ProjectStopped:
    """Takes the project off the planning list. Never stops a print."""
    return run_once(
        session,
        scope=f"planner.items.stop:{project_id}",
        key=key,
        request=request,
        result_type=ProjectStopped,
        operation=lambda: ProjectStopped.of(
            service.stop_project(session, OWNER, project_id, version=request.version)
        ),
    )


@router.post("/items/{project_id}/open")
def open_project_again(
    session: SessionDep, key: IdempotencyKey, project_id: UUID, request: ProjectChange
) -> ProjectOpened:
    """Opens a stopped project again, not planned. Also the Undo of stopping it."""
    return run_once(
        session,
        scope=f"planner.items.open:{project_id}",
        key=key,
        request=request,
        result_type=ProjectOpened,
        operation=lambda: ProjectOpened(
            version=service.open_project_again(session, OWNER, project_id, version=request.version)
        ),
    )


@router.post("/items/{project_id}/plates/{plate_id}/remove")
def remove_plate(
    session: SessionDep,
    key: IdempotencyKey,
    project_id: UUID,
    plate_id: UUID,
    request: ProjectChange,
) -> PlateRemoved:
    """Takes a plate out of the project, unless it started or is the only one."""
    return run_once(
        session,
        scope=f"planner.items.remove_plate:{project_id}:{plate_id}",
        key=key,
        request=request,
        result_type=PlateRemoved,
        operation=lambda: PlateRemoved.model_validate(
            service.remove_plate(session, OWNER, project_id, plate_id, version=request.version)
        ),
    )


# --- Undo -----------------------------------------------------------------------------------------


@router.get("/undo/{event_id}")
def preview_undo(session: SessionDep, event_id: UUID) -> UndoView:
    """What undoing the entry would do, or why it can't be. Changes nothing."""
    return UndoView.of(service.preview_undo(session, event_id))


@router.post("/undo/{event_id}")
def undo(session: SessionDep, key: IdempotencyKey, event_id: UUID) -> UndoView:
    """Undoes a save of the planner, or an undo. The answer has the new entry, to put it back."""
    return run_once(
        session,
        scope=f"planner.undo:{event_id}",
        key=key,
        request={},
        result_type=UndoView,
        operation=lambda: UndoView.of(service.undo(session, OWNER, event_id)),
    )
