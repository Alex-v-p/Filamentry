"""What the Filament pages read and save. No other module calls this one."""

from filamentry.filament.actions import (
    adjust_spool,
    delete_spool,
    mark_used_up,
    preview_adjustment,
    preview_undo,
    undo,
    use_again,
)
from filamentry.filament.history import spool_history
from filamentry.filament.listing import list_filament
from filamentry.filament.new_spool import filament_left, new_spool_start
from filamentry.filament.slot_changes import (
    change_slot,
    move_late_swap,
    preview_late_swap,
    preview_slot_change,
)
from filamentry.filament.slots import answer_slot_colour, filament_slots, keep_spool_in_slot
from filamentry.filament.spool_page import spool_page
from filamentry.filament.to_weigh import spool_to_weigh
from filamentry.filament.weighing import preview_weighing, save_weighing

__all__ = [
    "adjust_spool",
    "answer_slot_colour",
    "change_slot",
    "delete_spool",
    "filament_left",
    "filament_slots",
    "keep_spool_in_slot",
    "list_filament",
    "mark_used_up",
    "move_late_swap",
    "new_spool_start",
    "preview_adjustment",
    "preview_late_swap",
    "preview_slot_change",
    "preview_undo",
    "preview_weighing",
    "save_weighing",
    "spool_history",
    "spool_page",
    "spool_to_weigh",
    "undo",
    "use_again",
]
