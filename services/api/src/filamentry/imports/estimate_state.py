"""The one place that decides whether an estimate may be used for a plan.

An old or unconfirmed estimate never counts as fitting, and its grams are never taken as the need.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import ChannelRequirement, EstimateState
from filamentry.imports.models import Estimate, ImportRecord, Slice


@dataclass(frozen=True)
class JudgedEstimate:
    state: EstimateState
    # Read from a file without a shape, such as a plain .gcode.
    is_without_shape: bool

    def waste_missing(
        self, channels: Sequence[ChannelRequirement], grams_include_waste: bool | None
    ) -> bool:
        """Two or more colours, while the file probably leaves out what a change of colour takes."""
        used = [channel for channel in channels if channel.grams != 0]

        return self.is_without_shape and not grams_include_waste and len(used) >= 2


def judge_estimates(session: Session, estimates: Sequence[Estimate]) -> dict[UUID, JudgedEstimate]:
    """Per estimate ID, in one query for all of them."""
    has_shape = _shape_per_slice(session, [one.slice_id for one in estimates if one.slice_id])

    return {
        one.id: _judge(one, has_shape=one.slice_id is None or has_shape.get(one.slice_id, False))
        for one in estimates
    }


def estimate_states(
    session: Session, plate_ids: Sequence[UUID]
) -> dict[UUID, EstimateState | None]:
    """The state of the estimate that counts for each plate. None: it has no estimate."""
    counting = counting_estimates(session, plate_ids)
    judged = judge_estimates(session, list(counting.values()))

    return {
        plate_id: judged[counting[plate_id].id].state if plate_id in counting else None
        for plate_id in plate_ids
    }


def counting_estimates(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, Estimate]:
    """The newest accepted estimate per plate that nothing replaced."""
    rows = session.scalars(
        select(Estimate)
        .where(
            Estimate.plate_id.in_(plate_ids),
            Estimate.superseded_by_id.is_(None),
            Estimate.accepted_at.is_not(None),
        )
        .order_by(Estimate.accepted_at, Estimate.id)
    )

    # Oldest first, so the newest one is the one that stays.
    return {row.plate_id: row for row in rows}


def _judge(estimate: Estimate, *, has_shape: bool) -> JudgedEstimate:
    if estimate.stale_reason is not None:
        state = EstimateState.OLD
    elif not has_shape:
        # ASSUMPTION(confirm-estimate): nobody can confirm one yet, so without a shape to compare
        # it always waits for that.
        state = EstimateState.NOT_CONFIRMED
    else:
        state = EstimateState.CURRENT

    return JudgedEstimate(state, is_without_shape=not has_shape)


def _shape_per_slice(session: Session, slice_ids: Sequence[UUID]) -> Mapping[UUID, bool]:
    """Whether the sliced file holds a shape. A slice whose file can't be checked is left out,
    and then nobody can say that its estimate fits."""
    rows = session.execute(
        select(Slice.id, ImportRecord.found["geometry"]["triangle_count"].as_string())
        .join(ImportRecord, ImportRecord.model_file_id == Slice.model_file_id)
        .where(Slice.id.in_(slice_ids), ImportRecord.found.is_not(None))
    )

    return {slice_id: triangles is not None for slice_id, triangles in rows}
