"""The one place that says whether the figures of a plate count.

The rule itself is in ``figures/``; here it is read for stored plates. A state is never stored: a
plate can change without anybody touching its figures.
"""

import hashlib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import (
    ComparedValue,
    DateInFile,
    DateNote,
    EstimateState,
    EstimateVerdict,
    PlateRequirement,
)
from filamentry.imports.figure_catch_up import present_states
from filamentry.imports.figures.facts import Moment
from filamentry.imports.figures.findings import Difference
from filamentry.imports.figures.plate_state import PlateState, SetState
from filamentry.imports.figures.state import State, Verdict
from filamentry.imports.models import Estimate


def estimate_state(plate: PlateRequirement) -> EstimateState | None:
    """None: the plate has no figures."""
    return plate.state.state if plate.state else None


def counts(plate: PlateRequirement) -> bool:
    """Only current figures are planned, newly reserved or added up."""
    return estimate_state(plate) is EstimateState.CURRENT


@dataclass(frozen=True)
class JudgedEstimate:
    """The figures in use on a plate, with their state now."""

    estimate: Estimate
    entry: SetState
    verdict: EstimateVerdict
    # The mark that stays with figures of a file without a shape.
    is_without_shape: bool
    # The state without looking at the time.
    state_of_grams: EstimateState
    # Without looking at the time or at a colour of which the grams are missing.
    state_of_known_grams: EstimateState

    @property
    def state(self) -> EstimateState:
        return self.verdict.state


def judge_plates(
    session: Session, plate_ids: Sequence[UUID], states: Mapping[UUID, PlateState] | None = None
) -> dict[UUID, JudgedEstimate]:
    """The plates that have figures, in a fixed number of queries."""
    states = present_states(session, plate_ids) if states is None else states
    in_use = {
        plate_id: entry
        for plate_id, state in states.items()
        if (entry := state.in_use()) is not None
    }
    rows = rows_by_id(session, [UUID(entry.figures.id) for entry in in_use.values()])
    judged = {}

    for plate_id, entry in in_use.items():
        row = rows.get(UUID(entry.figures.id))

        if row is not None:
            verdict = states[plate_id].verdict(entry.figures.id)
            judged[plate_id] = JudgedEstimate(
                row,
                entry,
                verdict_out(verdict),
                verdict.shape_not_checked,
                state_out(verdict.state_of_grams),
                state_out(verdict.state_of_known_grams),
            )

    return judged


def rows_by_id(session: Session, estimate_ids: Collection[UUID]) -> dict[UUID, Estimate]:
    rows = session.scalars(select(Estimate).where(Estimate.id.in_(estimate_ids)))

    return {row.id: row for row in rows}


def estimate_states(
    session: Session, plate_ids: Sequence[UUID]
) -> dict[UUID, EstimateState | None]:
    """The state of the figures in use for each plate. None: it has none."""
    judged = judge_plates(session, plate_ids)

    return {
        plate_id: judged[plate_id].state if plate_id in judged else None for plate_id in plate_ids
    }


def states_of_known_grams(
    session: Session, plate_ids: Sequence[UUID]
) -> dict[UUID, EstimateState | None]:
    """For a print that is running or not confirmed, never for a plan: whether the grams that the
    figures in use do know count, colour by colour.

    A missing time or another missing colour says nothing about them (D3, States). A colour whose
    own grams are None stays unknown.
    """
    judged = judge_plates(session, plate_ids)

    return {
        plate_id: judged[plate_id].state_of_known_grams if plate_id in judged else None
        for plate_id in plate_ids
    }


def outcome_key(state: PlateState, set_id: str) -> str:
    """What the page showed about one set of figures: its state, its reasons and its place.

    The keys of several plates are joined with a dot, in any order.
    """
    in_use = state.in_use(state.sets[set_id].figures.for_filaments)
    shown = (
        set_id,
        verdict_out(state.verdict(set_id)),
        state.sets[set_id].place.value,
        in_use.figures.id if in_use else None,
    )

    return hashlib.sha256(repr(shown).encode()).hexdigest()[:32]


# --- The verdict for others -----------------------------------------------------------------------


def verdict_out(verdict: Verdict) -> EstimateVerdict:
    by_date = verdict.by_date

    return EstimateVerdict(
        state=state_out(verdict.state),
        reason=verdict.reason.value if verdict.reason else None,
        differences=values_out(verdict.differences),
        not_checked=tuple(row.code for row in verdict.not_checked),
        missing_in_both=tuple(row.code for row in verdict.missing_in_both),
        not_compared=tuple(row.code for row in verdict.not_compared),
        by_date=(
            DateNote(by_date.outcome.value, tuple(date_out(one) for one in by_date.moments))
            if by_date
            else None
        ),
        shape_reading=verdict.shape.value,
        has_project=verdict.has_project,
    )


def values_out(differences: Sequence[Difference]) -> tuple[ComparedValue, ...]:
    return tuple(ComparedValue(one.row.code, one.now, one.made_for, one.key) for one in differences)


def state_out(state: State) -> EstimateState:
    return EstimateState(state.value)


def date_out(moment: Moment) -> DateInFile:
    return DateInFile(moment.day, moment.at)
