"""The Filament page: every spool with its figures, the filters and what they leave (D4, "List")."""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from decimal import ROUND_FLOOR, Decimal
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.colours import colour_name
from filamentry.filament.obstacles import obstacle_out
from filamentry.filament.reading import FilamentNow
from filamentry.filament.schemas_amounts import SpoolRefOut
from filamentry.filament.schemas_list import (
    Choice,
    FilamentList,
    ListChoices,
    ListTotal,
    ListView,
    NotCounted,
    SpoolRow,
    SpoolSort,
    UsedUpRow,
)
from filamentry.filament.schemas_spool import ObstacleOut
from filamentry.filament.why_not_free import prints_in_the_way, why_not_free
from filamentry.printer import service as printer
from filamentry.spools import service as spools
from filamentry.spools.administration import CannotBeUsedUp, SpoolDetails
from filamentry.spools.free_filament_types import (
    AmountCertainty,
    FreeFilament,
    HeldAs,
    Hold,
)
from filamentry.spools.schemas import AmountOut

MOST_ROWS = 500

_NEEDS_WEIGHING = (
    AmountCertainty.UNKNOWN,
    AmountCertainty.PROBABLY_EMPTY,
    AmountCertainty.AT_MOST,
    AmountCertainty.OLD_READING,
)
_IS_ABOUT = (AmountCertainty.ROUGH, AmountCertainty.ESTIMATED, AmountCertainty.AT_MOST)

type _Test = Callable[[SpoolDetails], bool]


def needs_weighing(free: FreeFilament) -> bool:
    return free.certainty in _NEEDS_WEIGHING


def list_filament(session: Session, view: ListView) -> FilamentList:
    return _Listing(session, view).answer()


class _Listing:
    def __init__(self, session: Session, view: ListView) -> None:
        self._session = session
        self._view = view
        self._now = FilamentNow(session)
        self._tests: dict[str, _Test] = {
            "q": self._is_found,
            "material": lambda one: _is_one_of(one.stock.material, view.material),
            "colour": lambda one: _is_one_of(_colour(one), view.colour),
            "free": self._has_enough_free,
            "needs": lambda one: not view.needs or self._needs_weighing(one),
            "loaded": lambda one: not view.loaded or self._is_loaded(one),
        }
        # ASSUMPTION(own-things): only spools are looked at. D4 says "anything of your own".
        self._has_own = any(not one.stock.simulated for one in self._now.details.values())

    def answer(self) -> FilamentList:
        matching = self._matching(self._now.in_use)
        counted = self._counted(matching)
        rows = sorted(matching, key=self._order)[:MOST_ROWS]
        used_up = [one for one in self._now.used_up if self._matches(one)]
        samples = [one for one in self._now.in_use if one.stock.simulated]

        return FilamentList(
            unassigned_print_ids=printer.unassigned_print_ids(self._session),
            items=[self._row(one) for one in rows],
            total=len(matching),
            spools_in_use=len(self._counted(self._now.in_use)),
            matching=len(counted),
            matching_samples=sum(one.stock.simulated for one in matching),
            counts_own_only=self._has_own,
            sample_spools=len(samples),
            choices=self._choices(),
            free_total=self._total(counted) if self._view.is_narrowed else None,
            in_the_way=prints_in_the_way(self._session, self._now),
            used_up_count=len(used_up),
            used_up=[_used_up_row(one, self._free(one)) for one in used_up[:MOST_ROWS]]
            if self._view.usedup
            else [],
        )

    def _free(self, one: SpoolDetails) -> FreeFilament:
        return self._now.free[one.stock.spool_id]

    def _needs_weighing(self, one: SpoolDetails) -> bool:
        return one.retired_at is None and needs_weighing(self._free(one))

    def _is_loaded(self, one: SpoolDetails) -> bool:
        return self._now.place_of(one.stock.spool_id) is not None

    # --- Filters ---

    def _matching(
        self, details: Sequence[SpoolDetails], without: str | None = None
    ) -> list[SpoolDetails]:
        return [one for one in details if self._matches(one, without)]

    def _matches(self, one: SpoolDetails, without: str | None = None) -> bool:
        return all(test(one) for name, test in self._tests.items() if name != without)

    def _is_found(self, one: SpoolDetails) -> bool:
        """Every word somewhere, in any order. "b05" finds B-05."""
        stock = one.stock
        texts = (stock.label, stock.material, stock.colour_name, stock.brand, stock.code)
        searched = " ".join(text for text in texts if text).casefold()
        code = (stock.code or "").replace("-", "").casefold()

        return all(
            word in searched or word.replace("-", "") in code
            for word in self._view.q.casefold().split()
        )

    def _has_enough_free(self, one: SpoolDetails) -> bool:
        """Compared with the grams that are shown, rounded down. A used up spool has none."""
        if self._view.free is None:
            return True

        free = self._free(one)
        is_short = bool(free.short_g)

        return (
            one.retired_at is None
            and free.free_g is not None
            and not is_short
            and _whole(free.free_g) >= self._view.free
        )

    # --- Counts and the total ---

    def _counted(self, details: Sequence[SpoolDetails]) -> list[SpoolDetails]:
        """Without the samples, once there is something of the owner's own."""
        return [one for one in details if not (self._has_own and one.stock.simulated)]

    def _choices(self) -> ListChoices:
        def left_by(name: str) -> list[SpoolDetails]:
            return self._counted(self._matching(self._now.in_use, without=name))

        return ListChoices(
            everything=len(self._counted([one for one in self._now.in_use if self._is_found(one)])),
            materials=_counts(one.stock.material for one in left_by("material")),
            colours=_counts(_colour(one) for one in left_by("colour")),
            needs_weighing=sum(map(self._needs_weighing, left_by("needs"))),
            loaded=sum(map(self._is_loaded, left_by("loaded"))),
        )

    def _total(self, counted: Sequence[SpoolDetails]) -> ListTotal | None:
        kinds = {
            ((one.stock.material or "").casefold(), (_colour(one) or "").casefold())
            for one in counted
        }

        if len(kinds) != 1 or not _colour(counted[0]):
            return None

        material = counted[0].stock.material
        if not material:
            return None

        reasons = {one.stock.spool_id: why_not_free(self._free(one)) for one in counted}
        usable = [one for one in counted if reasons[one.stock.spool_id] is None]
        grams = {one.stock.spool_id: _countable(self._free(one)) for one in usable}
        # A short spool is known, and counts as 0.
        is_known = any(
            self._free(one).free_g is not None or self._free(one).short_g for one in usable
        )

        return ListTotal(
            material=material,
            colour_name=_colour(counted[0]) or "",
            free_g=sum(grams.values(), Decimal(0)) if is_known else None,
            most_on_one_g=max(grams.values()) if is_known else None,
            is_about=any(
                self._free(one).certainty in _IS_ABOUT
                for one in usable
                if grams[one.stock.spool_id] > 0
            ),
            not_counted=[
                NotCounted(spool=SpoolRefOut.of(one.stock), reason=reason)
                for one in sorted(counted, key=_by_name)
                if (reason := reasons[one.stock.spool_id]) is not None
            ],
        )

    # --- Rows ---

    @cached_property
    def _obstacles(self) -> dict[UUID, CannotBeUsedUp]:
        in_use = [one.stock.spool_id for one in self._now.in_use]

        return {one.spool_id: one for one in spools.used_up_obstacles(self._session, in_use)}

    def _obstacle(self, spool_id: UUID) -> ObstacleOut | None:
        obstacle = self._obstacles.get(spool_id)

        return None if obstacle is None else obstacle_out(obstacle, self._now.free[spool_id])

    def _order(self, one: SpoolDetails) -> tuple[object, ...]:
        """Spools of the same place in the order stand by name."""
        free = self._free(one)
        by_name = _by_name(one)

        match self._view.sort:
            case SpoolSort.PLAN:
                return (not _planned(free.holds), *by_name)
            case SpoolSort.NAME:
                return by_name
            case SpoolSort.FREE:
                # What is short has nothing free, and an unknown amount comes last.
                return (free.free_g is None, -(free.free_g or 0), *by_name)
            case SpoolSort.LEAST:
                return (free.net_g is None, free.net_g or 0, *by_name)
            case SpoolSort.WEIGHED:
                measured_at = one.stock.measured_at

                return (measured_at is not None, measured_at or one.created_at, *by_name)
            case SpoolSort.ADDED:
                return (-one.created_at.timestamp(), *by_name)

    def _row(self, one: SpoolDetails) -> SpoolRow:
        spool_id = one.stock.spool_id
        free = self._free(one)

        return SpoolRow(
            spool=SpoolRefOut.of(one.stock),
            brand=one.stock.brand,
            amount=AmountOut.of(free),
            reserved_plates=reserved_plates(free),
            cannot_be_used_up=self._obstacle(spool_id),
            last_weighing=self._now.last_weighing(spool_id),
            needs_weighing=needs_weighing(free),
            why_not_free=why_not_free(free),
            is_before_running_print=self._now.is_before_running_print(spool_id),
            slot=self._now.place_of(spool_id),
        )


def _used_up_row(one: SpoolDetails, free: FreeFilament) -> UsedUpRow:
    assert one.retired_at is not None  # noqa: S101 - only used up spools get here

    return UsedUpRow(
        spool=SpoolRefOut.of(one.stock),
        brand=one.stock.brand,
        amount=AmountOut.of(free),
        retired_at=one.retired_at,
    )


def reserved_plates(free: FreeFilament) -> int:
    """ "For 2 plates": every plate of the plan and every print outside it, each once."""
    return len(
        {
            hold.planned_run_id or hold.print_id
            for hold in free.holds
            if hold.counts and hold.held_as in (HeldAs.RESERVATION, HeldAs.LINKED_ESTIMATE)
        }
    )


def _planned(holds: Sequence[Hold]) -> bool:
    return any(hold.held_as is HeldAs.RESERVATION for hold in holds)


def _by_name(one: SpoolDetails) -> tuple[str, str]:
    return one.stock.label.casefold(), one.stock.code or ""


def _colour(one: SpoolDetails) -> str | None:
    return colour_name(one.stock.colour_name, one.stock.colour_hex)


def _is_one_of(value: str | None, wanted: Sequence[str]) -> bool:
    return not wanted or (value or "").casefold() in {one.casefold() for one in wanted}


def _counts(values: Iterable[str | None]) -> list[Choice]:
    """By name; the way it was written first stands for all."""
    written: dict[str, str] = {}
    counts: Counter[str] = Counter()

    for value in values:
        if value:
            written.setdefault(value.casefold(), value)
            counts[value.casefold()] += 1

    return [Choice(value=written[key], count=counts[key]) for key in sorted(counts)]


def _whole(grams: Decimal) -> Decimal:
    return grams.to_integral_value(rounding=ROUND_FLOOR)


def _countable(free: FreeFilament) -> Decimal:
    """Short and unknown spools count as nothing."""
    return Decimal(0) if free.free_g is None or free.short_g else _whole(free.free_g)
