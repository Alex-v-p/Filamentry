"""Weighing a spool: what is sent, the question that comes with it, and what it does."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.plan_schemas import SpoolPlanOut
from filamentry.core.quantities import Grams, SignedGrams, UtcInstant
from filamentry.core.quick_contracts import QuickResult, QuickWrite
from filamentry.filament.schemas_amounts import (
    CorrectionNote,
    EmptyWeight,
    EnteredGrams,
    HoldOut,
    SpoolRefOut,
)
from filamentry.spools.administration import WeighedWhen
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.print_contracts import NotMeasuredReason
from filamentry.spools.schemas import AmountOut


class WeighQuestion(StrEnum):
    """In the order of D4, "Which question comes with a weighing". One at a time."""

    BELOW_EMPTY = "below_empty"  # raw reading only
    PRINT_RUNNING = "print_running"  # answer with ``when``
    MEASURED_PRINT = "measured_print"  # optional, after saving
    UNCONFIRMED_PRINTS = "unconfirmed_prints"  # for information
    HEAVIER = "heavier"  # value-bound warning
    SHORT = "short"  # only a note


QUICK_WEIGH_FIELDS = {"weight_only", "retain_uncounted", "basis", "version", "override_tokens"}


class WeighRequest(QuickWrite):
    """Give ``gross_g`` (the weight on the scale) or ``stated_net_g`` (grams the owner types).

    ``seen_attempt_id`` ties an optional timing answer to the print on screen. If the print
    changes, retain the reading without counting it. Quick saves offer a separate use action.
    Clients predating weight_only can still accept grams explicitly. Neither changes results.
    """

    weight_only: bool = True
    retain_uncounted: bool = True
    gross_g: EnteredGrams | None = None
    stated_net_g: EnteredGrams | None = None
    tare_g: EmptyWeight | None = None
    corrects_amount: bool = False
    note: CorrectionNote | None = None

    seen_question: WeighQuestion | None = None
    seen_attempt_id: UUID | None = None
    seen_attempt_ids: list[UUID] = Field(default_factory=list)
    when: WeighedWhen | None = None
    use_for_print: bool | None = None
    heavier_is_right: bool = False
    for_attempt_id: UUID | None = None

    @property
    def legacy(self) -> bool:
        """Old clients expect a question before writing and can explicitly accept measured use."""
        return QUICK_WEIGH_FIELDS.isdisjoint(self.model_fields_set)


class PrintInQuestion(BaseModel):
    """``can_have_ended``: the status isn't fresh, so "After it ended" is an answer too.

    ``is_certain`` false: it may be using this spool. ``has_estimate``: only that much is held.
    """

    attempt_id: UUID
    name: str | None
    started_at: UtcInstant | None
    is_certain: bool
    has_estimate: bool
    can_have_ended: bool
    result_known: bool
    same_print_open: bool


class MeasuredOut(BaseModel):
    """Grams for a print form, or a separately applicable offer with its evidence."""

    used_g: Grams | None
    reason: NotMeasuredReason | None
    attempt_id: UUID | None = None
    name: str | None = None
    version: int | None = None
    basis: str | None = None


class ApplyReading(QuickWrite):
    attempt_id: UUID
    version: int
    basis: str


class AppliedReading(QuickResult):
    used_g: Grams
    event_id: UUID


class WeighPreview(BaseModel):
    """What saving would do. Below the empty weight there is no net reading.

    A missing delta means the amount was or stays unknown. Applying the measured grams of
    one spool leaves other spools open.
    """

    spool: SpoolRefOut
    question: WeighQuestion | None
    before: AmountOut
    after: AmountOut | None
    reading_net_g: Grams | None
    delta_g: SignedGrams | None
    not_counted: NotCountedReason | None
    holds: list[HoldOut]
    prints: list[PrintInQuestion]
    used_g: Grams | None
    other_spool_stays_open: bool
    below_empty_by_g: Grams | None
    measures: MeasuredOut | None
    # What the plan wants of this spool, compared with the new weight. Null: nothing.
    plan: SpoolPlanOut | None


class SavedWithPrint(BaseModel):
    """``used_g`` null: the print was already confirmed, so the weighing was saved alone."""

    attempt_id: UUID
    name: str | None
    used_g: Grams | None
    is_complete: bool


class WeighResult(QuickResult):
    """``event_id`` is the entry in the history, for Undo."""

    spool: SpoolRefOut
    event_id: UUID
    weigh_in_id: UUID
    before: AmountOut
    after: AmountOut
    reading_net_g: Grams | None
    delta_g: SignedGrams | None
    not_counted: NotCountedReason | None
    saved_with: SavedWithPrint | None
    measures: MeasuredOut | None
    # As in ``WeighPreview``. The plan itself doesn't change by a weighing.
    plan: SpoolPlanOut | None


class SpoolToWeigh(BaseModel):
    """Null: nothing to suggest, so the owner picks one."""

    spool: SpoolRefOut | None
