"""Public functions of the spools module. Other modules call these, never the tables.

The functions live in one file per subject; this is the only place other modules import from.
"""

from filamentry.spools.booking_again import settle_again
from filamentry.spools.books import spools_with_weighing_notes
from filamentry.spools.catalogue import (
    add_spool,
    add_spool_with_event,
    find_spools,
    get_spool,
    list_stock,
    low_stock,
    spool_amounts,
    update_spool,
)
from filamentry.spools.codes import find_by_code
from filamentry.spools.free_filament import what_is_free
from filamentry.spools.free_filament_types import (
    Anchor,
    AnchorKind,
    FreeFilament,
    LinkedEstimate,
    PrintOnSpool,
    SpoolFacts,
    UsedStretch,
)
from filamentry.spools.history import anchor as anchor_value
from filamentry.spools.history import usage as usage_value
from filamentry.spools.inputs import less_empty_spool
from filamentry.spools.late_swaps import moves_that_apply
from filamentry.spools.ledger import adjust_spool, explain_balance, spool_ledger
from filamentry.spools.measuring import measured_use, weighing_id_at, weighing_outside_print
from filamentry.spools.partial_usage import edit_line, usage_lines, without_estimates
from filamentry.spools.planning_stock import (
    HeldForRun,
    PlanningStock,
    WhyNotNew,
    stock_for_plan,
)
from filamentry.spools.preferences import get_preferences, update_preferences
from filamentry.spools.previews import free_filament
from filamentry.spools.print_answers import (
    measured_by_weighing,
    spools_of_print,
    used_before_weighing,
)
from filamentry.spools.reports import report_print, was_said_to_be_over
from filamentry.spools.reservations import replace_reservations, reservations_for_runs
from filamentry.spools.run_links import link_run, lock_for_settlements, unlink_run
from filamentry.spools.run_outcomes import await_settlement
from filamentry.spools.settlement_result import prints_with_open_lines
from filamentry.spools.settlements import settle_attempt
from filamentry.spools.slot_answers import end_slots, keep_slot_spool, slot_colour_answers
from filamentry.spools.slot_reading import (
    contents_so_far,
    slot_states,
    slots_at,
    slots_during,
)
from filamentry.spools.slots import (
    assign_slot,
    charged_to_slot,
    clear_slot,
    prints_of_slot_change,
)
from filamentry.spools.spool_history import spool_history
from filamentry.spools.tares import correct_tare, preview_tare_correction
from filamentry.spools.undoing import preview_undo, prints_of_slot_undo, undo
from filamentry.spools.usage_report import (
    ExactCost,
    attempt_costs,
    attempt_usage,
    filament_cost,
    in_cents,
    last_print_cost,
    line_use,
)
from filamentry.spools.used_up import (
    can_be_deleted,
    delete_spool,
    mark_labels_printed,
    restore_spool,
    retire_spool,
    retire_spools,
    used_up_obstacles,
)
from filamentry.spools.voiding import move_usage, void_usage
from filamentry.spools.weighing import place_reading, record_reading

__all__ = [
    "Anchor",
    "AnchorKind",
    "ExactCost",
    "FreeFilament",
    "HeldForRun",
    "LinkedEstimate",
    "PlanningStock",
    "PrintOnSpool",
    "SpoolFacts",
    "UsedStretch",
    "WhyNotNew",
    "add_spool",
    "add_spool_with_event",
    "adjust_spool",
    "anchor_value",
    "assign_slot",
    "attempt_costs",
    "attempt_usage",
    "await_settlement",
    "can_be_deleted",
    "charged_to_slot",
    "clear_slot",
    "contents_so_far",
    "correct_tare",
    "delete_spool",
    "edit_line",
    "end_slots",
    "explain_balance",
    "filament_cost",
    "find_by_code",
    "find_spools",
    "free_filament",
    "get_preferences",
    "get_spool",
    "in_cents",
    "keep_slot_spool",
    "last_print_cost",
    "less_empty_spool",
    "line_use",
    "link_run",
    "list_stock",
    "lock_for_settlements",
    "low_stock",
    "mark_labels_printed",
    "measured_by_weighing",
    "measured_use",
    "move_usage",
    "moves_that_apply",
    "place_reading",
    "preview_tare_correction",
    "preview_undo",
    "prints_of_slot_change",
    "prints_of_slot_undo",
    "prints_with_open_lines",
    "record_reading",
    "replace_reservations",
    "report_print",
    "reservations_for_runs",
    "restore_spool",
    "retire_spool",
    "retire_spools",
    "settle_again",
    "settle_attempt",
    "slot_colour_answers",
    "slot_states",
    "slots_at",
    "slots_during",
    "spool_amounts",
    "spool_history",
    "spool_ledger",
    "spools_of_print",
    "spools_with_weighing_notes",
    "stock_for_plan",
    "undo",
    "unlink_run",
    "update_preferences",
    "update_spool",
    "usage_lines",
    "usage_value",
    "used_before_weighing",
    "used_up_obstacles",
    "void_usage",
    "was_said_to_be_over",
    "weighing_id_at",
    "weighing_outside_print",
    "what_is_free",
    "without_estimates",
]
