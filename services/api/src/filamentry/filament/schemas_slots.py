"""What is in the printer: the slots, a change of one and what that does to prints."""

from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.quick_contracts import QuickResult, QuickWrite
from filamentry.core.signals import Provenance
from filamentry.filament.schemas_amounts import SlotRefOut, SpoolRefOut
from filamentry.printer.contracts import SourceKind
from filamentry.spools.contracts import SlotContent, SlotKind
from filamentry.spools.schemas import AmountOut


class SlotOut(BaseModel):
    """One place. ``in_use``: the printer says that this slot is active; look at the page's
    ``active_is_fresh`` for whether that is now or was then.

    ``colour_note``: the colour that the printer reports there, when that is another one than the
    spool has and the owner didn't say yet that the spool is right.
    """

    slot_kind: SlotKind
    channel: int | None
    content: SlotContent
    spool: SpoolRefOut | None
    amount: AmountOut | None
    since: UtcInstant | None
    since_unknown: bool
    in_use: bool
    colour_note: str | None
    # A running print uses the spool, and it was last weighed before that print started.
    is_before_running_print: bool


class FilamentSlots(BaseModel):
    """The slots of the printer that is followed, and the spool holder. Send ``printer_id`` back
    with a change.

    ``now`` is the present for slot changes: the furthest moment of the recorded demo, else the real
    time. ``active_channel`` null: nobody knows which slot is in use. ``active_seen_at`` is when
    the printer last said something about its slots.
    """

    source: SourceKind
    printer_id: UUID
    now: UtcInstant
    has_unreported_slots: bool
    slots: list[SlotOut]
    holder: SlotOut
    active_channel: int | None
    active_is_fresh: bool
    active_seen_at: UtcInstant | None
    basis: str | None = None


class SlotChangeRequest(QuickWrite):
    """What the owner says is in a slot, and since when.

    ``since`` null is "Just now", ``since_unknown`` "I don't know". ``move`` takes the spool out of
    the slot it is in now; without it that is refused (409 ``spool_in_other_slot``).
    """

    printer_id: UUID
    slot_kind: SlotKind
    channel: Annotated[int, Field(ge=1, le=64)] | None = None
    content: SlotContent
    spool_id: UUID | None = None
    since: UtcInstant | None = None
    since_unknown: bool = False
    move: bool = False
    # Omit the new defaults when hashing requests from existing clients.
    basis: str | None = Field(default=None, exclude_if=lambda value: value is None)
    version: int | None = Field(default=None, exclude_if=lambda value: value is None)
    override_tokens: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def _names_its_spool(self) -> Self:
        if (self.content is SlotContent.SPOOL) != (self.spool_id is not None):
            raise ValueError("Name the spool that is in the slot, and only then.")

        if self.slot_kind is SlotKind.UNKNOWN:
            raise ValueError("Choose a slot or the spool holder.")

        return self


class PrintChange(StrEnum):
    """What happens to a running or unconfirmed print."""

    MOVES = "moves"  # it used the new spool from its start
    JOINS = "joins"  # it has both spools, and asks the grams of each
    ASKS = "asks"  # it loses its spool, and asks which one it used


class ChangedPrint(BaseModel):
    """``has_unknown_spool``: for a part of the print nobody will know what was in the slot."""

    attempt_id: UUID
    name: str | None
    is_running: bool
    started_at: UtcInstant | None
    change: PrintChange
    before: list[SpoolRefOut]
    after: list[SpoolRefOut]
    has_unknown_spool: bool


class SpoolAfter(BaseModel):
    spool: SpoolRefOut
    before: AmountOut
    after: AmountOut


class ConfirmedPrint(BaseModel):
    """A confirmed print whose grams came off a spool that wasn't in the slot after all.

    ``channel``: the slot of the line with these grams, to give back with the move. Null: the line
    has none.
    """

    attempt_id: UUID
    name: str | None
    started_at: UtcInstant | None
    settlement_number: int
    from_spool: SpoolRefOut
    channel: int | None
    grams: Grams | None
    provenance: Provenance | None = None


class SlotPreview(BaseModel):
    """``leaves``: where the chosen spool is now. ``spools``: those of which the figures change.

    ``confirmed_prints_that_stay``: the change says that their spool wasn't in the slot, but there
    is no other spool to move their grams to, so nothing is asked after saving.
    """

    leaves: SlotRefOut | None
    prints: list[ChangedPrint]
    spools: list[SpoolAfter]
    confirmed_prints_that_stay: list[ConfirmedPrint]


class SlotChanged(QuickResult):
    """``event_id`` null: nothing changed. ``confirmed_prints``: ask what to do with their grams.

    The grams can move to ``grams_can_move_to``: the new spool, or the one that was in the slot
    before when the present one went in later than was said. ``reopened_prints`` are confirmed and
    got a second spool, or an unknown one, so they wait for its grams.
    """

    changed: bool
    slot: SlotRefOut
    since: UtcInstant | None
    left: SlotRefOut | None
    confirmed_prints: list[ConfirmedPrint]
    grams_can_move_to: SpoolRefOut | None
    reopened_prints: list[UUID]


class LateSwapMove(BaseModel):
    """``channel``: that of the ``ConfirmedPrint``. Null: everything on that spool."""

    attempt_id: UUID
    settlement_number: int
    from_spool_id: UUID
    channel: Annotated[int, Field(ge=1, le=64)] | None = None


class LateSwapRequest(BaseModel):
    """ "Move it to Black C": the grams of these confirmed prints, in one step."""

    to_spool_id: UUID
    moves: Annotated[list[LateSwapMove], Field(min_length=1, max_length=100)]


class LateSwapResult(QuickResult):
    """``event_ids``: one entry per print, to undo together; empty when that isn't possible.

    ``left_out``: prints to which this no longer applies, because they were corrected or moved in
    the meantime, the slot change was undone or corrected, or the spool is used up by now.
    """

    event_ids: list[UUID]
    moved: list[UUID]
    left_out: list[UUID]
    spools: list[SpoolAfter]
    reopened_prints: list[UUID] = Field(default_factory=list, json_schema_extra={"default": []})


class SlotColourKept(FilamentSlots):
    """``event_id`` null: that was said already, so there is nothing to undo."""

    event_id: UUID | None


class ColourAnswerRequest(BaseModel):
    """ "White is right", although the printer reports this colour there."""

    printer_id: UUID
    slot_kind: SlotKind
    channel: Annotated[int, Field(ge=1, le=64)] | None = None
    spool_id: UUID
    reported_colour: Annotated[str, Field(min_length=1, max_length=60)]
