"""HTTP routes of the Filament pages. Thin: validation and calls to the service.

Adding, editing, the empty weight and deleting are in ``spools``. Throwing filament away is served
here at the address of that module, because a sample spool needs the clock of the recording. The
fixed paths come before ``/spools/{spool_id}``.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.auth.dependencies import OwnerDep
from filamentry.core.database import SessionDep
from filamentry.core.errors import InvalidInputError
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.core.text import StorableText
from filamentry.filament import service
from filamentry.filament.schemas_actions import (
    AdjustedSpool,
    AmountPreview,
    DeletedSpool,
    FilamentLeft,
    LabelsPrinted,
    SpoolsRequest,
    UndoRequest,
    UndoResult,
    UseAgainRequest,
    UseAgainResult,
    UsedUpResult,
)
from filamentry.filament.schemas_amounts import EmptyWeight, EnteredGrams
from filamentry.filament.schemas_list import FilamentList, ListView
from filamentry.filament.schemas_slots import (
    ColourAnswerRequest,
    FilamentSlots,
    LateSwapMove,
    LateSwapRequest,
    LateSwapResult,
    SlotChanged,
    SlotChangeRequest,
    SlotColourKept,
    SlotPreview,
)
from filamentry.filament.schemas_spool import HistoryLineOut, NewSpoolStart, SpoolPage
from filamentry.filament.schemas_weighing import (
    SpoolToWeigh,
    WeighPreview,
    WeighRequest,
    WeighResult,
)
from filamentry.spools import service as spools
from filamentry.spools.administration import EntryKind
from filamentry.spools.schemas import AdjustmentRequest

filament_router = APIRouter(prefix="/filament", tags=["filament"])
# At the address of ``spools``, which can't know the clock of the recorded demo.
spools_router = APIRouter(prefix="/spools", tags=["spools"])

Text = Annotated[StorableText | None, Query(max_length=60)]
WeightQuery = Annotated[EnteredGrams, Query()]
EmptyWeightQuery = Annotated[EmptyWeight, Query()]


# --- The page -------------------------------------------------------------------------------------


@filament_router.get("")
def list_filament(session: SessionDep, view: Annotated[ListView, Query()]) -> FilamentList:
    """Every spool that matches, with the counts of the filters and what is in the way."""
    return service.list_filament(session, view)


@filament_router.get("/new-spool")
def get_new_spool(
    session: SessionDep, colour: Text = None, material: Text = None, brand: Text = None
) -> NewSpoolStart:
    """What the form for a new spool starts with."""
    return service.new_spool_start(session, colour=colour, material=material, brand=brand)


@filament_router.get("/new-spool/filament-left")
def preview_filament_left(gross_g: WeightQuery, tare_g: EmptyWeightQuery) -> FilamentLeft:
    """What the two weights of a spool that is being added give."""
    return service.filament_left(gross_g, tare_g)


@filament_router.post("/used-up")
def mark_used_up(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: SpoolsRequest
) -> UsedUpResult:
    """All of these spools, or none."""
    return run_once(
        session,
        scope="filament.used_up",
        key=key,
        request=request,
        result_type=UsedUpResult,
        operation=lambda: service.mark_used_up(session, actor, request.spool_ids),
    )


@filament_router.post("/labels/printed")
def mark_labels_printed(
    session: SessionDep, key: IdempotencyKey, request: SpoolsRequest
) -> LabelsPrinted:
    """The print window opened with these labels."""

    def mark() -> LabelsPrinted:
        spools.mark_labels_printed(session, request.spool_ids)

        return LabelsPrinted(spool_ids=request.spool_ids)

    return run_once(
        session,
        scope="filament.labels_printed",
        key=key,
        request=request,
        result_type=LabelsPrinted,
        operation=mark,
    )


# --- Slots ----------------------------------------------------------------------------------------


@filament_router.get("/slots")
def get_slots(session: SessionDep) -> FilamentSlots:
    """What is in the slots and on the spool holder of the source that is followed. "Off" and the
    own printer share the owner's own slots, which are always there."""
    return service.filament_slots(session)


@filament_router.post("/slots/preview")
def preview_slot_change(session: SessionDep, request: SlotChangeRequest) -> SlotPreview:
    """Which prints get another or a second spool. Stores nothing."""
    return service.preview_slot_change(session, request)


@filament_router.put("/slots")
def change_slot(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: SlotChangeRequest
) -> SlotChanged:
    return run_once(
        session,
        scope="filament.change_slot",
        key=key,
        request=request,
        result_type=SlotChanged,
        operation=lambda: service.change_slot(session, actor, request),
    )


@filament_router.post("/slots/late-swap")
def move_late_swap(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: LateSwapRequest
) -> LateSwapResult:
    """Moves the grams of confirmed prints to the spool that was in the slot after all."""
    return run_once(
        session,
        scope="filament.late_swap",
        key=key,
        request=request,
        result_type=LateSwapResult,
        operation=lambda: service.move_late_swap(session, actor, request, key),
    )


@filament_router.get("/slots/late-swap/preview")
def preview_late_swap(
    session: SessionDep,
    to_spool_id: UUID,
    attempt_id: Annotated[list[UUID], Query(min_length=1, max_length=100)],
    settlement_number: Annotated[list[int], Query(min_length=1, max_length=100)],
    from_spool_id: Annotated[list[UUID], Query(min_length=1, max_length=100)],
    channel: Annotated[list[int] | None, Query(max_length=100)] = None,
) -> LateSwapResult:
    """Both spools before and after the move. The lists name one print at each place. ``channel``: 0
    for a print whose line has no slot; without the list, everything on the spools moves."""
    channels = channel or [0] * len(attempt_id)

    if not len(attempt_id) == len(settlement_number) == len(from_spool_id) == len(channels):
        raise InvalidInputError("Name each print with its number and its spool.")

    moves = [
        LateSwapMove(
            attempt_id=print_id,
            settlement_number=number,
            from_spool_id=spool_id,
            channel=slot or None,
        )
        for print_id, number, spool_id, slot in zip(
            attempt_id, settlement_number, from_spool_id, channels, strict=True
        )
    ]

    return service.preview_late_swap(session, LateSwapRequest(to_spool_id=to_spool_id, moves=moves))


@filament_router.put("/slots/colour-answer")
def answer_slot_colour(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, request: ColourAnswerRequest
) -> SlotColourKept:
    """The spool is right, although the printer reports another colour there."""
    return run_once(
        session,
        scope="filament.slot_colour",
        key=key,
        request=request,
        result_type=SlotColourKept,
        operation=lambda: service.answer_slot_colour(session, actor, request),
    )


# --- Weighing -------------------------------------------------------------------------------------


@filament_router.get("/weigh/next")
def get_spool_to_weigh(
    session: SessionDep,
    weighed: Annotated[list[UUID] | None, Query(alias="not", max_length=500)] = None,
) -> SpoolToWeigh:
    """The spool to suggest. With ``not``, the spools weighed since the drawer opened, the one for
    "Save and weigh next"."""
    return service.spool_to_weigh(session, weighed=weighed or (), is_next=weighed is not None)


@filament_router.post("/spools/{spool_id}/weigh-ins/preview")
def preview_weigh_in(session: SessionDep, spool_id: UUID, request: WeighRequest) -> WeighPreview:
    """What saving would do, and the question that comes with it. Stores nothing."""
    return service.preview_weighing(session, spool_id, request)


@filament_router.post("/spools/{spool_id}/weigh-ins", status_code=201)
def add_weigh_in(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    spool_id: UUID,
    request: WeighRequest,
) -> WeighResult:
    """Record the reading alone. A heavier amount can require a fresh override."""
    # A pending save from an older client must still match its stored request fingerprint.
    added = {"weight_only", "retain_uncounted", "basis", "version", "override_tokens"}
    legacy = added.isdisjoint(request.model_fields_set)
    return run_once(
        session,
        scope=f"filament.weigh:{spool_id}",
        key=key,
        request=request.model_dump(mode="json", exclude=added) if legacy else request,
        result_type=WeighResult,
        operation=lambda: service.save_weighing(session, actor, spool_id, request, key),
    )


# --- One spool ------------------------------------------------------------------------------------


@filament_router.get("/spools/{spool_id}")
def get_spool_page(session: SessionDep, spool_id: UUID) -> SpoolPage:
    """The figures of one spool. Its description is at ``GET /spools/{spool_id}``."""
    return service.spool_page(session, spool_id)


@filament_router.get("/spools/{spool_id}/history")
def list_spool_history(
    session: SessionDep, spool_id: UUID, limit: Limit = 24, offset: Offset = 0
) -> Page[HistoryLineOut]:
    """What went on and off, newest first."""
    return service.spool_history(session, spool_id, limit=limit, offset=offset)


@filament_router.post("/spools/{spool_id}/use-again")
def use_spool_again(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    spool_id: UUID,
    request: UseAgainRequest,
) -> UseAgainResult:
    return run_once(
        session,
        scope=f"filament.use_again:{spool_id}",
        key=key,
        request=request,
        result_type=UseAgainResult,
        operation=lambda: service.use_again(session, actor, spool_id, request.new_label),
    )


@filament_router.get("/spools/{spool_id}/adjustments/preview")
def preview_adjustment(
    session: SessionDep, spool_id: UUID, kind: EntryKind, grams: WeightQuery
) -> AmountPreview:
    """What adding or throwing away would leave."""
    request = AdjustmentRequest(kind=kind, grams=grams)

    return service.preview_adjustment(session, spool_id, request)


@filament_router.delete("/spools/{spool_id}")
def delete_spool(
    session: SessionDep, actor: OwnerDep, key: IdempotencyKey, spool_id: UUID
) -> DeletedSpool:
    """For good: only a used up spool that no print used (``SpoolPage.can_be_deleted``)."""
    return run_once(
        session,
        scope=f"filament.delete_spool:{spool_id}",
        key=key,
        request={"spool_id": str(spool_id)},
        result_type=DeletedSpool,
        operation=lambda: service.delete_spool(session, actor, spool_id),
    )


@spools_router.post("/{spool_id}/adjustments", status_code=201)
def adjust_spool(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    spool_id: UUID,
    request: AdjustmentRequest,
) -> AdjustedSpool:
    """Filament added or thrown away, with an optional note."""
    return run_once(
        session,
        scope=f"spools.adjust:{spool_id}",
        key=key,
        request=request,
        result_type=AdjustedSpool,
        operation=lambda: service.adjust_spool(session, actor, spool_id, request),
    )


# --- Undo -----------------------------------------------------------------------------------------


@filament_router.post("/undo/{event_id}/preview")
def preview_undo(session: SessionDep, event_id: UUID, request: UndoRequest) -> UndoResult:
    """The amounts before and after, or the refusal. Stores nothing."""
    return service.preview_undo(session, [event_id, *request.also])


@filament_router.post("/undo/{event_id}")
def undo_entry(
    session: SessionDep,
    actor: OwnerDep,
    key: IdempotencyKey,
    event_id: UUID,
    request: UndoRequest,
) -> UndoResult:
    """Undoes an entry about filament, together with the others of the same step."""
    return run_once(
        session,
        scope=f"filament.undo:{event_id}",
        key=key,
        request=request,
        result_type=UndoResult,
        operation=lambda: service.undo(session, actor, [event_id, *request.also]),
    )


router = APIRouter()
router.include_router(filament_router)
router.include_router(spools_router)
