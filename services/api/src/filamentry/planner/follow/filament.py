"""What the spools of the plan hold and what falls short. ``spools`` alone says what is free."""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_FLOOR, Decimal
from functools import cached_property
from uuid import UUID

from filamentry.core.quantities import ceil_grams
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, PlateRequirement
from filamentry.planner.engine.reserve import reserve_grams
from filamentry.planner.engine.types import ReservePolicy
from filamentry.planner.follow.facts import OpenPrint, PlanNow
from filamentry.planner.plan_contracts import PlanLeftOutReason, PlanLine, PlanRun
from filamentry.spools import service as spools
from filamentry.spools.contracts import Reservation, ReservationState, SpoolStock
from filamentry.spools.free_filament_types import FreeFilament, HeldAs

_HELD = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)
# Below this a spool that something outside the plan uses is worth weighing (D5, A17).
LITTLE_LEFT_G = Decimal(20)


@dataclass(frozen=True)
class Shortage:
    """The accepted plan needs more of this spool than there is."""

    spool_id: UUID
    short_g: Decimal
    at_least: bool
    # The plates on it that haven't started, in the order of the plan.
    run_ids: tuple[UUID, ...]


class PlanFilament:
    def __init__(self, now: PlanNow) -> None:
        self._now = now

    # --- What each plate holds ---

    @cached_property
    def reservations(self) -> dict[UUID, list[Reservation]]:
        """Those that still hold something, by planned print."""
        found = spools.reservations_for_runs(
            self._now.session, [run.run_id for run in self._now.plan.runs]
        )

        return {
            run_id: [one for one in listed if one.state in _HELD]
            for run_id, listed in found.items()
        }

    def held_g(self, run_id: UUID, line: PlanLine) -> Decimal | None:
        """What is reserved for this colour now. None: nothing."""
        held = [
            one.line.reserved_g
            for one in self.reservations[run_id]
            if one.line.channel == line.channel and one.line.spool_id == line.spool_id
        ]

        return sum(held, Decimal(0)) if held else None

    def reserved_g(self) -> Decimal:
        return sum(
            (one.line.reserved_g for listed in self.reservations.values() for one in listed),
            Decimal(0),
        )

    def without_filament(self) -> list[tuple[PlanRun, PlanLine]]:
        """Plates to print whose filament was given back, after their print was unlinked."""
        return [
            (run, line)
            for run in self._now.to_print
            for line in run.lines
            if line.reserved_g and self.held_g(run.run_id, line) is None
        ]

    # --- The spools ---

    @cached_property
    def spool_ids(self) -> tuple[UUID, ...]:
        """Of the plan, in the order in which they are used."""
        found = [
            line.spool_id
            for run in self._now.plan.runs
            if run.place is not None
            for line in run.lines
            if line.spool_id is not None
        ]

        return tuple(dict.fromkeys(found))

    @cached_property
    def stock(self) -> dict[UUID, SpoolStock]:
        """Every spool that isn't used up, also those that aren't in the plan."""
        return {one.spool_id: one for one in spools.list_stock(self._now.session)}

    @cached_property
    def free(self) -> dict[UUID, FreeFilament]:
        return spools.free_filament(self._now.session, sorted({*self.stock, *self.spool_ids}))

    def shortages(self) -> list[Shortage]:
        """A plate that prints from a spool that was weighed meanwhile isn't counted: that is part
        of what ``spools`` calls short."""
        waiting: defaultdict[UUID, list[UUID]] = defaultdict(list)

        for run in self._now.to_print:
            for line in run.lines:
                if line.spool_id is not None and self.held_g(run.run_id, line) is not None:
                    waiting[line.spool_id].append(run.run_id)

        found = []

        for spool_id, run_ids in waiting.items():
            free = self.free[spool_id]

            if free.short_g:
                found.append(
                    Shortage(
                        spool_id,
                        ceil_grams(free.short_g),
                        free.short_is_at_least,
                        tuple(dict.fromkeys(run_ids)),
                    )
                )

        return found

    # --- Other prints on these spools ---

    def outside_prints(self) -> list[OpenPrint]:
        planned = {run.run_id for run in self._now.plan.runs}

        return [one for one in self._now.open_prints if one.print.planned_run_id not in planned]

    def used_by(self, spool_id: UUID) -> OpenPrint | None:
        """The print outside the plan that uses this spool, or did and isn't confirmed."""
        for one in self.outside_prints():
            if spool_id in spools_of(one):
                return one

        return None

    def stays_unknown_after(self, spool_id: UUID, attempt_id: UUID) -> bool:
        """Whether the free grams can't be told once this print is confirmed with its estimate:
        another print holds the spool whole, or an unknown amount came off since the last
        weighing."""
        free = self.free[spool_id]

        if free.free_unknown_until is not None or free.is_upper_bound:
            return True

        return any(
            hold.held_as in (HeldAs.WHOLE_SPOOL, HeldAs.UNSPLIT_TOTAL)
            and hold.print_id != attempt_id
            for hold in free.holds
        )

    # --- Another plate on a spool ---

    def plate(self, run: PlanRun) -> PlateRequirement | None:
        return self._now.plates.get(run.plate_id)

    def alike(self, run: PlanRun, channel: ChannelRequirement) -> list[SpoolStock]:
        """The spools with this material and colour that this plate may use at all."""
        wanted = (channel.material or "").casefold(), (channel.colour_name or "").casefold()

        return [
            stock
            for stock in self.stock.values()
            if stock.simulated == run.is_demo
            and stock.material is not None
            and (
                stock.material.casefold(),
                (imports.colour_name(stock.colour_name, stock.colour_hex) or "").casefold(),
            )
            == wanted
        ]

    def shortage_of_left_out(self, run: PlanRun) -> Decimal | None:
        """How much a plate that was left out misses now. 0: it fits. None: it can't be told."""
        if run.left_out is None or run.left_out.reason is not PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            return None

        plate = self._now.plates.get(run.plate_id)

        if plate is None or plate.estimate_stale or not plate.channels:
            return None

        most_short = Decimal(0)
        # Two colours of one plate can't both have the last grams of a spool.
        taken: defaultdict[UUID, Decimal] = defaultdict(Decimal)

        for channel in plate.channels:
            needed = self.needed_g(channel.grams)
            rooms = {
                stock.spool_id: room - taken[stock.spool_id]
                for stock in self.alike(run, channel)
                if (room := self.free[stock.spool_id].new_plates_g) is not None
            }

            if needed is None or not rooms:
                return None

            best = max(rooms, key=lambda spool_id: (rooms[spool_id], spool_id))
            taken[best] += needed
            most_short = max(most_short, needed - rooms[best])

        return ceil_grams(most_short)

    def short_of(self, needed_g: Decimal, room_g: Decimal) -> Decimal:
        """Rounded up. Not above 0: it fits."""
        return ceil_grams(needed_g - room_g)

    def needed_g(self, grams: Decimal | None) -> Decimal | None:
        """With the spare of the settings that the plan was made with."""
        settings = self._now.plan.made_with.settings
        policy = ReservePolicy(1 + settings.extra_percent / 100, settings.extra_g)

        return reserve_grams(grams, policy)


def weighing_key(spool_id: UUID, weighed_at: datetime | None) -> str:
    """Names a weighing for the note "Keep my plan"."""
    moment = "" if weighed_at is None else weighed_at.astimezone(UTC).isoformat()

    return f"{spool_id}|{moment}"


def spools_of(one: OpenPrint) -> set[UUID]:
    """Also those that it may use, when nobody knows which."""
    return {spool.spool_id for line in one.print.filaments for spool in line.spools}


def has_unknown_grams(one: OpenPrint) -> bool:
    """Confirmed, and "Don't know yet" for one of its colours."""
    return any(line.is_confirmed for line in one.print.filaments)


def whole_grams_free(grams: Decimal | None) -> Decimal | None:
    """Cut down, so that nothing looks free that isn't."""
    return None if grams is None else grams.to_integral_value(ROUND_FLOOR)


def in_plan(now: PlanNow, prints: Iterable[OpenPrint]) -> list[OpenPrint]:
    planned: Collection[UUID] = {run.run_id for run in now.plan.runs}

    return [one for one in prints if one.print.planned_run_id in planned]
