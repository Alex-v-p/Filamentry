"""What the owner does at the slots before each plate, from what is in them now.

Every plate leaves its spools where they are, so the answer for a later plate follows from those
before it (D5, "What the slot line says").
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from filamentry.planner.follow.facts import PlanNow
from filamentry.planner.plan_contracts import PlanRun
from filamentry.printer.contracts import SourceKind
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotContent, SlotKind


@dataclass(frozen=True)
class SlotStep:
    """What to do for one colour. Nothing when the spool is in its slot already."""

    slot: int | None
    is_loaded: bool = False
    # Look first: the app doesn't know what is in it.
    is_unknown: bool = False
    takes_out: UUID | None = None


@dataclass(frozen=True)
class _Slot:
    spool_id: UUID | None
    is_unknown: bool


_NEVER_SAID = _Slot(None, is_unknown=True)


class SlotSteps:
    """``of(run_id, channel)`` for every plate that hasn't started."""

    def __init__(self, now: PlanNow, order: Sequence[PlanRun]) -> None:
        self._slots = _slots_now(now)
        self._takes = _spools_it_takes(now)
        self._steps: dict[tuple[UUID, int], SlotStep] = {}
        # None: a spool belongs to another printer than these slots, so nobody can count them.
        self.loads: int | None = 0

        for run in order:
            for line in run.lines:
                if line.spool_id is not None:
                    self._steps[run.run_id, line.channel] = self._load(line.spool_id, line.slot)

    def of(self, run_id: UUID, channel: int) -> SlotStep | None:
        return self._steps.get((run_id, channel))

    def slot_of(self, spool_id: UUID) -> int | None:
        """Where the spool is once these plates are printed. None: in no known slot."""
        return next((slot for slot, held in self._slots.items() if held.spool_id == spool_id), None)

    def _load(self, spool_id: UUID, planned: int | None) -> SlotStep:
        if spool_id not in self._takes:
            self.loads = None

            return SlotStep(None)

        loaded_in = self.slot_of(spool_id)

        if loaded_in is not None:
            return SlotStep(loaded_in, is_loaded=True)

        if planned is None:
            return SlotStep(None)

        before = self._slots.get(planned, _NEVER_SAID)
        self._slots[planned] = _Slot(spool_id, is_unknown=False)
        self.loads = None if self.loads is None else self.loads + 1

        return SlotStep(planned, is_unknown=before.is_unknown, takes_out=before.spool_id)


def _spools_it_takes(now: PlanNow) -> frozenset[UUID]:
    """The slots of the recorded demo take sample spools only, and those of the owner his own
    (D0, "What is demo")."""
    is_demo = now.source.kind is SourceKind.DEMO

    planned = {
        line.spool_id for run in now.plan.runs for line in run.lines if line.spool_id is not None
    }
    stock = spools.list_stock(now.session, sorted(planned))

    return frozenset(one.spool_id for one in stock if one.simulated == is_demo)


def _slots_now(now: PlanNow) -> dict[int, _Slot]:
    states = spools.slot_states(now.session, now.source.slots_id, now.source.channels)

    return {
        one.channel: _Slot(one.spool_id, one.content is SlotContent.UNKNOWN)
        for one in states.slots
        if one.channel is not None and one.slot_kind is SlotKind.FEEDER
    }
