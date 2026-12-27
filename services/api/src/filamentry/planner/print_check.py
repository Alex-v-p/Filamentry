"""Whether the filament is enough for one print from the page of a model, without a plan (D2,
"Print again").

Every copy of every plate needs one spool per colour that holds all of it, spare included. The
dividing is the planner engine's and what is free is the rule of ``spools``: here is only which
spool stands on the line, and why it can't be used. Nothing is reserved or stored.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.quantities import Grams
from filamentry.imports.contracts import FilamentChoice
from filamentry.planner.contracts import PrintRef, SpoolRef
from filamentry.planner.engine.material import (
    Allocation,
    AllocationSearch,
    Need,
    Stock,
    overcommitted,
    to_mg_down,
    to_mg_up,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.types import ReservePolicy
from filamentry.planner.items import _other_filament
from filamentry.planner.on_hand import SpoolOnHand
from filamentry.planner.preferences import get_preferences
from filamentry.planner.shelf import Shelf
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock
from filamentry.spools.free_filament_types import AmountCertainty, FreeFilament

# "Tight": less than this stays free.
_TIGHT_BELOW_G = Decimal(5)
# A spool that is this little short is worth weighing.
_WORTH_WEIGHING_G = Decimal(10)
_MOST_CHANGES = 3
_STEPS = 200_000

# What is still free on a spool beside the copies that fit.
type _LeftOn = Callable[[SpoolOnHand], Decimal]


# --- The question ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class LineToCheck:
    """One colour of one plate. ``grams`` are those of one copy, without the spare."""

    plate_id: UUID | None  # None: the model has no plate yet
    channel: int
    filament: FilamentChoice
    grams: Decimal | None
    waste_missing: bool = False
    # What the owner chose. None: the app chooses, when it may.
    spool_id: UUID | None = None

    @property
    def key(self) -> tuple[UUID | None, int]:
        return self.plate_id, self.channel


@dataclass(frozen=True)
class PrintToCheck:
    lines: tuple[LineToCheck, ...]
    copies: int = 1
    for_sample: bool = False  # of a sample model
    # The spools of the last good print, which go first when they have enough.
    last_spool_ids: tuple[UUID, ...] = ()
    # False: nothing was sliced or printed yet, so the owner chooses every spool.
    chooses_spools: bool = True


# --- The answer -----------------------------------------------------------------------------------


class LineVerdict(StrEnum):
    ENOUGH = "enough"
    TIGHT = "tight"  # less than 5 g stays free
    PROBABLY_ENOUGH = "probably_enough"  # with the reasons in ``doubts``
    TOO_LITTLE = "too_little"
    NEVER_WEIGHED = "never_weighed"
    IN_USE = "in_use"
    NO_SPOOL_CHOSEN = "no_spool_chosen"
    # There is no spool of this filament at all.
    NO_SUCH_SPOOL = "no_such_spool"
    SPOOL_GONE = "spool_gone"
    GRAMS_UNKNOWN = "grams_unknown"
    CHECK_RAN_OUT = "check_ran_out"


FITTING = (LineVerdict.ENOUGH, LineVerdict.TIGHT, LineVerdict.PROBABLY_ENOUGH)


class Doubt(StrEnum):
    """Why enough is only probably enough, in the order in which the page says it."""

    PRINT_LEAVES_OUT_WASTE = "print_leaves_out_waste"  # and it still runs, or isn't confirmed
    LAST_PRINT_LEFT_OUT_WASTE = "last_print_left_out_waste"
    ROUGH_WEIGHT = "rough_weight"


@dataclass(frozen=True)
class CheckedSpool:
    """A spool on a line. ``free_g`` None: never weighed, or a print holds the whole spool."""

    spool: SpoolRef
    material: str
    colour_name: str | None
    colour_hex: str | None
    free_g: Grams | None
    copies: int  # how many of the copies of this line come from it
    # What the whole print takes from it, and what then stays free.
    needed_g: Grams | None = None
    left_g: Grams | None = None
    is_old_reading: bool = False
    used_by: PrintRef | None = None


@dataclass(frozen=True)
class CheckedLine:
    plate_id: UUID | None
    channel: int
    need_g: Grams | None  # per copy, with the spare
    verdict: LineVerdict
    spools: tuple[CheckedSpool, ...] = ()
    short_g: Grams | None = None  # what one copy is short on the spool of the line
    doubts: tuple[Doubt, ...] = ()
    waste_missing: bool = False
    # "Still needed" names it: another spool of this filament that has enough.
    better_spool: SpoolRef | None = None

    @property
    def fits(self) -> bool:
        return self.verdict in FITTING


class ChoiceGroup(StrEnum):
    ENOUGH = "enough"
    # The grams or the filament of the line aren't known yet.
    CAN_BE_CHOSEN = "can_be_chosen"
    IN_USE = "in_use"
    ANOTHER_COLOUR = "another_colour"
    ANOTHER_MATERIAL = "another_material"
    TOO_LITTLE = "too_little"
    NEVER_WEIGHED = "never_weighed"


@dataclass(frozen=True)
class SpoolOption:
    spool: SpoolRef
    material: str
    colour_name: str | None
    colour_hex: str | None
    group: ChoiceGroup
    free_g: Grams | None
    short_g: Grams | None = None
    used_by: PrintRef | None = None


@dataclass(frozen=True)
class LineOptions:
    plate_id: UUID | None
    channel: int
    options: tuple[SpoolOption, ...]


class ChangeKind(StrEnum):
    FEWER_COPIES = "fewer_copies"
    FEWER_PLATES = "fewer_plates"
    WEIGH_SPOOL = "weigh_spool"
    ANOTHER_SPOOL = "another_spool"


@dataclass(frozen=True)
class SmallestChange:
    kind: ChangeKind
    copies: int | None = None
    plate_ids: tuple[UUID, ...] = ()  # the plates that do fit
    spool: SpoolRef | None = None
    short_g: Grams | None = None
    # Only once the print on a spool is over: nobody can tell yet.
    may_fit: bool = False


@dataclass(frozen=True)
class PrintVerdict:
    lines: tuple[CheckedLine, ...]
    options: tuple[LineOptions, ...]
    changes: tuple[SmallestChange, ...]
    # How many of the copies surely fit. None: the grams of a line aren't known.
    copies_fitting: int | None
    plates_fitting: tuple[UUID, ...]  # that fit all copies together
    # Per line and copy, for the planning list.
    spool_of: Mapping[tuple[UUID | None, int, int], UUID] = field(default_factory=dict)
    # "Add a spool with at least 20 g free".
    add_spool_g: Grams | None = None
    # Only sample spools would do, and they aren't offered for a print of your own.
    has_only_sample_spools: bool = False

    @property
    def fits(self) -> bool:
        return bool(self.lines) and all(line.fits for line in self.lines)


def other_filament(own: FilamentChoice, spool: SpoolStock) -> FilamentChoice | None:
    """The filament of the spool when the line has another one. The same rule as for adding to
    the planning list."""
    return _other_filament(own, spool)


# --- The check ------------------------------------------------------------------------------------


def check_print(session: Session, asked: PrintToCheck) -> PrintVerdict:
    return _Check(session, asked).verdict()


class _RanOutError(Exception):
    """The budget of the engine ran out, so nobody can tell."""


class _Check:
    def __init__(self, session: Session, asked: PrintToCheck) -> None:
        on_hand = Shelf(session).on_hand(for_sample=asked.for_sample, loaded_only=False)
        ids = [one.ref.spool_id for one in on_hand.spools]
        all_stock = spools.list_stock(session)
        settings = get_preferences(session)

        self._asked = asked
        # A tie between spools goes to the first name.
        self._spools = sorted(on_hand.spools, key=lambda one: one.ref.label.casefold())
        self._position = {one.ref.spool_id: at for at, one in enumerate(self._spools)}
        self._stock = {one.spool_id: one for one in all_stock if one.spool_id in self._position}
        self._free: Mapping[UUID, FreeFilament] = spools.free_filament(session, ids)
        self._policy = ReservePolicy(
            factor=1 + settings.extra_percent / 100, fixed_g=settings.extra_g
        )
        self._has_others = len(all_stock) > len(self._stock)
        self._needs = {line.key: reserve_grams(line.grams, self._policy) for line in asked.lines}
        self._usable = {line.key: self._usable_for(line) for line in asked.lines}

    def verdict(self) -> PrintVerdict:
        known = [line for line in self._asked.lines if self._needs[line.key] is not None]
        is_known = len(known) == len(self._asked.lines) and bool(known)
        ran_out = False

        try:
            copies, placed = self._place(known)
        except _RanOutError:
            copies, placed, ran_out = 0, {}, True

        taken = self._taken(placed)
        lines = tuple(
            self._line(line, placed, taken, ran_out=ran_out) for line in self._asked.lines
        )
        plates = [] if ran_out else self._plates_that_fit(known)
        plate_ids = tuple(one for one in plates if one is not None)

        return PrintVerdict(
            lines=lines,
            options=tuple(self._options(line) for line in self._asked.lines),
            changes=self._changes(lines, copies, plate_ids) if is_known and not ran_out else (),
            copies_fitting=copies if is_known and not ran_out else None,
            plates_fitting=plate_ids,
            spool_of={
                (plate_id, channel, copy): spool_id
                for (plate_id, channel), of_line in placed.items()
                for copy, spool_id in of_line.items()
            },
            add_spool_g=self._spool_to_add(lines),
            has_only_sample_spools=not self._spools and self._has_others,
        )

    # --- Which spools may be used ---

    def _usable_for(self, line: LineToCheck) -> tuple[int, ...]:
        """Positions of the spools that a line can take. A chosen spool is the only one."""
        if line.spool_id is not None:
            at = self._position.get(line.spool_id)

            return () if at is None else (at,)

        if not self._app_chooses(line):
            return ()

        return tuple(at for at, spool in enumerate(self._spools) if self._is_same(line, spool))

    def _app_chooses(self, line: LineToCheck) -> bool:
        is_known = None not in (line.filament.material, line.filament.colour_name)

        return self._asked.chooses_spools and is_known

    def _is_same(self, line: LineToCheck, spool: SpoolOnHand) -> bool:
        """The app only chooses a spool of which it knows that it is the same filament."""
        return (
            spool.colour_name is not None
            and other_filament(line.filament, self._stock[spool.ref.spool_id]) is None
        )

    def _room(self, at: int) -> Decimal:
        """What new plates can get. A spool that a print holds whole gives nothing."""
        spool = self._spools[at]

        return (spool.free_g or Decimal(0)) if spool.can_be_used_now else Decimal(0)

    # --- Dividing ---

    def _place(
        self, lines: Sequence[LineToCheck]
    ) -> tuple[int, dict[tuple[UUID | None, int], dict[int, UUID]]]:
        """As many whole copies as fit, and of the next one the lines that fit beside them."""
        if not lines:
            return 0, {}

        fitting, most = 0, self._asked.copies + 1
        found: Allocation = {}

        while most - fitting > 1:
            tried = (fitting + most) // 2
            allocation = self._divide(self._engine_needs(lines, range(1, tried + 1)))

            if allocation is None:
                most = tried
            else:
                fitting, found = tried, allocation

        if fitting < self._asked.copies:
            whole = self._engine_needs(lines, range(1, fitting + 1))
            extra: list[Need] = []

            for need in self._engine_needs(lines, [fitting + 1]):
                allocation = self._divide([*whole, *extra, need])

                if allocation is not None:
                    extra.append(need)
                    found = allocation

        placed: defaultdict[tuple[UUID | None, int], dict[int, UUID]] = defaultdict(dict)

        for (run_id, number), portions in found.items():
            line = self._asked.lines[number]
            placed[line.key][int(run_id.split(":")[0])] = self._spools[
                portions[0].spool
            ].ref.spool_id

        return fitting, dict(placed)

    def _engine_needs(self, lines: Sequence[LineToCheck], copies: Sequence[int]) -> list[Need]:
        colours = Counter(line.plate_id for line in lines)
        number_of = {line.key: number for number, line in enumerate(self._asked.lines)}

        return [
            Need(
                run_id=f"{copy}:{line.plate_id}",
                channel=number_of[line.key],
                reserve_mg=to_mg_up(self._needs[line.key] or Decimal(0)),
                estimate_mg=to_mg_up(line.grams or Decimal(0)),
                spools=self._usable[line.key],
                may_switch=False,
                most_spools=colours[line.plate_id],
            )
            for copy in copies
            for line in lines
        ]

    def _divide(self, needs: Sequence[Need]) -> Allocation | None:
        """First with the spools of the last good print where they have enough for every copy."""
        amounts = tuple(to_mg_down(self._room(at)) for at in range(len(self._spools)))
        stock = Stock(left=amounts, for_new=amounts)
        last = {self._position[one] for one in self._asked.last_spool_ids if one in self._position}
        preferred = [
            replace(need, spools=tuple(at for at in need.spools if at in last) or need.spools)
            for need in needs
        ]

        for wanted in [preferred, needs] if preferred != list(needs) else [needs]:
            if any(not need.spools for need in wanted) or overcommitted(wanted, stock):
                continue

            search = AllocationSearch(wanted, stock, Meter(_STEPS))
            found = next(search.solutions(1), None)

            if found is not None:
                return found

            if not search.complete:
                raise _RanOutError

        return None

    def _taken(
        self, placed: Mapping[tuple[UUID | None, int], Mapping[int, UUID]]
    ) -> Mapping[UUID, Decimal]:
        """What the copies that fit take from each spool together."""
        taken: defaultdict[UUID, Decimal] = defaultdict(Decimal)

        for key, of_line in placed.items():
            for spool_id in of_line.values():
                taken[spool_id] += self._needs[key] or Decimal(0)

        return taken

    def _plates_that_fit(self, lines: Sequence[LineToCheck]) -> list[UUID | None]:
        """In their order, each beside the ones before it, with all copies."""
        fitting: list[UUID | None] = []

        for plate_id in dict.fromkeys(line.plate_id for line in self._asked.lines):
            wanted = [line for line in lines if line.plate_id in (*fitting, plate_id)]
            asked = [line for line in self._asked.lines if line.plate_id == plate_id]

            # A colour of it without grams isn't among the known lines.
            if sum(line.plate_id == plate_id for line in wanted) < len(asked):
                continue

            try:
                needs = self._engine_needs(wanted, range(1, self._asked.copies + 1))
                fits = self._divide(needs) is not None
            except _RanOutError:
                fits = False

            if fits:
                fitting.append(plate_id)

        return fitting

    # --- One line ---

    def _line(
        self,
        line: LineToCheck,
        placed: Mapping[tuple[UUID | None, int], Mapping[int, UUID]],
        taken: Mapping[UUID, Decimal],
        *,
        ran_out: bool,
    ) -> CheckedLine:
        need_g = self._needs[line.key]
        answer = CheckedLine(
            plate_id=line.plate_id,
            channel=line.channel,
            need_g=need_g,
            verdict=LineVerdict.CHECK_RAN_OUT,
            waste_missing=line.waste_missing,
        )
        of_line = placed.get(line.key, {})
        copies = Counter(of_line.values())
        on_line = tuple(
            self._spool(self._spools[self._position[spool_id]], count, taken)
            for spool_id, count in copies.items()
        )

        if need_g is None:
            return self._without_grams(line, answer)

        if ran_out:
            return answer

        if len(of_line) == self._asked.copies:
            return self._fitting(answer, on_line)

        return self._short(line, need_g, answer, on_line, taken)

    def _spool(self, one: SpoolOnHand, copies: int, taken: Mapping[UUID, Decimal]) -> CheckedSpool:
        spool_id = one.ref.spool_id
        needed_g = taken.get(spool_id)
        free_g = one.free_g if one.can_be_used_now else None

        return CheckedSpool(
            spool=one.ref,
            material=one.material,
            colour_name=one.colour_name,
            colour_hex=self._stock[spool_id].colour_hex,
            free_g=free_g,
            copies=copies,
            needed_g=needed_g,
            left_g=None if free_g is None or needed_g is None else free_g - needed_g,
            is_old_reading=self._free[spool_id].certainty is AmountCertainty.OLD_READING,
            used_by=one.used_by,
        )

    def _without_grams(self, line: LineToCheck, answer: CheckedLine) -> CheckedLine:
        """The spool that the owner chose stays on the line, with what is wrong with it."""
        at = self._position.get(line.spool_id) if line.spool_id is not None else None

        if line.spool_id is not None and at is None:
            return replace(answer, verdict=LineVerdict.SPOOL_GONE)

        if at is None:
            return replace(
                answer,
                verdict=(
                    LineVerdict.GRAMS_UNKNOWN
                    if self._app_chooses(line)
                    else LineVerdict.NO_SPOOL_CHOSEN
                ),
            )

        one = self._spools[at]
        verdict = LineVerdict.GRAMS_UNKNOWN

        if one.used_by is not None:
            verdict = LineVerdict.IN_USE
        elif one.is_never_weighed:
            verdict = LineVerdict.NEVER_WEIGHED

        return replace(answer, verdict=verdict, spools=(self._spool(one, 0, {}),))

    def _fitting(self, answer: CheckedLine, on_line: tuple[CheckedSpool, ...]) -> CheckedLine:
        doubts = {doubt for one in on_line for doubt in self._doubts(one.spool.spool_id)}
        is_tight = any(one.left_g is not None and one.left_g < _TIGHT_BELOW_G for one in on_line)
        verdict = LineVerdict.TIGHT if is_tight else LineVerdict.ENOUGH

        return replace(
            answer,
            verdict=LineVerdict.PROBABLY_ENOUGH if doubts else verdict,
            spools=on_line,
            doubts=tuple(one for one in Doubt if one in doubts),
        )

    def _doubts(self, spool_id: UUID) -> list[Doubt]:
        free = self._free[spool_id]
        doubts = []

        if free.prints_miss_waste:
            still_held = any(
                hold.waste_missing and hold.counts and hold.print_id is not None
                for hold in free.holds
            )
            doubts.append(
                Doubt.PRINT_LEAVES_OUT_WASTE if still_held else Doubt.LAST_PRINT_LEFT_OUT_WASTE
            )

        if free.certainty is AmountCertainty.ROUGH:
            doubts.append(Doubt.ROUGH_WEIGHT)

        return doubts

    def _short(
        self,
        line: LineToCheck,
        need_g: Decimal,
        answer: CheckedLine,
        on_line: tuple[CheckedSpool, ...],
        taken: Mapping[UUID, Decimal],
    ) -> CheckedLine:
        """Why the next copy has no spool, by the spool that stands on the line."""
        if line.spool_id is not None and line.spool_id not in self._position:
            return replace(answer, verdict=LineVerdict.SPOOL_GONE)

        usable = [self._spools[at] for at in self._usable[line.key]]

        if not usable:
            return replace(
                answer,
                verdict=(
                    LineVerdict.NO_SUCH_SPOOL
                    if self._app_chooses(line)
                    else LineVerdict.NO_SPOOL_CHOSEN
                ),
            )

        def left_on(spool: SpoolOnHand) -> Decimal:
            room = self._room(self._position[spool.ref.spool_id])

            return room - taken.get(spool.ref.spool_id, Decimal(0))

        named = self._named_when_short(usable, need_g, left_on)
        verdict = LineVerdict.TOO_LITTLE
        short_g: Decimal | None = need_g - left_on(named)

        if named.is_never_weighed:
            verdict, short_g = LineVerdict.NEVER_WEIGHED, None
        elif self._may_have_enough_later(named, need_g):
            verdict, short_g = LineVerdict.IN_USE, None

        others = [one for one in on_line if one.spool.spool_id != named.ref.spool_id]
        already = next(
            (one.copies for one in on_line if one.spool.spool_id == named.ref.spool_id), 0
        )

        return replace(
            answer,
            verdict=verdict,
            spools=(*others, self._spool(named, already, taken)),
            short_g=short_g,
            better_spool=self._better(line, need_g, left_on, besides=named),
        )

    def _named_when_short(
        self, usable: Sequence[SpoolOnHand], need_g: Decimal, left_on: _LeftOn
    ) -> SpoolOnHand:
        """The spool of the last print while a print uses it, else the one that is least short."""
        last = [one for one in usable if one.ref.spool_id in self._asked.last_spool_ids]
        waiting = next((one for one in last if self._may_have_enough_later(one, need_g)), None)

        if waiting is not None:
            return waiting

        # Never weighed ones last: about those nobody can say how short they are.
        return min(usable, key=lambda one: (one.is_never_weighed, -left_on(one)))

    @staticmethod
    def _may_have_enough_later(spool: SpoolOnHand, need_g: Decimal) -> bool:
        """A spool that couldn't have enough without the print either just has too little."""
        return spool.used_by is not None and (spool.at_most_g is None or spool.at_most_g >= need_g)

    def _better(
        self, line: LineToCheck, need_g: Decimal, left_on: _LeftOn, *, besides: SpoolOnHand
    ) -> SpoolRef | None:
        """The fullest other one when none has enough: the page says how much it is short."""
        others = [
            one
            for one in self._spools
            if one is not besides and self._is_same(line, one) and one.can_be_used_now
        ]
        enough = [one for one in others if left_on(one) >= need_g]

        if enough:
            return min(enough, key=left_on).ref

        return max(others, key=left_on).ref if others else None

    # --- The list of spools ---

    def _options(self, line: LineToCheck) -> LineOptions:
        need_g = self._needs[line.key]
        options = [self._option(line, one, need_g) for one in self._spools]
        is_filament_known = None not in (line.filament.material, line.filament.colour_name)
        order = _KNOWN_ORDER if need_g is not None and is_filament_known else _UNKNOWN_ORDER

        def place(option: SpoolOption) -> tuple[int, bool, Decimal]:
            free_g = option.free_g or Decimal(0)
            has_other_colour = option.colour_name != line.filament.colour_name

            # With known grams the least that is still enough goes first, else the most.
            if order is _KNOWN_ORDER:
                return order.index(option.group), False, free_g

            return order.index(option.group), has_other_colour, -free_g

        return LineOptions(line.plate_id, line.channel, tuple(sorted(options, key=place)))

    def _option(self, line: LineToCheck, one: SpoolOnHand, need_g: Decimal | None) -> SpoolOption:
        other = other_filament(line.filament, self._stock[one.ref.spool_id])
        room = self._room(self._position[one.ref.spool_id])
        short_g = None
        is_other = other is not None

        if one.used_by is not None and (
            is_other or need_g is None or self._may_have_enough_later(one, need_g)
        ):
            group = ChoiceGroup.IN_USE
        elif one.is_never_weighed:
            group = ChoiceGroup.NEVER_WEIGHED
        elif is_other:
            # How much it would need isn't known yet, so nothing is short.
            is_same_material = one.material.casefold() == (line.filament.material or "").casefold()
            group = ChoiceGroup.ANOTHER_COLOUR if is_same_material else ChoiceGroup.ANOTHER_MATERIAL
        elif need_g is None:
            group = ChoiceGroup.CAN_BE_CHOSEN
        elif room >= need_g:
            group = ChoiceGroup.ENOUGH
        else:
            group, short_g = ChoiceGroup.TOO_LITTLE, need_g - room

        return SpoolOption(
            spool=one.ref,
            material=one.material,
            colour_name=one.colour_name,
            colour_hex=self._stock[one.ref.spool_id].colour_hex,
            group=group,
            free_g=one.free_g if one.can_be_used_now else None,
            short_g=short_g,
            used_by=one.used_by,
        )

    # --- The smallest changes ---

    def _changes(
        self, lines: Sequence[CheckedLine], copies: int, plate_ids: tuple[UUID, ...]
    ) -> tuple[SmallestChange, ...]:
        """Only ones that help, the smallest first."""
        failing = [line for line in lines if not line.fits]

        if not failing:
            return ()

        changes = []

        if copies:
            changes.append(SmallestChange(ChangeKind.FEWER_COPIES, copies=copies))
        elif self._asked.copies > 1 and self._may_fit_once(failing):
            changes.append(SmallestChange(ChangeKind.FEWER_COPIES, copies=1, may_fit=True))

        if plate_ids:
            changes.append(SmallestChange(ChangeKind.FEWER_PLATES, plate_ids=plate_ids))

        # One change is only enough when a single line stands in the way.
        if len(failing) == 1:
            [line] = failing
            missing = self._asked.copies - copies
            on_line = line.spools[-1].spool if line.spools else None

            if (
                on_line is not None
                and missing == 1
                and line.short_g is not None
                and line.short_g <= _WORTH_WEIGHING_G
            ):
                changes.append(
                    SmallestChange(
                        ChangeKind.WEIGH_SPOOL, spool=on_line, short_g=line.short_g, may_fit=True
                    )
                )

            if line.better_spool is not None and self._has_room_for_all(line):
                changes.append(SmallestChange(ChangeKind.ANOTHER_SPOOL, spool=line.better_spool))

        return tuple(changes[:_MOST_CHANGES])

    def _may_fit_once(self, failing: Sequence[CheckedLine]) -> bool:
        """One copy may fit on a spool that a print is using now."""
        asked = {line.key: line for line in self._asked.lines}

        return all(
            line.need_g is not None
            and any(
                self._may_have_enough_later(self._spools[at], line.need_g)
                for at in self._usable[asked[line.plate_id, line.channel].key]
            )
            for line in failing
        )

    def _has_room_for_all(self, line: CheckedLine) -> bool:
        assert line.better_spool is not None  # noqa: S101 - the caller asked
        room = self._room(self._position[line.better_spool.spool_id])

        return line.need_g is not None and room >= line.need_g * self._asked.copies

    def _spool_to_add(self, lines: Sequence[CheckedLine]) -> Decimal | None:
        """How much a new spool needs for the largest line that has none."""
        needed = [
            line.need_g
            for line in lines
            if line.need_g is not None
            and line.verdict in (LineVerdict.TOO_LITTLE, LineVerdict.NO_SUCH_SPOOL)
        ]

        return max(needed, default=None)


# The order of M42.15, and that of M70.1 and M70.2 while nothing is sliced.
_KNOWN_ORDER = (
    ChoiceGroup.ENOUGH,
    ChoiceGroup.CAN_BE_CHOSEN,
    ChoiceGroup.IN_USE,
    ChoiceGroup.ANOTHER_COLOUR,
    ChoiceGroup.ANOTHER_MATERIAL,
    ChoiceGroup.TOO_LITTLE,
    ChoiceGroup.NEVER_WEIGHED,
)
_UNKNOWN_ORDER = (
    ChoiceGroup.ENOUGH,
    ChoiceGroup.CAN_BE_CHOSEN,
    ChoiceGroup.ANOTHER_COLOUR,
    ChoiceGroup.ANOTHER_MATERIAL,
    ChoiceGroup.TOO_LITTLE,
    ChoiceGroup.IN_USE,
    ChoiceGroup.NEVER_WEIGHED,
)
