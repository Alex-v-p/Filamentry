"""Requests and answers of accepting, turning down, undoing, removing and earlier versions."""

from typing import Self
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.quick_contracts import QuickResult, QuickWrite, UndoRef
from filamentry.planner.plan_contracts import AcceptedPlan, PrintedBefore
from filamentry.planner.schemas_builds import FitAnswers
from filamentry.planner.schemas_plan import (
    CauseView,
    DayView,
    MoveView,
    PlanRowView,
    PlanSummaryView,
    SpoolInPlan,
    TotalsView,
)


class PrintedBeforeAnswer(BaseModel):
    project_id: UUID
    revision_id: UUID
    use_them: bool
    offered: int  # the number of pieces that the page showed

    def to_answer(self) -> PrintedBefore:
        return PrintedBefore(self.project_id, self.revision_id, self.use_them, self.offered)


class AcceptPlanRequest(QuickWrite):
    """A 409 has one of the codes of ``PlanRefusal``, and then nothing was saved."""

    basis: str  # as in ``ProposalView``
    printed_before: list[PrintedBeforeAnswer] = Field(default_factory=list)
    feasible_only: bool = False


class AcceptChange(BaseModel):
    """Makes the plan that a preview showed and accepts it, in one step or not at all.

    After weighing a spool, and for "Accept new plan" when a part doesn't fit. An open proposal
    isn't replaced by it.
    """

    offer: str  # as in ``PreviewView`` and ``PanelView``
    fit: FitAnswers | None = None


class AcceptedView(QuickResult):
    plan_id: UUID
    number: int
    was_accepted: bool  # by an earlier request: nothing changed now
    event_id: UUID | None  # for Undo
    reserved_g: Grams
    spools: int

    @classmethod
    def of(cls, accepted: AcceptedPlan, *, undoable: bool = True) -> Self:
        view = cls.model_validate(accepted, from_attributes=True)
        if undoable and accepted.event_id is not None:
            view.undo = UndoRef(kind="planner", id=accepted.event_id)

        return view


class TurnDownRequest(BaseModel):
    """ "Keep my plan". Without an accepted plan there is only "Not now", which saves nothing."""

    basis: str


class TurnedDownView(BaseModel):
    plan_id: UUID


# --- Removing the plan ----------------------------------------------------------------------------


class HeldSpoolView(BaseModel):
    spool: SpoolInPlan
    grams: Grams


class RemovePlanPreview(BaseModel):
    """What "Remove plan" frees, and what goes on being held for prints that started."""

    plan_id: UUID
    freed_g: Grams
    freed: list[HeldSpoolView]
    kept_g: Grams
    kept: list[HeldSpoolView]
    # Names of the plates that keep their filament until their print is confirmed.
    kept_for: list[str]
    # Spools of the plan that stay in use by a print outside it.
    still_in_use: list[SpoolInPlan]


class RemovePlanRequest(BaseModel):
    plan_id: UUID  # the accepted plan that the page showed


class PlanRemovedView(BaseModel):
    freed_g: Grams
    kept_g: Grams
    has_open_project: bool


# --- Earlier versions -----------------------------------------------------------------------------


class ProposeAgain(BaseModel):
    """What "Propose this order again" is about: null when nothing of it can be planned."""

    can_propose: bool
    printed_since: int  # plates of it that are finished, and are left out


class VersionView(BaseModel):
    """One version, compared with the version that was accepted before it. A plan that was turned
    down is compared with the plan in use then."""

    summary: PlanSummaryView
    causes: list[CauseView]
    is_first: bool
    before: TotalsView | None
    moves: list[MoveView]
    rows: list[PlanRowView]
    days: list[DayView]
    kept_risk_at: UtcInstant | None  # "Keep the plan" on a risky plate
    propose_again: ProposeAgain | None  # null: it is the accepted plan
