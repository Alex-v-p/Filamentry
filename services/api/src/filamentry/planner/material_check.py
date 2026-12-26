"""Whether one copy of a model can be printed with the spools there are, without a schedule.

``docs/design/D1.md``, "Fits filament on hand". Every spool is judged on its own, never a sum of
grams: each plate needs one spool per colour that holds all of it, spare included, and plates that
share a spool use it up together. The dividing itself is the planner engine's.

Pure: no database and no clock but the one that is passed in.

Three things can be unknown about the spools: how much is on one that was never weighed, what is in
an unknown slot, and what a print outside the plan still takes. The check first counts all of them
as nothing. When the model doesn't fit then, it asks what would happen if they turned out well. Only
when even that isn't enough, the model surely doesn't fit.
"""

from collections.abc import Iterable
from dataclasses import replace

from filamentry.planner.contracts import (
    CannotJudge,
    CannotJudgeCode,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PartRef,
    PlateNeed,
)
from filamentry.planner.engine.material import Fit
from filamentry.planner.engine.meter import Meter
from filamentry.planner.file_reasons import reason_in_file, reason_on_plates
from filamentry.planner.on_hand import OnHand
from filamentry.planner.plate_count import most_that_fit
from filamentry.planner.spool_division import Luck, SpoolDivision
from filamentry.planner.spool_explanation import ExplainedDivision

# A model that takes more prints than this isn't worked out: nobody plans that in one go.
_MOST_PRINTS = 200


def judge(needs: ModelNeeds, on_hand: OnHand, meter: Meter) -> MaterialVerdict:
    """The verdict for one model. ``meter`` bounds the work; when it runs out, nobody can tell."""
    verdict = _judge_state(needs, on_hand, meter)
    # The number of plates comes last, so that the answer itself has the budget first.
    all_spools = OnHand(on_hand.spools)

    return replace(verdict, plates_fitting=_plates_fitting(needs, SpoolDivision(all_spools, meter)))


def ran_out(needs: ModelNeeds) -> MaterialVerdict:
    """For a model that no time was left for. What its files don't say is still known."""
    reason = reason_in_file(needs) or CannotJudge(CannotJudgeCode.CHECK_RAN_OUT)

    return replace(_undecided(needs), reason=reason)


def _undecided(needs: ModelNeeds) -> MaterialVerdict:
    return MaterialVerdict(
        model_id=needs.model_id,
        state=MaterialState.CANNOT_JUDGE,
        plates_total=sum(plate.times for plate in needs.plates),
        distinct_plates=len(needs.plates),
        plates_fitting=None,
        colour_change_waste_missing=any(plate.waste_missing for plate in needs.needed_plates),
    )


def _judge_state(needs: ModelNeeds, on_hand: OnHand, meter: Meter) -> MaterialVerdict:
    verdict = _undecided(needs)
    file_reason = reason_in_file(needs)

    if file_reason is not None:
        undecided = replace(verdict, reason=file_reason)

        if file_reason.code is not CannotJudgeCode.TOO_FEW_PIECES:
            return undecided

        return _short_even_once(verdict, needs, ExplainedDivision(on_hand, meter)) or undecided

    if _takes_too_many_prints(needs):
        return ran_out(needs)

    check = ExplainedDivision(on_hand, meter)
    needed = _every_print(needs.needed_plates)
    answer = check.fit(needed)

    if answer is Fit.FITS:
        return _fits(verdict, needs, check)

    # Proven to be too little only when it is so with everything on its side.
    at_best = check.fit(needed, Luck.ALL) if answer is Fit.IMPOSSIBLE else Fit.UNDECIDED

    if at_best is Fit.UNDECIDED:
        return replace(verdict, reason=CannotJudge(CannotJudgeCode.CHECK_RAN_OUT))

    if at_best is Fit.FITS:
        return replace(verdict, reason=check.reason(needed))

    return _does_not_fit(verdict, needed, check)


def _short_even_once(
    verdict: MaterialVerdict, needs: ModelNeeds, check: ExplainedDivision
) -> MaterialVerdict | None:
    """With too few pieces: it doesn't fit when there isn't even filament for every plate once."""
    once = [replace(plate, times=1) for plate in needs.needed_plates]

    for luck in (Luck.NONE, Luck.ALL):
        if check.fit(once, luck) is not Fit.IMPOSSIBLE:
            return None

    return _does_not_fit(verdict, once, check)


def _does_not_fit(
    verdict: MaterialVerdict, needed: list[PlateNeed], check: ExplainedDivision
) -> MaterialVerdict:
    shortfall, other_spool_has_enough = check.shortfall(needed)

    return replace(
        verdict,
        state=MaterialState.DOES_NOT_FIT,
        shortfall=shortfall,
        other_spool_has_enough=other_spool_has_enough,
    )


def _every_print(plates: Iterable[PlateNeed]) -> list[PlateNeed]:
    """A plate that one model needs three times stands here three times."""
    return [plate for plate in plates for _ in range(plate.times)]


def _takes_too_many_prints(needs: ModelNeeds) -> bool:
    return sum(plate.times for plate in needs.plates) > _MOST_PRINTS


def _fits(verdict: MaterialVerdict, needs: ModelNeeds, check: ExplainedDivision) -> MaterialVerdict:
    """All needed plates fit. An optional one that can't be told counts like one that doesn't."""
    printed = _every_print(needs.needed_plates)
    left_out: list[PartRef] = []

    for plate in needs.plates:
        if plate in printed:
            continue

        is_known = reason_on_plates([plate]) is None
        with_plate = [*printed, *_every_print([plate])]

        if is_known and check.fit(with_plate) is Fit.FITS:
            printed = with_plate
        else:
            left_out += [part for part in plate.parts if part not in left_out]

    return replace(
        verdict,
        state=MaterialState.FITS,
        left_out_optional=tuple(left_out),
        least_left=check.least_left(printed),
    )


def _plates_fitting(needs: ModelNeeds, division: SpoolDivision) -> int | None:
    """How many plates fit together. None when that can't be told for one of them."""
    if not needs.has_file or needs.parts_without_plate or reason_on_plates(needs.plates):
        return None

    if _takes_too_many_prints(needs):
        return None

    plates = _every_print(needs.plates)
    surely = most_that_fit(plates, division, Luck.NONE)

    if surely is None or surely != most_that_fit(plates, division, Luck.ALL):
        return None

    return surely
