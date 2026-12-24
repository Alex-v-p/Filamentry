"""HTTP routes of the planner module. Thin: validation and calls to the service."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.settings import get_settings as app_settings
from filamentry.planner import service
from filamentry.planner.schemas import (
    AddResult,
    DatesChange,
    DatesRemoved,
    DatesRequest,
    DatesSaved,
    DatesView,
    SaveResult,
    SettingsRequest,
    SettingsSaved,
    SettingsView,
    UndoView,
)

router = APIRouter(prefix="/planner", tags=["planner"])


def _settings_view(session: SessionDep) -> SettingsView:
    return SettingsView.of(
        service.get_preferences(session),
        timezone=app_settings().timezone,
        today=service.today(session),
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
    dates = DatesView.of(service.get_dates(session, date_id))

    return DatesSaved(**dict(dates), event_id=event_id)


@router.post("/dates", status_code=201)
def add_dates(session: SessionDep, key: IdempotencyKey, request: DatesRequest) -> DatesSaved:
    def add() -> AddResult:
        date_id, event_id = service.add_dates(session, OWNER, request.to_values())

        return AddResult(date_id=date_id, event_id=event_id)

    added = run_once(
        session,
        scope="planner.dates.add",
        key=key,
        request=request,
        result_type=AddResult,
        operation=add,
    )

    return _dates_saved(session, added.date_id, added.event_id)


@router.put("/dates/{date_id}")
def change_dates(
    session: SessionDep, key: IdempotencyKey, date_id: UUID, request: DatesChange
) -> DatesSaved:
    def save() -> SaveResult:
        event_id = service.change_dates(
            session, OWNER, date_id, request.to_values(), version=request.version
        )

        return SaveResult(event_id=event_id)

    saved = run_once(
        session,
        scope=f"planner.dates.change:{date_id}",
        key=key,
        request=request,
        result_type=SaveResult,
        operation=save,
    )

    return _dates_saved(session, date_id, saved.event_id)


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


# --- Undo -----------------------------------------------------------------------------------------


@router.get("/undo/{event_id}")
def preview_undo(session: SessionDep, event_id: UUID) -> UndoView:
    """What undoing the entry would do, or why it can't be. Changes nothing."""
    preview = service.preview_undo(session, event_id)

    return UndoView(event_id=None, sample_hours_removed=preview.sample_hours_removed)


@router.post("/undo/{event_id}")
def undo(session: SessionDep, key: IdempotencyKey, event_id: UUID) -> UndoView:
    """Undoes a save of the planner, or an undo. The answer has the new entry, to put it back."""

    def undo_it() -> UndoView:
        done = service.undo(session, OWNER, event_id)

        return UndoView(event_id=done.event_id, sample_hours_removed=done.sample_hours_removed)

    return run_once(
        session,
        scope=f"planner.undo:{event_id}",
        key=key,
        request={},
        result_type=UndoView,
        operation=undo_it,
    )
