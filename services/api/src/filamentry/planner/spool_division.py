"""Dividing the plates of a model over the spools on hand.

Three things can be unknown about the spools, so each question is asked under some ``Luck``: what is
taken to turn out well. The dividing itself is the planner engine's.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Flag, auto
from functools import cached_property
from itertools import combinations

from filamentry.planner.contracts import FilamentNeed, PlateNeed
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import Fit, Need, Stock, check_fit, to_mg_down, to_mg_up
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.reserve import channel_need, reserve_grams
from filamentry.planner.engine.types import Spool
from filamentry.planner.on_hand import OnHand, SpoolOnHand

# How many sets of plates are tried to find the largest one that fits.
_SETS_TO_TRY = 300

# A spool that was never weighed may hold enough for anything.
_ENOUGH_FOR_ANYTHING = 10**12


class Luck(Flag):
    """What is taken to turn out well."""

    NONE = 0
    WEIGHED = auto()  # a spool that was never weighed turns out full
    SLOTS = auto()  # every unknown slot holds the spool that helps most
    PRINTS = auto()  # the prints in the way took nothing
    ALL = WEIGHED | SLOTS | PRINTS


@dataclass(frozen=True)
class Try:
    """The spools that may be used under some luck, and what each holds then."""

    usable: frozenset[int]
    stock: Stock


@dataclass
class SpoolDivision:
    """Asks the engine about plates and the spools on hand."""

    on_hand: OnHand
    meter: Meter
    _accepted: dict[tuple[str | None, str | None], tuple[int, ...]] = field(default_factory=dict)

    @cached_property
    def spools(self) -> tuple[SpoolOnHand, ...]:
        return self.on_hand.spools

    def fit(self, plates: Sequence[PlateNeed], luck: Luck = Luck.NONE) -> Fit:
        """FITS when one way of filling the unknown slots does."""
        answers = [
            check_fit(self._needs(plates, world.usable), world.stock, self.meter)
            for world in self._tries(plates, luck)
        ]

        for answer in (Fit.FITS, Fit.UNDECIDED):
            if answer in answers:
                return answer

        return Fit.IMPOSSIBLE

    def how_many(self, plates: Sequence[PlateNeed], luck: Luck) -> int | None:
        """The most of these that fit together, the lightest one first. None: it took too long.

        With one filament per plate, taking the lightest ones finds the most: swapping a plate for
        a lighter one of the same filament never makes it fit worse. A plate of several colours can
        take the place of one plate of each, so then larger sets are tried too.
        """
        kept: list[PlateNeed] = []

        for plate in plates:
            answer = self.fit([*kept, plate], luck)

            if answer is Fit.UNDECIDED:
                return None

            if answer is Fit.FITS:
                kept.append(plate)

        if len(kept) == len(plates) or all(len(plate.filaments) == 1 for plate in plates):
            return len(kept)

        return self._largest_set(plates, luck, at_least=len(kept))

    def _largest_set(self, plates: Sequence[PlateNeed], luck: Luck, at_least: int) -> int | None:
        """Every subset of a set that fits also fits, so it stops at the first size that doesn't."""
        by_itself = [plate for plate in plates if self.fit([plate], luck) is not Fit.IMPOSSIBLE]
        tries_left = _SETS_TO_TRY

        for size in range(at_least + 1, len(by_itself) + 1):
            found = False

            for chosen in combinations(by_itself, size):
                tries_left -= 1
                answer = self.fit(chosen, luck)

                if answer is Fit.UNDECIDED or tries_left < 0:
                    return None

                if answer is Fit.FITS:
                    found = True
                    break

            if not found:
                return size - 1

        return len(by_itself)

    # --- The spools under some luck ---

    def _tries(self, plates: Sequence[PlateNeed], luck: Luck) -> Iterator[Try]:
        stock = self._stock(luck)
        everything = frozenset(range(len(self.spools)))

        if not self.on_hand.loaded_only:
            yield Try(everything, stock)
            return

        loaded = frozenset(index for index in everything if self.spools[index].is_loaded)

        if Luck.SLOTS not in luck or self.on_hand.first_unknown_slot is None:
            yield Try(loaded, stock)
            return

        for added in self._ways_to_fill(plates, stock, everything - loaded):
            yield Try(loaded | added, stock)

    def _stock(self, luck: Luck) -> Stock:
        amounts = tuple(self._amount(spool, luck) for spool in self.spools)

        return Stock(left=amounts, for_new=amounts)

    def _amount(self, spool: SpoolOnHand, luck: Luck) -> int:
        """Milligrams for new plates."""
        # The amount and the print can both be unknown of one spool: then it takes both.
        if spool.is_never_weighed:
            is_free = spool.used_by is None or Luck.PRINTS in luck
            return _ENOUGH_FOR_ANYTHING if is_free and Luck.WEIGHED in luck else 0

        grams = spool.at_most_g if Luck.PRINTS in luck else spool.free_g

        return to_mg_down(grams or Decimal(0))

    def _ways_to_fill(
        self, plates: Sequence[PlateNeed], stock: Stock, not_loaded: frozenset[int]
    ) -> Iterator[frozenset[int]]:
        """Which spools can be in the unknown slots, one per slot.

        Spools of the same filament only differ in how much they hold, so of each filament the
        fullest ones are enough to look at.
        """
        by_filament: list[list[int]] = []

        for filament in {self._key(one) for plate in plates for one in plate.filaments}:
            matching = [index for index in self._accepted.get(filament, ()) if index in not_loaded]

            if matching:
                by_filament.append(sorted(matching, key=lambda index: -stock.left[index]))

        def choose(filaments: list[list[int]], slots: int) -> Iterator[frozenset[int]]:
            if not filaments:
                yield frozenset()
                return

            for count in range(min(slots, len(filaments[0])) + 1):
                for others in choose(filaments[1:], slots - count):
                    yield others | frozenset(filaments[0][:count])

        # More spools never make it fit worse.
        if self.on_hand.has_unreported_slots:
            yield frozenset(index for matching in by_filament for index in matching)
            return

        yield from choose(by_filament, len(self.on_hand.unknown_slots))

    # --- The plates as needs of the engine ---

    def _needs(self, plates: Sequence[PlateNeed], usable: frozenset[int]) -> list[Need]:
        return [
            Need(
                run_id=str(number),
                channel=filament.channel,
                reserve_mg=to_mg_up(reserve_of(filament)),
                estimate_mg=to_mg_up(filament.grams or Decimal(0)),
                spools=tuple(index for index in self._accepts(filament) if index in usable),
                # One spool per colour: a plate never goes on with a second one.
                may_switch=False,
                most_spools=len(plate.filaments),
            )
            for number, plate in enumerate(plates)
            for filament in plate.filaments
        ]

    def _key(self, filament: FilamentNeed) -> tuple[str | None, str | None]:
        self._accepts(filament)

        return filament.material, filament.colour_name

    def _accepts(self, filament: FilamentNeed) -> tuple[int, ...]:
        key = (filament.material, filament.colour_name)

        if key not in self._accepted:
            need = channel_need(filament.channel, *key, filament.grams)
            self._accepted[key] = tuple(
                index
                for index, spool in enumerate(self.spools)
                if is_accepted(_engine_spool(spool), need)
            )

        return self._accepted[key]


def reserve_of(filament: FilamentNeed) -> Decimal:
    """With the spare: ``ceil(g x 1.08 + 3)``."""
    return reserve_grams(filament.grams) or Decimal(0)


def _engine_spool(spool: SpoolOnHand) -> Spool:
    return Spool(
        id=str(spool.ref.spool_id),
        label=spool.ref.label,
        material=spool.material,
        colour=spool.colour_name,
        available_g=spool.free_g,
    )
