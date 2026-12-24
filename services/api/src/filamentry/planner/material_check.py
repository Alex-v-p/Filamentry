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

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import Flag, auto
from functools import cached_property
from itertools import combinations

from filamentry.imports.contracts import EstimateState
from filamentry.planner.contracts import (
    CannotJudge,
    CannotJudgeCode,
    FilamentNeed,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PartRef,
    PlateNeed,
    PrintRef,
    Shortfall,
    SlotRef,
    SpoolLeft,
    SpoolRef,
)
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import (
    AllocationSearch,
    Fit,
    Need,
    Stock,
    check_fit,
    components,
    least_on_spool,
    to_grams,
    to_mg_down,
    to_mg_up,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.reserve import channel_need, reserve_grams
from filamentry.planner.engine.types import Spool
from filamentry.spools.contracts import SlotKind

# With less than this left on a spool the web app warns, so then another division is tried first.
LITTLE_LEFT_G = Decimal(5)
_DIVISIONS_TO_TRY = 50

# How many sets of plates are tried to find the largest one that fits.
_SETS_TO_TRY = 300

# A model that takes more prints than this isn't worked out: nobody plans that in one go.
_MOST_PRINTS = 200

# A spool that was never weighed may hold enough for anything.
_ENOUGH_FOR_ANYTHING = 10**12


@dataclass(frozen=True)
class SpoolOnHand:
    """One spool that a new print of the model may use. Grams are what new plates can get."""

    ref: SpoolRef
    material: str
    colour_name: str | None
    # What is certainly free for a new plate. None: it was never weighed.
    free_g: Decimal | None
    # The most that can be free once the print that holds it is settled. The same as ``free_g``
    # without such a print; None: unknown.
    at_most_g: Decimal | None
    is_loaded: bool = False
    used_by: PrintRef | None = None

    @property
    def is_never_weighed(self) -> bool:
        return self.at_most_g is None

    @property
    def can_be_used_now(self) -> bool:
        return self.used_by is None and self.free_g is not None


@dataclass(frozen=True)
class OnHand:
    spools: tuple[SpoolOnHand, ...]
    # In slot order, the spool holder last.
    unknown_slots: tuple[SlotRef, ...] = ()
    loaded_only: bool = False
    # The printer never said which slots it has, so any number of spools can be in one.
    has_unreported_slots: bool = False

    @property
    def first_unknown_slot(self) -> SlotRef | None:
        if self.has_unreported_slots:
            return SlotRef(SlotKind.UNKNOWN, None)

        return self.unknown_slots[0] if self.unknown_slots else None


class _Luck(Flag):
    """What is taken to turn out well."""

    NONE = 0
    WEIGHED = auto()  # a spool that was never weighed turns out full
    SLOTS = auto()  # every unknown slot holds the spool that helps most
    PRINTS = auto()  # the prints in the way took nothing
    ALL = WEIGHED | SLOTS | PRINTS


# In the order in which D1 gives the reasons.
_REASONS = {
    _Luck.WEIGHED: CannotJudgeCode.NEVER_WEIGHED,
    _Luck.SLOTS: CannotJudgeCode.SLOT_UNKNOWN,
    _Luck.PRINTS: CannotJudgeCode.SPOOL_IN_USE,
}


def judge(needs: ModelNeeds, on_hand: OnHand, meter: Meter) -> MaterialVerdict:
    """The verdict for one model. ``meter`` bounds the work; when it runs out, nobody can tell."""
    verdict = _judge_state(needs, on_hand, meter)
    # The number of plates comes last, so that the answer itself has the budget first.
    all_spools = OnHand(on_hand.spools)

    return replace(verdict, plates_fitting=_plates_fitting(needs, _Check(all_spools, meter)))


def ran_out(needs: ModelNeeds) -> MaterialVerdict:
    """For a model that no time was left for. What its files don't say is still known."""
    reason = _reason_in_file(needs) or CannotJudge(CannotJudgeCode.CHECK_RAN_OUT)

    return replace(_undecided(needs), reason=reason)


def _undecided(needs: ModelNeeds) -> MaterialVerdict:
    return MaterialVerdict(
        model_id=needs.model_id,
        state=MaterialState.CANNOT_JUDGE,
        plates_total=sum(plate.times for plate in needs.plates),
        plates_fitting=None,
        colour_change_waste_missing=any(plate.waste_missing for plate in needs.needed_plates),
    )


def _judge_state(needs: ModelNeeds, on_hand: OnHand, meter: Meter) -> MaterialVerdict:
    verdict = _undecided(needs)
    file_reason = _reason_in_file(needs)

    if file_reason is not None:
        return replace(verdict, reason=file_reason)

    if _takes_too_many_prints(needs):
        return ran_out(needs)

    check = _Check(on_hand, meter)
    needed = _every_print(needs.needed_plates)
    answer = check.fit(needed)

    if answer is Fit.FITS:
        return _fits(verdict, needs, check)

    # Proven to be too little only when it is so with everything on its side.
    at_best = check.fit(needed, _Luck.ALL) if answer is Fit.IMPOSSIBLE else Fit.UNDECIDED

    if at_best is Fit.UNDECIDED:
        return replace(verdict, reason=CannotJudge(CannotJudgeCode.CHECK_RAN_OUT))

    if at_best is Fit.FITS:
        return replace(verdict, reason=check.reason(needed))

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


def _fits(verdict: MaterialVerdict, needs: ModelNeeds, check: _Check) -> MaterialVerdict:
    """All needed plates fit. An optional one that can't be told counts like one that doesn't."""
    printed = _every_print(needs.needed_plates)
    left_out: list[PartRef] = []

    for plate in needs.plates:
        if plate in printed:
            continue

        is_known = _reason_on_plates([plate]) is None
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


def _plates_fitting(needs: ModelNeeds, check: _Check) -> int | None:
    """How many plates fit together. None when that can't be told for one of them."""
    if not needs.has_file or needs.parts_without_plate or _reason_on_plates(needs.plates):
        return None

    if _takes_too_many_prints(needs):
        return None

    plates = sorted(_every_print(needs.plates), key=lambda plate: plate.total_g or _heaviest(plate))
    surely = check.how_many(plates, _Luck.NONE)

    if surely is None or surely != check.how_many(plates, _Luck.ALL):
        return None

    return surely


def _heaviest(plate: PlateNeed) -> Decimal:
    return max((one.grams for one in plate.filaments if one.grams is not None), default=Decimal(0))


# --- What the files don't say ---------------------------------------------------------------------


def _reason_in_file(needs: ModelNeeds) -> CannotJudge | None:
    if not needs.has_file:
        return CannotJudge(CannotJudgeCode.NO_FILE)

    return _reason_on_plates(needs.needed_plates, needs.parts_without_plate)


def _reason_on_plates(
    plates: Sequence[PlateNeed], parts_without_plate: int = 0
) -> CannotJudge | None:
    """The first reason that applies, in the order of D1."""

    def lacks_grams(plate: PlateNeed) -> bool:
        return not plate.has_any_grams

    rules: tuple[tuple[CannotJudgeCode, Callable[[PlateNeed], bool]], ...] = (
        (CannotJudgeCode.NO_MATERIAL, lambda plate: _lacks(plate, "material")),
        (CannotJudgeCode.NO_COLOUR, lambda plate: _lacks(plate, "colour_name")),
        (
            CannotJudgeCode.OLD_ESTIMATE,
            lambda plate: plate.estimate_state is EstimateState.OLD,
        ),
        (
            CannotJudgeCode.NOT_CONFIRMED,
            lambda plate: plate.estimate_state is EstimateState.NOT_CONFIRMED,
        ),
        (CannotJudgeCode.NO_ESTIMATE, lacks_grams),
        (
            CannotJudgeCode.INCOMPLETE_ESTIMATE,
            lambda plate: any(filament.grams is None for filament in plate.filaments),
        ),
    )

    for code, applies in rules:
        found = [plate for plate in plates if applies(plate)]
        # A part that is on no plate has no figures either.
        without_plate = parts_without_plate if code is CannotJudgeCode.NO_ESTIMATE else 0

        if code is CannotJudgeCode.NO_ESTIMATE and not plates:
            without_plate = max(without_plate, 1)

        if found or without_plate:
            return CannotJudge(
                code,
                plate=found[0].plate if found else None,
                plates=len(found) + without_plate,
            )

    return None


def _lacks(plate: PlateNeed, name: str) -> bool:
    """A plate without any figures says that it has no estimate, and not what else is missing."""
    return plate.has_any_grams and any(getattr(one, name) is None for one in plate.filaments)


# --- Dividing the plates over the spools ----------------------------------------------------------


@dataclass(frozen=True)
class _Try:
    """The spools that may be used under some luck, and what each holds then."""

    usable: frozenset[int]
    stock: Stock


@dataclass
class _Check:
    """Asks the engine about plates and the spools on hand."""

    on_hand: OnHand
    meter: Meter
    _accepted: dict[tuple[str | None, str | None], tuple[int, ...]] = field(default_factory=dict)

    @cached_property
    def spools(self) -> tuple[SpoolOnHand, ...]:
        return self.on_hand.spools

    def fit(self, plates: Sequence[PlateNeed], luck: _Luck = _Luck.NONE) -> Fit:
        """FITS when one way of filling the unknown slots does."""
        answers = [
            check_fit(self._needs(plates, world.usable), world.stock, self.meter)
            for world in self._tries(plates, luck)
        ]

        for answer in (Fit.FITS, Fit.UNDECIDED):
            if answer in answers:
                return answer

        return Fit.IMPOSSIBLE

    def how_many(self, plates: Sequence[PlateNeed], luck: _Luck) -> int | None:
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

    def _largest_set(self, plates: Sequence[PlateNeed], luck: _Luck, at_least: int) -> int | None:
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

    def _tries(self, plates: Sequence[PlateNeed], luck: _Luck) -> Iterator[_Try]:
        stock = self._stock(luck)
        everything = frozenset(range(len(self.spools)))

        if not self.on_hand.loaded_only:
            yield _Try(everything, stock)
            return

        loaded = frozenset(index for index in everything if self.spools[index].is_loaded)

        if _Luck.SLOTS not in luck or self.on_hand.first_unknown_slot is None:
            yield _Try(loaded, stock)
            return

        for added in self._ways_to_fill(plates, stock, everything - loaded):
            yield _Try(loaded | added, stock)

    def _stock(self, luck: _Luck) -> Stock:
        amounts = tuple(self._amount(spool, luck) for spool in self.spools)

        return Stock(left=amounts, for_new=amounts)

    def _amount(self, spool: SpoolOnHand, luck: _Luck) -> int:
        """Milligrams for new plates."""
        # The amount and the print can both be unknown of one spool: then it takes both.
        if spool.is_never_weighed:
            is_free = spool.used_by is None or _Luck.PRINTS in luck
            return _ENOUGH_FOR_ANYTHING if is_free and _Luck.WEIGHED in luck else 0

        grams = spool.at_most_g if _Luck.PRINTS in luck else spool.free_g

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
                reserve_mg=to_mg_up(_reserve(filament)),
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

    # --- What to say about it ---

    def least_left(self, plates: Sequence[PlateNeed]) -> SpoolLeft | None:
        """Of all spools these plates use, the one with the least left.

        Plates can often be divided in more ways than one, so a division that leaves almost nothing
        only counts when there is no better one.
        """
        stock = self._stock(_Luck.NONE)
        [world] = self._tries(plates, _Luck.NONE)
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

        def helps(luck: _Luck) -> bool:
            return self.fit(plates, luck) is Fit.FITS

        possible = [luck for luck in _REASONS if self._has(luck)]
        decisive = [
            # Enough by itself, or nothing helps without it.
            luck
            for luck in possible
            if helps(luck) or not helps(_Luck.ALL & ~luck)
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

    def _because(self, luck: _Luck, plate: PlateNeed, filament: FilamentNeed) -> CannotJudge:
        found = CannotJudge(
            _REASONS[luck],
            plate=plate.plate,
            material=filament.material,
            colour_name=filament.colour_name,
            needed_g=_reserve(filament),
        )

        if luck is _Luck.SLOTS:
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

    def _has(self, luck: _Luck) -> bool:
        if luck is _Luck.SLOTS:
            return self.on_hand.loaded_only and self.on_hand.first_unknown_slot is not None

        if luck is _Luck.WEIGHED:
            return any(spool.is_never_weighed for spool in self.spools)

        return any(spool.used_by is not None for spool in self.spools)

    def _first_open(
        self, plates: Sequence[PlateNeed], luck: _Luck
    ) -> tuple[PlateNeed, FilamentNeed] | None:
        """The first plate that fails without this luck, and its filament that the luck is about.

        None when that filament fails for another reason: plates can share the unknown slots.
        """
        others = _Luck.ALL & ~luck
        without = _Luck.NONE if self.fit(plates, others) is Fit.FITS else others
        fitting = self._how_far(plates, without)
        plate = plates[min(fitting, len(plates) - 1)]

        for filament in plate.filaments:
            alone = [*plates[:fitting], replace(plate, filaments=(filament,))]

            if self._concerned(filament, luck) and self.fit(alone, without) is not Fit.FITS:
                return plate, filament

        return None

    def _first_concerned(
        self, plates: Sequence[PlateNeed], luck: _Luck
    ) -> tuple[PlateNeed, FilamentNeed] | None:
        for plate in plates:
            for filament in plate.filaments:
                if self._concerned(filament, luck):
                    return plate, filament

        return None

    def _concerned(self, filament: FilamentNeed, luck: _Luck) -> list[SpoolOnHand]:
        """The spools of this filament that this luck would change something about."""
        spools = [self.spools[index] for index in self._accepts(filament)]

        if luck is _Luck.SLOTS:
            return [spool for spool in spools if not spool.is_loaded]

        # One that isn't in the printer, and can't be in an unknown slot either, gives no reason.
        if self.on_hand.loaded_only and self.on_hand.first_unknown_slot is None:
            spools = [spool for spool in spools if spool.is_loaded]

        if luck is _Luck.WEIGHED:
            return [spool for spool in spools if spool.is_never_weighed]

        return [spool for spool in spools if spool.used_by is not None]

    def _how_far(self, plates: Sequence[PlateNeed], luck: _Luck) -> int:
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
        luck = _Luck.WEIGHED | _Luck.PRINTS
        tried = plates[: self._how_far(plates, luck) + 1]
        [world] = self._tries(tried, luck)
        plate = tried[-1]
        failing = self._failing_filament(tried, world)
        shortfall = Shortfall(
            plate=plate.plate,
            material=failing.material,
            colour_name=failing.colour_name,
            needed_g=_reserve(failing),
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

    def _failing_filament(self, tried: Sequence[PlateNeed], world: _Try) -> FilamentNeed:
        *before, plate = tried

        for filament in plate.filaments:
            alone = [*before, replace(plate, filaments=(filament,))]
            needs = self._needs(alone, world.usable)

            if check_fit(needs, world.stock, self.meter) is not Fit.FITS:
                return filament

        # Each colour fits by itself: then two colours of the plate want the same spool.
        return plate.filaments[0]

    def _shortest(
        self, tried: Sequence[PlateNeed], world: _Try, failing: FilamentNeed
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
            and (self.spools[index].free_g or Decimal(0)) >= _reserve(failing)
            for index in self._accepts(failing)
        )


@dataclass(frozen=True)
class _OnSpool:
    spool: SpoolRef
    short_g: Decimal | None  # None: working it out took too long
    at_least: bool


def _grams_left(one: SpoolLeft) -> Decimal:
    return one.left_g


def _reserve(filament: FilamentNeed) -> Decimal:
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
