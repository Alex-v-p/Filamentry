"""How many plates of a model fit together on the spools: "11 of 12 plates fit your filament"."""

from collections.abc import Sequence
from decimal import Decimal
from itertools import combinations

from filamentry.planner.contracts import PlateNeed
from filamentry.planner.engine.material import Fit
from filamentry.planner.spool_division import Luck, SpoolDivision

# How many sets of plates are tried to find the largest one that fits.
_SETS_TO_TRY = 300


def most_that_fit(plates: Sequence[PlateNeed], division: SpoolDivision, luck: Luck) -> int | None:
    """The size of the largest set of these that fits together. None: it took too long."""
    try:
        return _LargestSet(plates, division, luck).size()
    except _TookTooLongError:
        return None


class _TookTooLongError(Exception):
    """The engine or the number of sets ran out, so nobody can tell."""


class _LargestSet:
    """Only which plates of several colours to print is a real choice.

    Plates of one colour are added lightest first: swapping one for a lighter one of the same
    filament never makes a set fit worse. A plate of several colours can take the place of one
    plate of each, so for those the combinations are looked at, each filled up in that way.
    """

    def __init__(self, plates: Sequence[PlateNeed], division: SpoolDivision, luck: Luck) -> None:
        self._lightest_first = sorted(plates, key=_weight)
        self._division = division
        self._luck = luck
        self._tries_left = _SETS_TO_TRY

    def size(self) -> int:
        one_colour = [plate for plate in self._lightest_first if len(plate.filaments) == 1]
        more_colours = [plate for plate in self._lightest_first if len(plate.filaments) > 1]
        # Beside plates of several colours, never more of one colour fit than these.
        filling = self._as_many_as_fit(one_colour)

        if not more_colours:
            return len(filling)

        # Often the best already, and then few combinations are left to try.
        best = max(len(filling), len(self._as_many_as_fit(self._lightest_first)))
        candidates = [plate for plate in more_colours if self._try([plate])]

        for count in range(1, len(candidates) + 1):
            most_possible = count + len(filling)

            if most_possible <= best:
                continue

            found_any = False

            for chosen in combinations(candidates, count):
                if not self._try(chosen):
                    continue

                found_any = True
                best = max(best, self._filled_up(chosen, filling, best))

                if best == most_possible:
                    break

            # Every part of a set that fits also fits, so no larger one can fit then.
            if not found_any:
                break

        return best

    def _as_many_as_fit(self, plates: Sequence[PlateNeed]) -> list[PlateNeed]:
        kept: list[PlateNeed] = []

        for plate in plates:
            if self._fits([*kept, plate]):
                kept.append(plate)

        return kept

    def _filled_up(
        self, chosen: Sequence[PlateNeed], filling: Sequence[PlateNeed], best: int
    ) -> int:
        """How many fit with these. It stops at 0 when that can't be more than ``best``."""
        if self._try([*chosen, *filling]):
            return len(chosen) + len(filling)

        # At least one is missing. More than this, and it isn't better than the best.
        may_miss = len(chosen) + len(filling) - (best + 1)

        if may_miss < 1:
            return 0

        kept = list(chosen)

        for plate in filling:
            if self._try([*kept, plate]):
                kept.append(plate)
            elif may_miss:
                may_miss -= 1
            else:
                return 0

        return len(kept)

    def _try(self, plates: Sequence[PlateNeed]) -> bool:
        """``_fits``, for the search that could go on for very long."""
        self._tries_left -= 1

        if self._tries_left < 0:
            raise _TookTooLongError

        return self._fits(plates)

    def _fits(self, plates: Sequence[PlateNeed]) -> bool:
        answer = self._division.fit(plates, self._luck)

        if answer is Fit.UNDECIDED:
            raise _TookTooLongError

        return answer is Fit.FITS


def _weight(plate: PlateNeed) -> Decimal:
    if plate.total_g is not None:
        return plate.total_g

    return max((one.grams for one in plate.filaments if one.grams is not None), default=Decimal(0))
