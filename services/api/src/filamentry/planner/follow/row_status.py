"""The status of a plate's row: one ordered table, the first that applies (D5, "Row status")."""

from dataclasses import dataclass

from filamentry.imports.contracts import EstimateState
from filamentry.planner.plan_contracts import LeftOut, LeftOutBy, PlanLeftOutReason, RowStatus
from filamentry.printer.contracts import AttemptState


@dataclass(frozen=True)
class PrintOfRow:
    """The print of the plate."""

    has_ended: bool
    # The owner said how it went. A result of the printer alone still waits for that.
    is_confirmed: bool
    outcome: AttemptState
    # None: nobody counted them.
    good_pieces: int | None = None
    pieces: int | None = None

    @property
    def is_partly_good(self) -> bool:
        if self.good_pieces is None or self.pieces is None:
            return False

        return 0 < self.good_pieces < self.pieces


@dataclass(frozen=True)
class FiguresOfRow:
    """The figures that the plate has now."""

    state: EstimateState | None = None  # None: there are none
    holds_older_version: bool = False


@dataclass(frozen=True)
class RowFacts:
    print: PrintOfRow | None = None
    left_out: LeftOut | None = None
    figures: FiguresOfRow = FiguresOfRow()
    # The repeat after a fit check, without its new slice.
    waits_for_slice: bool = False
    waits_for_fit: bool = False
    # The plan needs more of one of its spools than there is.
    is_short: bool = False


_OF_REASON = {
    PlanLeftOutReason.NO_ESTIMATE: RowStatus.NO_ESTIMATE,
    PlanLeftOutReason.NEEDS_NEW_SLICE: RowStatus.NEEDS_NEW_SLICE,
    PlanLeftOutReason.OLD_ESTIMATE: RowStatus.OLD_ESTIMATE,
    PlanLeftOutReason.NOT_CONFIRMED: RowStatus.NOT_CONFIRMED,
    PlanLeftOutReason.SPOOL_NOT_WEIGHED: RowStatus.SPOOL_NOT_WEIGHED,
    PlanLeftOutReason.SPOOL_IN_USE: RowStatus.SPOOL_IN_USE,
    PlanLeftOutReason.NO_SPOOL: RowStatus.NO_SPOOL,
    PlanLeftOutReason.DEADLINE: RowStatus.DEADLINE,
    PlanLeftOutReason.TOO_LITTLE_FILAMENT: RowStatus.TOO_LITTLE_FILAMENT,
    PlanLeftOutReason.WAITS_FOR_PLATE: RowStatus.WAITS_FOR_PLATE,
    # K61 has no words for "the time to calculate was up": it could have been planned.
    PlanLeftOutReason.NOT_FOUND: RowStatus.PLANNED,
}


def row_status(facts: RowFacts) -> RowStatus:
    if facts.print is not None:
        return _of_print(facts.print)

    if facts.left_out is not None and facts.left_out.by is LeftOutBy.OWNER:
        return RowStatus.LEFT_OUT_BY_YOU

    of_figures = _of_figures(facts)

    if of_figures is not None:
        return of_figures

    if facts.left_out is not None and facts.left_out.reason is not None:
        return _OF_REASON[facts.left_out.reason]

    if facts.is_short:
        return RowStatus.TOO_LITTLE_FILAMENT

    return RowStatus.WAITS_FOR_FIT if facts.waits_for_fit else RowStatus.PLANNED


def _of_print(one: PrintOfRow) -> RowStatus:
    if not one.has_ended:
        return RowStatus.PRINTING

    if not one.is_confirmed:
        return RowStatus.TO_CONFIRM

    if one.outcome is AttemptState.CANCELLED:
        return RowStatus.PARTLY_GOOD if one.is_partly_good else RowStatus.CANCELLED

    if one.outcome is AttemptState.FAILED or one.good_pieces == 0:
        return RowStatus.PARTLY_GOOD if one.is_partly_good else RowStatus.FAILED

    return RowStatus.PARTLY_GOOD if one.is_partly_good else RowStatus.FINISHED


def _of_figures(facts: RowFacts) -> RowStatus | None:
    """What is wrong with the figures of a plate that is still to be printed."""
    if facts.waits_for_slice:
        return RowStatus.WAITS_FOR_SLICE

    figures = facts.figures

    if figures.state is None:
        return RowStatus.NO_ESTIMATE

    if figures.holds_older_version:
        return RowStatus.NEEDS_NEW_SLICE

    if figures.state is EstimateState.NOT_CONFIRMED:
        return RowStatus.NOT_CONFIRMED

    # Figures that couldn't be compared, or that miss something, count as old.
    return None if figures.state is EstimateState.CURRENT else RowStatus.OLD_ESTIMATE
