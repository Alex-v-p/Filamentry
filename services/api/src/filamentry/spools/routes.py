"""HTTP routes of the spools module. Thin: validation and calls to the service.

Reservations and settlements have no routes here: they are part of accepting a plan (``planner``)
and confirming a print (``printer``). The fixed paths come before ``/{spool_id}``.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.quantities import UtcInstant
from filamentry.spools import service
from filamentry.spools.administration import SpoolFilter, SpoolPreferences
from filamentry.spools.schemas import (
    AddSpoolRequest,
    AdjustmentRequest,
    AttemptUsageView,
    BalanceExplanationView,
    LedgerStepView,
    ReadingRequest,
    ReadingResultView,
    SlotAssignmentView,
    SlotChangeView,
    SlotClearedView,
    SlotRequest,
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
def add_spool(session: SessionDep, key: IdempotencyKey, request: AddSpoolRequest) -> SpoolView:
    def add() -> SpoolView:
        spool_id = service.add_spool(session, OWNER, request.to_new_spool())

        return SpoolView.of(service.get_spool(session, spool_id))

    return run_once(
        session,
        scope="spools.add",
        key=key,
        request=request,
        result_type=SpoolView,
        operation=add,
    )


@router.get("/settings")
def get_settings(session: SessionDep) -> SpoolSettingsView:
    return SpoolSettingsView.model_validate(service.get_preferences(session))


@router.put("/settings")
def update_settings(session: SessionDep, request: SpoolSettingsRequest) -> SpoolSettingsView:
    wanted = SpoolPreferences(low_stock_g=request.low_stock_g, version=request.version)
    service.update_preferences(session, OWNER, wanted)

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


@router.put("/slots")
def assign_slot(session: SessionDep, request: SlotRequest) -> SlotChangeView:
    return SlotChangeView.model_validate(service.assign_slot(session, OWNER, request.to_change()))


@router.post("/slots/clear")
def clear_slot(session: SessionDep, request: SlotRequest) -> SlotClearedView:
    """The slot's content becomes unknown, which is not the same as empty."""
    return SlotClearedView(changed=service.clear_slot(session, OWNER, request.to_change()))


# --- Confirmed usage ----------------------------------------------------------------------------


@router.get("/attempts/{attempt_id}/usage")
def get_attempt_usage(session: SessionDep, attempt_id: UUID) -> AttemptUsageView:
    return AttemptUsageView.model_validate(service.attempt_usage(session, attempt_id))


# --- One spool ----------------------------------------------------------------------------------


@router.get("/{spool_id}")
def get_spool(session: SessionDep, spool_id: UUID) -> SpoolView:
    return SpoolView.of(service.get_spool(session, spool_id))


@router.put("/{spool_id}")
def update_spool(session: SessionDep, spool_id: UUID, request: UpdateSpoolRequest) -> SpoolView:
    service.update_spool(
        session, OWNER, spool_id, request.to_description(), version_read=request.version
    )

    return SpoolView.of(service.get_spool(session, spool_id))


@router.post("/{spool_id}/retire")
def retire_spool(session: SessionDep, spool_id: UUID) -> SpoolView:
    service.retire_spool(session, OWNER, spool_id)

    return SpoolView.of(service.get_spool(session, spool_id))


@router.post("/{spool_id}/restore")
def restore_spool(session: SessionDep, spool_id: UUID) -> SpoolView:
    service.restore_spool(session, OWNER, spool_id)

    return SpoolView.of(service.get_spool(session, spool_id))


@router.post("/{spool_id}/weigh-ins/preview")
def preview_weigh_in(
    session: SessionDep, spool_id: UUID, request: ReadingRequest
) -> ReadingResultView:
    """What saving this reading would do. Stores nothing."""
    result = service.preview_reading(session, spool_id, request.to_reading())

    return ReadingResultView.model_validate(result)


@router.post("/{spool_id}/weigh-ins", status_code=201)
def add_weigh_in(
    session: SessionDep, key: IdempotencyKey, spool_id: UUID, request: ReadingRequest
) -> ReadingResultView:
    def weigh() -> ReadingResultView:
        result = service.record_reading(session, OWNER, spool_id, request.to_reading())

        return ReadingResultView.model_validate(result)

    return run_once(
        session,
        scope=f"spools.weigh:{spool_id}",
        key=key,
        request=request,
        result_type=ReadingResultView,
        operation=weigh,
    )


@router.post("/{spool_id}/tare/preview")
def preview_tare(session: SessionDep, spool_id: UUID, request: TareRequest) -> TareCorrectionView:
    """Which earlier readings a corrected empty weight would restate. Stores nothing."""
    correction = service.preview_tare_correction(session, spool_id, request.tare_g)

    return TareCorrectionView.model_validate(correction)


@router.put("/{spool_id}/tare")
def correct_tare(session: SessionDep, spool_id: UUID, request: TareRequest) -> TareCorrectionView:
    correction = service.correct_tare(session, OWNER, spool_id, request.tare_g, request.reason)

    return TareCorrectionView.model_validate(correction)


@router.post("/{spool_id}/adjustments", status_code=201)
def adjust_spool(
    session: SessionDep, key: IdempotencyKey, spool_id: UUID, request: AdjustmentRequest
) -> SpoolView:
    """A receipt, a disposal or a correction by hand, with a reason."""

    def adjust() -> SpoolView:
        service.adjust_spool(session, OWNER, spool_id, request.to_adjustment())

        return SpoolView.of(service.get_spool(session, spool_id))

    return run_once(
        session,
        scope=f"spools.adjust:{spool_id}",
        key=key,
        request=request,
        result_type=SpoolView,
        operation=adjust,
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
