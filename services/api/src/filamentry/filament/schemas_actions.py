"""Used up, in use again, labels and undo."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.plan_schemas import SpoolPlanOut
from filamentry.core.quantities import Grams, SignedGrams
from filamentry.filament.schemas_amounts import SlotRefOut, SpoolName, SpoolRefOut
from filamentry.spools.schemas import AmountOut, SpoolView

SpoolIds = Annotated[list[UUID], Field(min_length=1, max_length=500)]


class SpoolsRequest(BaseModel):
    spool_ids: SpoolIds


class UsedUpSpool(BaseModel):
    """``left``: the slot that it was in, which it leaves in the same step."""

    spool: SpoolRefOut
    net_g: SignedGrams | None
    left: SlotRefOut | None


class UsedUpResult(BaseModel):
    """``event_id`` null: all of them were used up already."""

    event_id: UUID | None
    spools: list[UsedUpSpool]


class UseAgainRequest(BaseModel):
    """``new_label`` for when another spool in use has its name by now."""

    new_label: SpoolName | None = None


class UseAgainResult(BaseModel):
    spool: SpoolRefOut
    net_g: SignedGrams | None


class LabelsPrinted(BaseModel):
    spool_ids: list[UUID]


class UndoRequest(BaseModel):
    """``also``: other entries of the same step, such as several prints that moved together."""

    also: Annotated[list[UUID], Field(max_length=100)] = []


class UndoneAmount(BaseModel):
    """Equal amounts are "No change": the spool was weighed since."""

    spool: SpoolRefOut
    net_g_before: SignedGrams | None
    net_g_after: SignedGrams | None
    # "White is then 12 g short." Null: the plan wants nothing of it.
    plan: SpoolPlanOut | None


class BackInSlot(BaseModel):
    """``is_back`` false: the spool is not in a slot now. ``left``: the slot it was taken out of,
    because undoing marks it as used up again."""

    spool: SpoolRefOut
    is_back: bool
    left: SlotRefOut | None


class UndoResult(BaseModel):
    """``event_ids`` are the entries of the undo, empty in a preview."""

    event_ids: list[UUID]
    amounts: list[UndoneAmount]
    back_in_slot: list[BackInSlot]


class AdjustedSpool(SpoolView):
    """The spool after filament was added or thrown away, with the entry that Undo takes back."""

    event_id: UUID


class DeletedSpool(BaseModel):
    spool_id: UUID


class AmountPreview(BaseModel):
    """What a change would do to one spool. Stores nothing."""

    before: AmountOut
    after: AmountOut
    # "Your plan needs 162 g and still fits." Null: the plan wants nothing of this spool.
    plan: SpoolPlanOut | None


class FilamentLeft(BaseModel):
    """What the weights of a new spool give. Null: unknown, or less than the empty spool."""

    net_g: Grams | None
