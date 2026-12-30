"""Everything about the spools that one request needs, read once."""

from collections.abc import Collection
from datetime import datetime
from functools import cached_property
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.errors import NotFoundError
from filamentry.core.plan_port import plan
from filamentry.core.plan_schemas import SpoolPlanOut
from filamentry.filament.schemas_amounts import LastWeighing, SlotRefOut, SpoolRefOut
from filamentry.printer import service as printer
from filamentry.printer.contracts import ReportedSlots, SourceKind
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolDetails, SpoolFilter
from filamentry.spools.contracts import SlotStates, SpoolStock
from filamentry.spools.free_filament_types import AmountCertainty, FreeFilament, HoldPhase
from filamentry.spools.history_contracts import HistoryKind, HistoryLine, NotCountedReason

# More spools than one person has. The page gets them in one answer, so it never adds up grams.
MOST_SPOOLS = 5000

_AMOUNTS = (
    HistoryKind.FIRST_AMOUNT,
    HistoryKind.WEIGHED,
    HistoryKind.ROUGH_AMOUNT,
    HistoryKind.NUMBER_WAS_WRONG,
)

# Weighings stand among the newest lines, between the prints since.
_LINES_TO_LOOK_AT = 50


def demo_age_clock(session: Session, slots: ReportedSlots) -> datetime | None:
    """By which clock a sample weighing has an age: that of the recording, while it is followed."""
    return printer.demo_moment(session) if slots.source.kind is SourceKind.DEMO else None


def place_in_history(session: Session, stock: SpoolStock) -> datetime | None:
    """Where something that the owner does now stands in the history of this spool.

    A sample spool goes by the clock of the recording, to be in order with the demo prints. The time
    that is shown stays the real one. None: the real time decides the place too.
    """
    return printer.demo_moment(session) if stock.simulated else None


def spool_refs(session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolRefOut]:
    """By ID. A spool that was deleted since is left out."""
    if not spool_ids:
        return {}

    return {one.spool_id: SpoolRefOut.of(one) for one in spools.list_stock(session, [*spool_ids])}


def plan_of_spool(session: Session, spool_id: UUID) -> SpoolPlanOut | None:
    """What the accepted plan still wants of it, as the spool is now. None: nothing."""
    return plans_of_spools(session, [spool_id]).get(spool_id)


def plans_of_spools(session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolPlanOut]:
    """``plan_of_spool`` for several, with the plan read once. Without those that it wants nothing
    of."""
    return {
        spool_id: SpoolPlanOut.model_validate(found)
        for spool_id, found in plan().on_spools(session, spool_ids).items()
    }


class FilamentNow:
    """The spools with what is free on each, and what is in the printer that is followed."""

    def __init__(
        self, session: Session, *, only: Collection[UUID] | None = None, only_loaded: bool = False
    ) -> None:
        """Read the selected spools, the loaded ones, or the whole stock."""
        self._session = session
        self.reported: ReportedSlots = printer.reported_slots(session)
        self.places: SlotStates = spools.slot_states(
            session, self.reported.source.slots_id, self.reported.source.channels
        )
        demo_now = demo_age_clock(session, self.reported)
        self.details: dict[UUID, SpoolDetails]
        self.free: dict[UUID, FreeFilament]

        if only_loaded:
            ids = {
                one.spool_id
                for one in (*self.places.slots, self.places.holder)
                if one.spool_id is not None
            }
            amounts = spools.spool_amounts(session, ids, demo_now=demo_now)
            self.details = {spool_id: details for spool_id, (details, _) in amounts.items()}
            self.free = {spool_id: free for spool_id, (_, free) in amounts.items()}
            return

        if only is None:
            found, _ = spools.find_spools(
                session, SpoolFilter(include_retired=True), limit=MOST_SPOOLS, offset=0
            )
        else:
            found = [spools.get_spool(session, spool_id, demo_now=demo_now) for spool_id in only]

        self.details = {one.stock.spool_id: one for one in found}
        self.free = spools.free_filament(session, self.details.keys(), demo_now=demo_now)

    @property
    def in_use(self) -> list[SpoolDetails]:
        return [one for one in self.details.values() if one.retired_at is None]

    @property
    def used_up(self) -> list[SpoolDetails]:
        """The newest first."""
        gone = [one for one in self.details.values() if one.retired_at is not None]

        return sorted(gone, key=lambda one: one.retired_at or one.created_at, reverse=True)

    def ref(self, spool_id: UUID) -> SpoolRefOut:
        details = self.details.get(spool_id)

        if details is None:
            raise NotFoundError("This spool does not exist.", code="spool_not_found")

        return SpoolRefOut.of(details.stock)

    def is_before_running_print(self, spool_id: UUID) -> bool:
        """A running print uses the spool, and it was last weighed before that print started."""
        measured_at = self.details[spool_id].stock.measured_at

        return measured_at is not None and any(
            started_at is not None and measured_at < started_at
            for hold in self.free[spool_id].holds
            if hold.phase is HoldPhase.RUNNING and hold.is_certain and hold.print_id is not None
            for started_at in [self._started.get(hold.print_id)]
        )

    @cached_property
    def _started(self) -> dict[UUID, datetime | None]:
        running = {
            hold.print_id
            for free in self.free.values()
            for hold in free.holds
            if hold.phase is HoldPhase.RUNNING and hold.print_id is not None
        }
        answers = printer.print_answers(self._session, running)

        return {print_id: one.started_at for print_id, one in answers.items()}

    def place_of(self, spool_id: UUID) -> SlotRefOut | None:
        """Only of the printer that is followed: a spool in another one is not in a slot here."""
        for place in (*self.places.slots, self.places.holder):
            if place.spool_id == spool_id:
                return SlotRefOut(slot_kind=place.slot_kind, channel=place.channel)

        return None

    def last_weighing(self, spool_id: UUID) -> LastWeighing | None:
        """None: never weighed."""
        details = self.details[spool_id]
        stock = details.stock
        certainty = self.free[spool_id].certainty

        if stock.measured_at is None:
            return self._weighing_that_waits(details) if spool_id in self._weighing_notes else None

        net_g = (
            None
            if details.gross_g is None or details.tare_g is None
            else details.gross_g - details.tare_g
        )

        return LastWeighing(
            measured_at=stock.measured_at,
            gross_g=details.gross_g,
            tare_g=details.tare_g,
            tare_is_guess=details.tare_is_guess,
            during_print=certainty is AmountCertainty.AT_MOST
            and spool_id in self._weighing_notes
            and self._was_during_a_print(spool_id),
            empty_weight_missing=False,
            is_whole_story=net_g is not None and net_g == stock.net_g,
        )

    @cached_property
    def _weighing_notes(self) -> set[UUID]:
        return spools.spools_with_weighing_notes(self._session, self.details.keys())

    def _weighing_that_waits(self, details: SpoolDetails) -> LastWeighing | None:
        """Weighed, but nobody entered the empty weight, so it doesn't count yet."""
        for line in self._newest_lines(details.stock.spool_id):
            if line.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN and line.happened_at:
                return LastWeighing(
                    measured_at=line.happened_at,
                    gross_g=line.gross_g,
                    tare_g=None,
                    tare_is_guess=False,
                    during_print=line.during_attempt_id is not None,
                    empty_weight_missing=True,
                    is_whole_story=False,
                )

        return None

    def _was_during_a_print(self, spool_id: UUID) -> bool:
        last = next(
            (
                line
                for line in self._newest_lines(spool_id)
                if line.kind in _AMOUNTS and line.not_counted is None
            ),
            None,
        )

        return last is not None and last.during_attempt_id is not None

    def _newest_lines(self, spool_id: UUID) -> list[HistoryLine]:
        lines, _ = spools.spool_history(self._session, spool_id, limit=_LINES_TO_LOOK_AT, offset=0)

        return lines
