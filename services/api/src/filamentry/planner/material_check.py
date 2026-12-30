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

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from uuid import UUID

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
from filamentry.planner.on_hand import OnHand, SpoolOnHand
from filamentry.planner.plate_count import most_that_fit
from filamentry.planner.spool_division import Luck, SpoolDivision
from filamentry.planner.spool_explanation import ExplainedDivision

# A model that takes more prints than this isn't worked out: nobody plans that in one go.
_MOST_PRINTS = 200


@dataclass(frozen=True)
class HeldPlate:
    """A print of a plate of this model that the accepted plan holds all filament for."""

    plate_id: UUID
    # By spool, with the spare.
    grams: tuple[tuple[UUID, Decimal], ...]
    # Its new figures ask more than there is room for. It counts like any other plate then, and
    # what it holds is free for this model again. The planned print itself. None: it is enough.
    too_little_for: UUID | None = None


@dataclass(frozen=True)
class _Kept:
    """How often each plate has its own reservation, so that it needs nothing more."""

    times: Counter[UUID]

    def others(self, prints: Sequence[PlateNeed]) -> list[PlateNeed]:
        """These prints without the ones that are held already."""
        left = Counter(self.times)
        found = []

        for one in prints:
            plate_id = None if one.plate is None else one.plate.plate_id

            if plate_id is not None and left[plate_id] > 0:
                left[plate_id] -= 1
            else:
                found.append(one)

        return found


@dataclass(frozen=True)
class _FitWithOmission:
    verdict: MaterialVerdict
    division: ExplainedDivision
    with_optional: list[PlateNeed]


def judge(
    needs: ModelNeeds, on_hand: OnHand, meter: Meter, *, held: Collection[HeldPlate] = ()
) -> MaterialVerdict:
    """The verdict for one model. ``meter`` bounds the work; when it runs out, nobody can tell.

    ``held``: what the accepted plan reserved for this same model counts as free for it (D1). With
    ``loaded_only`` a plate keeps its reservation only on a spool that is in the printer; on another
    one its grams are free for this model again, and it counts like any other plate. So does a
    plate whose new figures ask too much; ``on_hand`` then leaves out what those ask more.
    """
    of_this_kind = {spool.ref.spool_id: spool for spool in on_hand.spools}
    own = [one for one in held if all(spool_id in of_this_kind for spool_id, _ in one.grams)]
    enough = [one for one in own if one.too_little_for is None]
    in_place = [
        one
        for one in enough
        if not on_hand.loaded_only
        or all(of_this_kind[spool_id].is_loaded for spool_id, _ in one.grams)
    ]
    given_back = _given_back(on_hand, [one for one in own if one not in in_place])
    result = _judge_state(needs, given_back, meter, _kept(in_place))
    # Count the plates after deciding the fit, so the verdict has the budget first.
    too_little = [one for one in own if one.too_little_for is not None]
    all_spools = OnHand(_given_back(on_hand, too_little).spools)

    verdict = replace(
        result.verdict if isinstance(result, _FitWithOmission) else result,
        plates_fitting=_plates_fitting(needs, SpoolDivision(all_spools, meter), _kept(enough)),
    )

    # Explaining an omitted plate must not take time away from the fit or its count.
    if isinstance(result, _FitWithOmission):
        return _explain_omission(verdict, result.division, result.with_optional)

    return verdict


def _kept(held: Iterable[HeldPlate]) -> _Kept:
    return _Kept(Counter(one.plate_id for one in held))


def _given_back(on_hand: OnHand, held: Sequence[HeldPlate]) -> OnHand:
    if not held:
        return on_hand

    more = {spool.ref.spool_id: Decimal(0) for spool in on_hand.spools}

    for one in held:
        for spool_id, held_g in one.grams:
            more[spool_id] += held_g

    def with_more(spool: SpoolOnHand) -> SpoolOnHand:
        more_g = more[spool.ref.spool_id]
        free_g, at_most_g = spool.free_g, spool.at_most_g

        # While a print keeps the whole spool nothing of it is certain.
        if free_g is not None and spool.used_by is None:
            free_g += more_g

        if at_most_g is not None:
            at_most_g += more_g

        return replace(spool, free_g=free_g, at_most_g=at_most_g)

    return replace(on_hand, spools=tuple(with_more(spool) for spool in on_hand.spools))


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


def _judge_state(
    needs: ModelNeeds, on_hand: OnHand, meter: Meter, kept: _Kept
) -> MaterialVerdict | _FitWithOmission:
    verdict = _undecided(needs)
    file_reason = reason_in_file(needs)

    if file_reason is not None:
        undecided = replace(verdict, reason=file_reason)

        if file_reason.code is not CannotJudgeCode.TOO_FEW_PIECES:
            return undecided

        check = ExplainedDivision(on_hand, meter)

        return _short_even_once(verdict, needs, check, kept) or undecided

    if _takes_too_many_prints(needs):
        return ran_out(needs)

    check = ExplainedDivision(on_hand, meter)
    needed = kept.others(_every_print(needs.needed_plates))
    answer = check.fit(needed)

    if answer is Fit.FITS:
        return _fits(verdict, needs, check, kept)

    # Proven to be too little only when it is so with everything on its side.
    at_best = check.fit(needed, Luck.ALL) if answer is Fit.IMPOSSIBLE else Fit.UNDECIDED

    if at_best is Fit.UNDECIDED:
        return replace(verdict, reason=CannotJudge(CannotJudgeCode.CHECK_RAN_OUT))

    if at_best is Fit.FITS:
        return replace(verdict, reason=check.reason(needed))

    return _does_not_fit(verdict, needed, check)


def _short_even_once(
    verdict: MaterialVerdict, needs: ModelNeeds, check: ExplainedDivision, kept: _Kept
) -> MaterialVerdict | None:
    """With too few pieces: it doesn't fit when there isn't even filament for every plate once."""
    once = kept.others([replace(plate, times=1) for plate in needs.needed_plates])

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


def _fits(
    verdict: MaterialVerdict, needs: ModelNeeds, check: ExplainedDivision, kept: _Kept
) -> MaterialVerdict | _FitWithOmission:
    """All needed plates fit. An optional one that can't be told counts like one that doesn't."""
    printed = kept.others(_every_print(needs.needed_plates))
    left_out: list[PartRef] = []
    first_omission: tuple[CannotJudge | None, list[PlateNeed]] | None = None

    for plate in needs.plates:
        if plate in needs.needed_plates:
            continue

        reason = reason_on_plates([plate])
        with_plate = [*printed, *kept.others(_every_print([plate]))]

        if reason is None and check.fit(with_plate) is Fit.FITS:
            printed = with_plate
        else:
            if first_omission is None:
                first_omission = (reason, with_plate)
            left_out += [part for part in plate.parts if part not in left_out]

    fits = replace(
        verdict,
        state=MaterialState.FITS,
        left_out_optional=tuple(left_out),
        least_left=check.least_left(printed),
    )

    if first_omission is None:
        return fits

    reason, with_plate = first_omission

    if reason is not None:
        return replace(fits, left_out_reason=reason)

    return _FitWithOmission(fits, check, with_plate)


def _explain_omission(
    verdict: MaterialVerdict, check: ExplainedDivision, with_plate: list[PlateNeed]
) -> MaterialVerdict:
    at_best = check.fit(with_plate, Luck.ALL)

    if at_best is Fit.IMPOSSIBLE:
        shortfall, _ = check.shortfall(with_plate)

        if not check.meter.exhausted:
            return replace(verdict, left_out_shortfall=shortfall)

    reason = (
        check.reason(with_plate)
        if at_best is Fit.FITS
        else CannotJudge(CannotJudgeCode.CHECK_RAN_OUT)
    )
    return replace(verdict, left_out_reason=reason)


def _plates_fitting(needs: ModelNeeds, division: SpoolDivision, kept: _Kept) -> int | None:
    """How many plates fit together. None when that can't be told for one of them."""
    if not needs.has_file or needs.parts_without_plate or reason_on_plates(needs.plates):
        return None

    if _takes_too_many_prints(needs):
        return None

    every_print = _every_print(needs.plates)
    plates = kept.others(every_print)

    if not plates:
        return len(every_print)

    surely = most_that_fit(plates, division, Luck.NONE)

    if surely is None or surely != most_that_fit(plates, division, Luck.ALL):
        return None

    return surely + len(every_print) - len(plates)
