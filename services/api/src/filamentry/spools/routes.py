"""HTTP routes of the spools module. Thin: validation and calls to the service.

Weighing, correcting a number, changing slots and using a spool up go through the ``filament``
routes, which ask the question that belongs to each. So does throwing filament away or adding it
(``POST /spools/{spool_id}/adjustments``), because only ``filament`` knows the clock of the recorded
demo. Reservations and settlements have no routes
here: they are part of accepting a plan (``planner``) and confirming a print (``printer``). The
fixed paths come before ``/{spool_id}``.
"""

from dataclasses import replace
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, change_once, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.quantities import UtcInstant
from filamentry.spools import service
from filamentry.spools.administration import SpoolFilter
from filamentry.spools.schemas import (
    AddSpoolRequest,
    AttemptUsageView,
    BalanceExplanationView,
    LedgerStepView,
    SavedSpoolView,
    SlotAssignmentView,
    SlotsView,
    SpoolSettingsRequest,
    SpoolSettingsView,
    SpoolView,
    TareCorrectionView,
    TareRequest,
    UpdateSpoolRequest,
)

router = APIRouter(prefix="/spools", tags=["spools"])


# --- All spools ---------------------------------------------------------------------------------


@router.get("")
def list_spools(
    session: SessionDep,
    text: Annotated[str | None, Query(max_length=120)] = None,
    material: Annotated[str | None, Query(max_length=120)] = None,
    include_retired: bool = False,
    low_stock_only: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[SpoolView]:
    spool_filter = SpoolFilter(
        text=text,
        material=material,
        include_retired=include_retired,
        low_stock_only=low_stock_only,
    )
    found, total = service.find_spools(session, spool_filter, limit=limit, offset=offset)

    return Page(
        items=[SpoolView.of(details) for details in found], total=total, limit=limit, offset=offset
    )


@router.post("", status_code=201)
def add_spool(
    session: SessionDep, key: IdempotencyKey, request: AddSpoolRequest
) -> SavedSpoolView:
    def add() -> SavedSpoolView:
        spool_id, event_id = service.add_spool_with_event(session, OWNER, request.to_new_spool())

        return SavedSpoolView.of(service.get_spool(session, spool_id), event_id=event_id)

    return run_once(
        session,
        scope="spools.add",
        key=key,
        request=request,
        result_type=SavedSpoolView,
        operation=add,
    )


@router.get("/settings")
def get_settings(session: SessionDep) -> SpoolSettingsView:
    return SpoolSettingsView.model_validate(service.get_preferences(session))


@router.put("/settings")
def update_settings(
    session: SessionDep, key: IdempotencyKey, request: SpoolSettingsRequest
) -> SpoolSettingsView:
    def update() -> None:
        # The days after which a weight is old have one writer, the settings of the planner. When
        # they changed in between, the version did too, so this never puts old ones back.
        current = service.get_preferences(session)
        wanted = replace(current, low_stock_g=request.low_stock_g, version=request.version)
        service.update_preferences(session, OWNER, wanted)

    change_once(session, scope="spools.settings", key=key, request=request, operation=update)

    return SpoolSettingsView.model_validate(service.get_preferences(session))


# --- Slots --------------------------------------------------------------------------------------


@router.get("/slots")
def list_slots(session: SessionDep, printer_id: UUID, at: UtcInstant | None = None) -> SlotsView:
    """What the owner says is loaded, now or at an earlier moment."""
    moment = at or utc_now()
    slots = service.slots_at(session, printer_id, moment)

    return SlotsView(
        printer_id=printer_id,
        at=moment,
        slots=[SlotAssignmentView.model_validate(slot) for slot in slots],
    )


# --- Confirmed usage ----------------------------------------------------------------------------


@router.get("/attempts/{attempt_id}/usage")
def get_attempt_usage(session: SessionDep, attempt_id: UUID) -> AttemptUsageView:
    return AttemptUsageView.model_validate(service.attempt_usage(session, attempt_id))


# --- One spool ----------------------------------------------------------------------------------


@router.get("/{spool_id}")
def get_spool(session: SessionDep, spool_id: UUID) -> SpoolView:
    return SpoolView.of(service.get_spool(session, spool_id))


class _DescriptionChange(BaseModel):
    # Old update receipts were empty.
    event_id: UUID | None = None


@router.put("/{spool_id}")
def update_spool(
    session: SessionDep, key: IdempotencyKey, spool_id: UUID, request: UpdateSpoolRequest
) -> SavedSpoolView:
    def update() -> _DescriptionChange:
        previous = service.get_spool(session, spool_id).description
        reading = request.reading.to_reading() if request.reading else None
        if reading:
            reading = replace(reading, override_tokens=tuple(request.override_tokens))
        event_id = service.update_spool(
            session,
            OWNER,
            spool_id,
            request.edits(previous),
            version_read=request.version,
            reading=reading,
        )
        return _DescriptionChange(event_id=event_id)

    saved = run_once(
        session,
        scope=f"spools.update:{spool_id}",
        key=key,
        request=request,
        partial=True,
        result_type=_DescriptionChange,
        operation=update,
    )

    return SavedSpoolView.of(service.get_spool(session, spool_id), event_id=saved.event_id)


@router.post("/{spool_id}/tare/preview")
def preview_tare(session: SessionDep, spool_id: UUID, request: TareRequest) -> TareCorrectionView:
    """Which earlier readings a corrected empty weight would restate. Stores nothing."""
    correction = service.preview_tare_correction(session, spool_id, request.tare_g)

    return TareCorrectionView.model_validate(correction)


@router.put("/{spool_id}/tare")
def correct_tare(
    session: SessionDep, key: IdempotencyKey, spool_id: UUID, request: TareRequest
) -> TareCorrectionView:
    def correct() -> TareCorrectionView:
        correction = service.correct_tare(session, OWNER, spool_id, request.tare_g, request.reason)

        return TareCorrectionView.model_validate(correction)

    return run_once(
        session,
        scope=f"spools.tare:{spool_id}",
        key=key,
        request=request,
        result_type=TareCorrectionView,
        operation=correct,
    )


@router.get("/{spool_id}/balance")
def explain_balance(session: SessionDep, spool_id: UUID) -> BalanceExplanationView:
    """Why the spool has this number."""
    return BalanceExplanationView.model_validate(service.explain_balance(session, spool_id))


@router.get("/{spool_id}/ledger")
def list_ledger(
    session: SessionDep, spool_id: UUID, limit: Limit = 50, offset: Offset = 0
) -> Page[LedgerStepView]:
    steps, total = service.spool_ledger(session, spool_id, limit=limit, offset=offset)

    return Page(
        items=[LedgerStepView.model_validate(step) for step in steps],
        total=total,
        limit=limit,
        offset=offset,
    )
