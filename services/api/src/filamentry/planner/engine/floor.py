"""What is settled so far while a plan for several printers is built, and the ways to go on."""

from dataclasses import dataclass, field

from filamentry.planner.engine.calendar import Block
from filamentry.planner.engine.drafts import Placement, Takeoff
from filamentry.planner.engine.slot_board import SlotBoard
from filamentry.planner.engine.types import Printer


@dataclass(frozen=True)
class Option:
    """One run on one printer, as early as it can go now."""

    run_id: str
    printer: Printer
    loading_start: int
    start: int
    finish: int
    removal: Block
    swap: int  # seconds of swapping before the loading, on a printer that stood still
    work_behind: int  # printing in the longest chain that waits for this run, itself included


@dataclass
class Floor:
    """Everything that is settled so far."""

    boards: dict[str, SlotBoard]
    free_at: dict[str, int]
    attended: list[tuple[int, int]] = field(default_factory=list)
    spool_use: list[tuple[int, str, int, int]] = field(default_factory=list)
    removed_at: dict[str, int] = field(default_factory=dict)
    started_at: dict[str, int] = field(default_factory=dict)
    placements: list[Placement] = field(default_factory=list)
    takeoffs: list[Takeoff] = field(default_factory=list)
    needs_swap: set[str] = field(default_factory=set)  # printers with something on the bed
    clock: int = 0  # work is added in order of time, so that slots stay true
