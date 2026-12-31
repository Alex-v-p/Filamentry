"""Read-only comparison of reserved and used filament (D5, S15)."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.quantities import Grams, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.planner.plan_store import accepted_plan
from filamentry.planner.preferences import read_settings
from filamentry.planner.schemas import Percent
from filamentry.printer import attempts, print_list, start_estimates
from filamentry.printer.contracts import AttemptState, OwnerResult
from filamentry.printer.fact_schemas import PrintOrder, PrintRow
from filamentry.spools import service as spools
from filamentry.spools.contracts import SettledUsageLine
from filamentry.spools.margin import with_margin

_MIN_PRINTS = 5
_MAX_PRINTS = 20
_MAX_EXTRA = 50
_PAGE_SIZE = 50

type _ActualSource = Literal["measured", "manual"]


@dataclass(frozen=True)
class _Colour:
    estimate_g: Decimal
    used_g: Decimal
    source: _ActualSource


@dataclass(frozen=True)
class _Print:
    attempt_id: UUID
    name: str
    ended_at: UtcInstant | None
    colours: tuple[_Colour, ...]

    def shortage(self, extra: Decimal, fixed_g: Decimal) -> Decimal:
        factor = 1 + extra / 100
        return max(
            Decimal(0),
            max(
                colour.used_g - with_margin(colour.estimate_g, factor, fixed_g)
                for colour in self.colours
            ),
        )


class ComparedPrint(BaseModel):
    attempt_id: UUID
    name: str
    ended_at: UtcInstant | None
    estimate_g: Decimal
    used_g: Decimal
    sources: list[_ActualSource]
    short_g: Decimal


class EstimateRealityView(BaseModel):
    prints: list[ComparedPrint]
    extra_percent: Percent
    fixed_g: Grams
    has_accepted_plan: bool
    difference_percent: int | None = None
    enough_count: int | None = None
    offered_percent: int | None = None
    offered_enough_count: int | None = None
    exceeds_limit: bool = False


def read_comparison(session: Session) -> EstimateRealityView:
    """Compare saved values in the caller's transaction. The route takes a single snapshot."""
    settings = read_settings(session)
    return _compare(
        list(_recent_prints(session)),
        extra=settings.extra_percent,
        fixed_g=settings.extra_g,
        has_accepted_plan=accepted_plan(session) is not None,
    )


def _recent_prints(session: Session) -> Iterator[_Print]:
    wanted = print_list.PrintFilter(results=(OwnerResult.GOOD,))
    count = 0
    offset = 0

    while count < _MAX_PRINTS:
        page = print_list.prints_page(
            session, wanted, PrintOrder.NEWEST, limit=_PAGE_SIZE, offset=offset
        )

        for row in page.items:
            sample = _sample(session, row)
            if sample is not None:
                yield sample
                count += 1
                if count == _MAX_PRINTS:
                    return

        offset += len(page.items)
        if not page.items or offset >= page.total:
            return


def _sample(session: Session, row: PrintRow) -> _Print | None:
    if (
        row.is_demo
        or row.is_imported
        or row.reported in (AttemptState.FAILED, AttemptState.CANCELLED)
    ):
        return None

    try:
        attempt = attempts.get_attempt(session, row.attempt_id)
        if (
            attempt.removed_at is not None
            or attempt.confirmed_at is None
            or not attempt.usage_confirmed
            or attempt.owner_result not in (OwnerResult.GOOD, OwnerResult.PARTLY_GOOD)
            or attempt.state in (AttemptState.RUNNING, AttemptState.FAILED, AttemptState.CANCELLED)
        ):
            return None

        # ASSUMPTION(estimate-at-start): the printer keeps link-time figures for a late link.
        estimates = start_estimates.estimates_of(attempt)
        if not estimates or any(
            not estimate.is_current or estimate.provenance is not Provenance.SLICER
            for estimate in estimates
        ):
            return None

        if len(estimates) > 1 and any(estimate.waste_missing for estimate in estimates):
            return None

        usage = spools.attempt_usage(session, row.attempt_id)
    except ConflictError, NotFoundError:
        # The print or its confirmation may have gone away after the page was read.
        return None

    if (
        usage.settlement_number != attempt.settlement_number
        or not usage.complete
        or usage.total_is_minimum
    ):
        return None

    colours = _matched_colours(session, estimates, usage.lines)
    if colours is None:
        return None

    places = spools.spools_of_print(session, row.attempt_id)
    if any(
        place.spool_id is None or place.in_slot_from is not None or place.in_slot_until is not None
        for place in places
    ):
        return None

    return _Print(
        attempt_id=row.attempt_id,
        name=row.model_name or row.name or "Unnamed print",
        ended_at=row.end.ended_by,
        colours=colours,
    )


def _matched_colours(
    session: Session,
    estimates: Sequence[start_estimates.StartEstimate],
    lines: Sequence[SettledUsageLine],
) -> tuple[_Colour, ...] | None:
    if len(lines) != len(estimates):
        return None

    named = [line.spool_id for line in lines if line.spool_id is not None]
    stock = {spool.spool_id: spool for spool in spools.list_stock(session, named)}
    by_channel: dict[int, _Colour] = {}

    for line in lines:
        spool = stock.get(line.spool_id) if line.spool_id is not None else None
        estimate = start_estimates.estimate_on(spool, estimates)
        colour = _colour(line)
        # A printer slot number isn't a slicer channel. Match the spool's filament instead.
        if (
            estimate is None
            or colour is None
            or estimate.need.grams != colour.estimate_g
            or estimate.need.channel in by_channel
        ):
            return None

        by_channel[estimate.need.channel] = colour

    return tuple(by_channel.values())


def _colour(line: SettledUsageLine) -> _Colour | None:
    if (
        line.estimate_was_current is not True
        or line.estimate_g is None
        or line.grams is None
        or line.part_after_unknown
        or line.provenance not in (Provenance.MANUAL, Provenance.MEASURED)
        or (line.provenance is Provenance.MANUAL and line.grams == line.estimate_g)
    ):
        return None

    source: _ActualSource = "measured" if line.provenance is Provenance.MEASURED else "manual"
    return _Colour(line.estimate_g, line.grams, source)


def _compare(
    samples: Sequence[_Print], *, extra: Decimal, fixed_g: Decimal, has_accepted_plan: bool
) -> EstimateRealityView:
    prints = [
        ComparedPrint(
            attempt_id=sample.attempt_id,
            name=sample.name,
            ended_at=sample.ended_at,
            estimate_g=sum((colour.estimate_g for colour in sample.colours), Decimal(0)),
            used_g=sum((colour.used_g for colour in sample.colours), Decimal(0)),
            sources=list(dict.fromkeys(colour.source for colour in sample.colours)),
            short_g=sample.shortage(extra, fixed_g),
        )
        for sample in samples
    ]
    view = EstimateRealityView(
        prints=prints, extra_percent=extra, fixed_g=fixed_g, has_accepted_plan=has_accepted_plan
    )

    count = len(prints)
    if count < _MIN_PRINTS:
        return view

    view.enough_count = sum(row.short_g == 0 for row in prints)
    allowed_short = 2 if count == _MAX_PRINTS else 1

    for percent in range(_MAX_EXTRA + 1):
        enough = sum(sample.shortage(Decimal(percent), fixed_g) == 0 for sample in samples)
        if enough >= count - allowed_short:
            if percent > extra or (count >= 10 and percent <= extra - 2):
                view.offered_percent = percent
                view.offered_enough_count = enough
            break
    else:
        view.exceeds_limit = True
        return view

    total_estimate = sum((row.estimate_g for row in prints), Decimal(0))
    total_used = sum((row.used_g for row in prints), Decimal(0))
    if total_estimate > 0:
        difference = (total_used - total_estimate) * 100 / total_estimate
        view.difference_percent = int(difference.to_integral_value(rounding=ROUND_HALF_UP))

    return view
