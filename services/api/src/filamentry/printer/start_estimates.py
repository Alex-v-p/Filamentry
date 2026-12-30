"""The slicer's figures that a print started with, kept beside its result (D6; D5, "Slicer and
real use").

A plate that gets another estimate later doesn't make the figure of an earlier print old, and never
replaces it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState
from filamentry.printer.contents import known_plate, used_channels
from filamentry.printer.models import Attempt
from filamentry.printer.print_filaments import is_same_filament, waste_missing
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock, UsageLine


@dataclass(frozen=True)
class StartEstimate:
    """One filament of the plate, by the number of the slicer, which is never a slot."""

    need: ChannelRequirement
    provenance: Provenance | None
    # Of its grams: a missing print time says nothing about them. None: the plate has no estimate.
    state: EstimateState | None
    waste_missing: bool = False

    @property
    def is_current(self) -> bool:
        is_known = self.need.grams is not None and self.provenance is not None

        return self.state is EstimateState.CURRENT and is_known


_ESTIMATES = TypeAdapter(tuple[StartEstimate, ...])


def keep(session: Session, attempt: Attempt) -> None:
    """Call it when the print gets a plate; another plate brings its own figures.

    ASSUMPTION(estimate-at-start): a print that is linked after it began keeps the figures of the
    moment of linking, because ``imports`` can't say which estimate counted at an earlier time.
    """
    plate = known_plate(session, attempt.plate_id)

    if plate is None:
        attempt.start_estimates = None
        return

    state = imports.states_of_known_grams(session, [plate.plate_id]).get(plate.plate_id)
    leaves_out_waste = waste_missing(session, plate)
    stored: list[Any] = _ESTIMATES.dump_python(
        tuple(
            StartEstimate(
                need=need,
                provenance=plate.estimate_provenance,
                state=state,
                waste_missing=leaves_out_waste,
            )
            for need in used_channels(plate)
        ),
        mode="json",
    )
    attempt.start_estimates = stored


def estimates_of(attempt: Attempt) -> tuple[StartEstimate, ...]:
    # MANUAL describes who entered a plate figure. Adopting it never makes it an
    # owner's measurement of actual consumption.
    return tuple(
        replace(one, provenance=Provenance.PREDICTED)
        if one.provenance is Provenance.MANUAL
        else one
        for one in _ESTIMATES.validate_python(attempt.start_estimates or ())
    )


def start_grams(attempt: Attempt) -> Decimal | None:
    estimates = estimates_of(attempt)
    if not estimates or not all(one.is_current and not one.waste_missing for one in estimates):
        return None
    return sum((one.need.grams for one in estimates if one.need.grams is not None), Decimal(0))


def estimate_on(
    stock: SpoolStock | None, estimates: Sequence[StartEstimate]
) -> StartEstimate | None:
    """The figure of the filament that is on this spool. None as well when two may be meant."""
    if stock is None:
        return None

    found = [one for one in estimates if is_same_filament(stock, one.need)]

    return found[0] if len(found) == 1 else None


def with_estimates(
    session: Session, attempt: Attempt, lines: Sequence[UsageLine]
) -> tuple[UsageLine, ...]:
    """The lines with the figure that the print started with, for the ledger to keep."""
    estimates = estimates_of(attempt)
    named = [line.spool_id for line in lines if line.spool_id is not None]

    if not estimates or not named:
        return tuple(lines)

    stock = {one.spool_id: one for one in spools.list_stock(session, named)}
    completed = []

    for line in lines:
        known = None if line.spool_id is None else estimate_on(stock.get(line.spool_id), estimates)

        if known is not None:
            is_from_it = line.provenance is known.provenance
            line = replace(
                line,
                estimate_g=known.need.grams,
                estimate_was_current=known.is_current,
                waste_missing=known.waste_missing and is_from_it,
            )

        completed.append(line)

    return tuple(completed)
