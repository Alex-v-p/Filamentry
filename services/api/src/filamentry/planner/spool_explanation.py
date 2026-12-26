"""What to say about a division: the spool with the least left, the reason or the shortfall."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from filamentry.planner.contracts import (
    CannotJudge,
    CannotJudgeCode,
    FilamentNeed,
    PlateNeed,
    Shortfall,
    SpoolLeft,
    SpoolRef,
)
from filamentry.planner.engine.material import (
    AllocationSearch,
    Fit,
    check_fit,
    components,
    least_on_spool,
    to_grams,
)
from filamentry.planner.on_hand import SpoolOnHand
from filamentry.planner.spool_division import Luck, SpoolDivision, Try, reserve_of

# With less than this left on a spool the web app warns, so then another division is tried first.
LITTLE_LEFT_G = Decimal(5)
_DIVISIONS_TO_TRY = 50

# In the order in which D1 gives the reasons.
_REASONS = {
    Luck.WEIGHED: CannotJudgeCode.NEVER_WEIGHED,
    Luck.SLOTS: CannotJudgeCode.SLOT_UNKNOWN,
    Luck.PRINTS: CannotJudgeCode.SPOOL_IN_USE,
}


class ExplainedDivision(SpoolDivision):
    """A division that can also say why, for the row of the model."""

    def least_left(self, plates: Sequence[PlateNeed]) -> SpoolLeft | None:
        """Of all spools these plates use, the one with the least left.

        Plates can often be divided in more ways than one, so a division that leaves almost nothing
        only counts when there is no better one.
        """
        stock = self._stock(Luck.NONE)
        [world] = self._tries(plates, Luck.NONE)
        tightest: SpoolLeft | None = None

        for group in components(self._needs(plates, world.usable)):
            best: SpoolLeft | None = None

            for allocation in AllocationSearch(group, stock, self.meter).solutions(
                _DIVISIONS_TO_TRY
            ):
                taken: defaultdict[int, int] = defaultdict(int)

                for portions in allocation.values():
                    for spool, amount in portions:
                        taken[spool] += amount

                left = min((self._left(spool, taken[spool]) for spool in taken), key=_grams_left)

                if best is None or left.left_g > best.left_g:
                    best = left

                if best.left_g >= LITTLE_LEFT_G:
                    break

            if best is not None and (tightest is None or best.left_g < tightest.left_g):
                tightest = best

        return tightest

    def _left(self, index: int, taken_mg: int) -> SpoolLeft:
        spool = self.spools[index]
        free_g = spool.free_g or Decimal(0)
        needed_g = to_grams(taken_mg)

        return SpoolLeft(spool.ref, free_g=free_g, needed_g=needed_g, left_g=free_g - needed_g)

    def reason(self, plates: Sequence[PlateNeed]) -> CannotJudge:
        """It could fit: the first unknown thing on which that depends."""

        def helps(luck: Luck) -> bool:
            return self.fit(plates, luck) is Fit.FITS

        possible = [luck for luck in _REASONS if self._has(luck)]
        decisive = [
            # Enough by itself, or nothing helps without it.
            luck
            for luck in possible
            if helps(luck) or not helps(Luck.ALL & ~luck)
        ]

        for luck in decisive:
            found = self._first_open(plates, luck) or self._first_concerned(plates, luck)

            if found is not None:
                return self._because(luck, *found)

        # Several together are enough and none is by itself: then it is about the first plate that
        # fails, and what is unknown for that one.
        for luck in possible:
            found = self._first_open(plates, luck)

            if found is not None:
                return self._because(luck, *found)

        return CannotJudge(CannotJudgeCode.CHECK_RAN_OUT)

    def _because(self, luck: Luck, plate: PlateNeed, filament: FilamentNeed) -> CannotJudge:
        found = CannotJudge(
            _REASONS[luck],
            plate=plate.plate,
            material=filament.material,
            colour_name=filament.colour_name,
            needed_g=reserve_of(filament),
        )

        if luck is Luck.SLOTS:
            return replace(found, slot=self.on_hand.first_unknown_slot)

        # The loaded one, and then the one that could have the most.
        spool = max(
            self._concerned(filament, luck),
            key=lambda one: (one.is_loaded, one.at_most_g or Decimal(0)),
        )

        return replace(
            found,
            spool=spool.ref,
            is_only_spool=len(self._accepts(filament)) == 1,
            print=spool.used_by,
        )

    def _has(self, luck: Luck) -> bool:
        if luck is Luck.SLOTS:
            return self.on_hand.loaded_only and self.on_hand.first_unknown_slot is not None

        if luck is Luck.WEIGHED:
            return any(spool.is_never_weighed for spool in self.spools)

        return any(spool.used_by is not None for spool in self.spools)

    def _first_open(
        self, plates: Sequence[PlateNeed], luck: Luck
    ) -> tuple[PlateNeed, FilamentNeed] | None:
        """The first plate that fails without this luck, and its filament that the luck is about.

        None when that filament fails for another reason: plates can share the unknown slots.
        """
        others = Luck.ALL & ~luck
        without = Luck.NONE if self.fit(plates, others) is Fit.FITS else others
        fitting = self._how_far(plates, without)
        plate = plates[min(fitting, len(plates) - 1)]

        for filament in plate.filaments:
            alone = [*plates[:fitting], replace(plate, filaments=(filament,))]

            if self._concerned(filament, luck) and self.fit(alone, without) is not Fit.FITS:
                return plate, filament

        return None

    def _first_concerned(
        self, plates: Sequence[PlateNeed], luck: Luck
    ) -> tuple[PlateNeed, FilamentNeed] | None:
        for plate in plates:
            for filament in plate.filaments:
                if self._concerned(filament, luck):
                    return plate, filament

        return None

    def _concerned(self, filament: FilamentNeed, luck: Luck) -> list[SpoolOnHand]:
        """The spools of this filament that this luck would change something about."""
        spools = [self.spools[index] for index in self._accepts(filament)]

        if luck is Luck.SLOTS:
            return [spool for spool in spools if not spool.is_loaded]

        # One that isn't in the printer, and can't be in an unknown slot either, gives no reason.
        if self.on_hand.loaded_only and self.on_hand.first_unknown_slot is None:
            spools = [spool for spool in spools if spool.is_loaded]

        if luck is Luck.WEIGHED:
            return [spool for spool in spools if spool.is_never_weighed]

        return [spool for spool in spools if spool.used_by is not None]

    def _how_far(self, plates: Sequence[PlateNeed], luck: Luck) -> int:
        """How many of the first plates fit together."""
        for count in range(1, len(plates) + 1):
            if self.fit(plates[:count], luck) is not Fit.FITS:
                return count - 1

        return len(plates)

    def shortfall(self, plates: Sequence[PlateNeed]) -> tuple[Shortfall, bool]:
        """The first plate that fails, and whether a spool that isn't loaded has enough for it.

        The plate that fails is the one that fails with everything on its side. What it is short
        is counted on the best spool that can be used now.
        """
        # Only the spools that are in the printer, not what could be in an unknown slot: none of
        # those is enough either.
        luck = Luck.WEIGHED | Luck.PRINTS
        tried = plates[: self._how_far(plates, luck) + 1]
        [world] = self._tries(tried, luck)
        plate = tried[-1]
        failing = self._failing_filament(tried, world)
        shortfall = Shortfall(
            plate=plate.plate,
            material=failing.material,
            colour_name=failing.colour_name,
            needed_g=reserve_of(failing),
            # The prints of one plate follow each other, so the last one tried says which it is.
            copy=tried.count(plate) if plate.times > 1 else None,
        )
        on_spool = self._shortest(tried, world, failing)

        if on_spool is not None:
            shortfall = replace(
                shortfall,
                spool=on_spool.spool,
                short_g=on_spool.short_g,
                at_least=on_spool.at_least,
            )

        return shortfall, self._another_spool_has_enough(failing)

    def _failing_filament(self, tried: Sequence[PlateNeed], world: Try) -> FilamentNeed:
        *before, plate = tried

        for filament in plate.filaments:
            alone = [*before, replace(plate, filaments=(filament,))]
            needs = self._needs(alone, world.usable)

            if check_fit(needs, world.stock, self.meter) is not Fit.FITS:
                return filament

        # Each colour fits by itself: then two colours of the plate want the same spool.
        return plate.filaments[0]

    def _shortest(
        self, tried: Sequence[PlateNeed], world: Try, failing: FilamentNeed
    ) -> _OnSpool | None:
        """The smallest shortage on one spool of this filament. None without such a spool."""
        *before, plate = tried
        needs = self._needs([*before, replace(plate, filaments=(failing,))], world.usable)
        group = next(
            group for group in components(needs) if any(int(n.run_id) == len(before) for n in group)
        )
        found: list[_OnSpool] = []

        for index in self._accepts(failing):
            spool = self.spools[index]

            if index not in world.usable or spool.is_never_weighed:
                continue

            least = least_on_spool(group, world.stock, index, self.meter)
            has_g = spool.free_g if spool.can_be_used_now else spool.at_most_g
            short_g = None if least is None else to_grams(least) - (has_g or Decimal(0))
            found.append(_OnSpool(spool.ref, short_g, at_least=not spool.can_be_used_now))

        # One that can be used now goes first; its figure is exact.
        return min(
            found,
            key=lambda one: (
                one.at_least,
                one.short_g is None,
                one.short_g or Decimal(0),
                one.spool.label,
            ),
            default=None,
        )

    def _another_spool_has_enough(self, failing: FilamentNeed) -> bool:
        if not self.on_hand.loaded_only:
            return False

        return any(
            not self.spools[index].is_loaded
            and (self.spools[index].free_g or Decimal(0)) >= reserve_of(failing)
            for index in self._accepts(failing)
        )


@dataclass(frozen=True)
class _OnSpool:
    spool: SpoolRef
    short_g: Decimal | None  # None: working it out took too long
    at_least: bool


def _grams_left(one: SpoolLeft) -> Decimal:
    return one.left_g
