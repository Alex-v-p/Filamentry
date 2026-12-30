"""Where the grams of a form come from. A figure of a weighing or of the slicer is compared with the
server's own, so that an old form never books a guess as measured."""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from filamentry.core.errors import InvalidInputError
from filamentry.core.signals import Provenance
from filamentry.printer import start_estimates
from filamentry.printer.contents import known_plate
from filamentry.printer.models import Attempt
from filamentry.printer.saved_form import as_usage
from filamentry.spools import service as spools
from filamentry.spools.contracts import UsageLine
from filamentry.spools.print_contracts import Measured


def left_for_line(used_g: Decimal, line: UsageLine, lines: Sequence[UsageLine]) -> Decimal | None:
    """What a weighing leaves for this line, of ``used_g`` that came off its spool in all.

    None when nobody can tell: another line of the spool is open too, or the others already have
    more than was measured.
    """
    others = [one for one in lines if one.spool_id == line.spool_id and one.channel != line.channel]
    known = [one.grams for one in others if one.grams is not None]

    if len(known) < len(others):
        return None

    rest_g = used_g - sum(known, Decimal(0))

    return rest_g if rest_g >= 0 else None


def check(session: Session, attempt: Attempt, lines: tuple[UsageLine, ...]) -> None:
    """The owner typed the grams, or took over the figure of a weighing or of the slicer. Such a
    figure is compared with the server's own, so an old form never books it as measured."""
    kept = {(line.spool_id, line.provenance, line.grams) for line in as_usage(attempt.usage_lines)}

    estimates = start_estimates.estimates_of(attempt)
    current: tuple[start_estimates.StartEstimate, ...] | None = None
    claimed: set[int] = set()
    for line in lines:
        if line.grams is None or line.provenance is Provenance.MANUAL:
            continue

        # A channel can supply one estimate, even if several spools match its colour.
        if line.provenance is not Provenance.MEASURED:
            eligible = [
                one
                for one in estimates
                if one.provenance is line.provenance and one.need.grams == line.grams
            ]
            if not eligible:
                # A print can predate the plate's figures. These must also be claimed once.
                if current is None:
                    plate = known_plate(session, attempt.plate_id)
                    current = (
                        ()
                        if plate is None
                        else tuple(
                            start_estimates.StartEstimate(
                                need=need,
                                provenance=Provenance.PREDICTED
                                if plate.estimate_provenance is Provenance.MANUAL
                                else plate.estimate_provenance,
                                state=None,
                            )
                            for need in plate.channels
                        )
                    )
                eligible = [
                    one
                    for one in current
                    if one.provenance is line.provenance and one.need.grams == line.grams
                ]
            if line.spool_id and len(eligible) > 1:
                stock = spools.list_stock(session, [line.spool_id])
                if stock:
                    matched = start_estimates.estimate_on(stock[0], eligible)
                    if matched:
                        eligible = [matched]
            if eligible:
                available = next((one for one in eligible if one.need.channel not in claimed), None)
                if available is None:
                    raise InvalidInputError(
                        "Estimate already used. Enter the split or leave grams blank.",
                        code="origin_not_allowed",
                    )
                claimed.add(available.need.channel)
                if line.provenance is not Provenance.SIMULATED or attempt.simulated:
                    continue

        # A confirmed amount keeps its origin, also when the plate got another estimate since.
        if (line.spool_id, line.provenance, line.grams) in kept:
            continue

        if line.provenance is Provenance.MEASURED and _was_measured(session, attempt, line, lines):
            continue

        raise InvalidInputError(
            "Say whether the grams were typed in, weighed or taken from the plate's estimate.",
            code="origin_not_allowed",
        )


def _was_measured(
    session: Session, attempt: Attempt, line: UsageLine, lines: Sequence[UsageLine]
) -> bool:
    """By the first weighing after the print, or by one during it plus what came after that."""
    if line.spool_id is None or line.grams is None:
        return False

    after = spools.measured_by_weighing(session, attempt.id).get(line.spool_id)

    if isinstance(after, Measured):
        # The form filled in what the saved lines left, and the owner can have changed those since.
        saved = as_usage(attempt.usage_lines)
        figures = {after.used_g, *(left_for_line(after.used_g, line, of) for of in (lines, saved))}

        if line.grams in figures:
            return True

    first_part_g = spools.used_before_weighing(session, attempt.id, line.spool_id)

    return first_part_g is not None and line.grams == first_part_g + (
        line.after_weigh_in_g or Decimal(0)
    )
