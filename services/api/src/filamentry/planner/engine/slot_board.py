"""What is in the slots of one printer while a plan is made."""

from collections.abc import Iterable, Sequence

from filamentry.planner.engine.types import Printer, SlotLoad


class SlotBoard:
    """What is in the slots of one printer, and which spool makes room for the next."""

    def __init__(self, printer: Printer) -> None:
        self.count = printer.channel_count
        self.content = {
            item.slot: item.spool_id
            for item in printer.loaded
            if item.slot <= printer.channel_count
        }

    def missing(self, spool_ids: Iterable[str]) -> list[str]:
        present = set(self.content.values())

        return [spool_id for spool_id in spool_ids if spool_id not in present]

    def take_out(self, spool_id: str) -> None:
        self.content = {slot: held for slot, held in self.content.items() if held != spool_id}

    def load(
        self, spool_ids: Sequence[str], keep: frozenset[str], next_use: dict[str, int]
    ) -> tuple[SlotLoad, ...]:
        """Empty slots first, then the spool that is needed again last or never."""
        loads: list[SlotLoad] = []

        for spool_id in self.missing(spool_ids):
            slot = self._free_slot(spool_ids, keep, next_use)
            loads.append(SlotLoad(slot, spool_id, self.content.get(slot)))
            self.content[slot] = spool_id

        return tuple(loads)

    def slot_of(self, spool_id: str) -> int:
        return next(slot for slot in sorted(self.content) if self.content[slot] == spool_id)

    def _free_slot(
        self, needed_now: Sequence[str], keep: frozenset[str], next_use: dict[str, int]
    ) -> int:
        never = len(next_use) + 1_000_000

        def rank(slot: int) -> tuple[bool, bool, int, int]:
            held = self.content.get(slot)

            if held is None:
                return (False, False, -never - 1, slot)

            return (held in needed_now, held in keep, -next_use.get(held, never), slot)

        return min(range(1, self.count + 1), key=rank)
