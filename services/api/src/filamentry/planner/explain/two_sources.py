"""What a proposal leaves out because of the printer source: times of another clock, and slots of a
printer that doesn't take the spool (docs/design/D9.md, "Which clock"; D0.md, "What is demo")."""

from collections.abc import Collection, Sequence
from uuid import UUID

from filamentry.planner.schemas_plan import (
    MoveView,
    PlannedLineView,
    PlanRowView,
    SpoolInPlan,
    VisitView,
)

TIMES_NOT_COMPARED = (
    "Your plan was made with another printer source, on another clock, so the times of the two"
    " plans aren't compared."
)


def moves_without_times(moves: Sequence[MoveView]) -> list[MoveView]:
    """Another place or spool. Every start differs between two clocks, which says nothing."""
    return [
        move
        for move in moves
        if move.place_before != move.place_now or _ids(move.spools_before) != _ids(move.spools_now)
    ]


def _ids(spools: Sequence[SpoolInPlan]) -> list[UUID]:
    return [spool.spool_id for spool in spools]


class SlotsShown:
    """Takes away what to load for the spools that these slots don't take."""

    def __init__(self, refused: Collection[UUID]) -> None:
        self._refused = refused

    def rows(self, rows: Sequence[PlanRowView]) -> list[PlanRowView]:
        return [row.model_copy(update={"lines": self._lines(row.lines)}) for row in rows]

    def visits(self, visits: Sequence[VisitView]) -> list[VisitView]:
        return [
            visit.model_copy(
                update={
                    "steps": [
                        step.model_copy(update={"lines": self._lines(step.lines)})
                        for step in visit.steps
                    ]
                }
            )
            for visit in visits
        ]

    def _lines(self, lines: Sequence[PlannedLineView]) -> list[PlannedLineView]:
        return [self._line(line) for line in lines]

    def _line(self, line: PlannedLineView) -> PlannedLineView:
        if line.spool is None or line.spool.spool_id not in self._refused:
            return line

        return line.model_copy(
            update={
                "slot": None,
                "takes_out": None,
                "slot_is_loaded": False,
                "slot_is_unknown": False,
            }
        )
