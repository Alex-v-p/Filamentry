"""Public functions of the library module. Other modules call these, never the tables.

The work lives in the files of this module; this is the one door to it.
"""

from filamentry.library.bulk import (
    bulk_archive,
    bulk_collections,
    bulk_favourites,
    bulk_tags,
)
from filamentry.library.catalogue import (
    added_model_item,
    create_model,
    is_empty,
    mark_opened,
    record_model_added,
    set_archived,
    set_description,
    set_favourite,
)
from filamentry.library.choices import filter_choices
from filamentry.library.collection_changes import (
    create_collection,
    delete_collection,
    list_collections,
    mark_collection_opened,
    merge_collections,
    rename_collection,
)
from filamentry.library.comparing import compared_sides
from filamentry.library.context import model_context, reported_prints
from filamentry.library.deletion import delete_model, deletion_preview
from filamentry.library.downloads import derived_file
from filamentry.library.editing import ModelDetails, save_details, update_model
from filamentry.library.entered_facts import (
    record_filaments,
    set_part_filaments,
    set_revision_size,
)
from filamentry.library.file_changes import remove_file, rename_file, restore_file
from filamentry.library.file_moves import move_file_to_model, move_file_to_revision
from filamentry.library.files import (
    attach_file,
    get_derivative,
    hold_file,
    mark_file_missing,
    model_files_of,
    record_derivative,
    record_geometry,
    record_parse_problem,
    store_file,
    stored_file_path,
)
from filamentry.library.filters import is_chosen
from filamentry.library.fits import (
    clear_fit_of_print,
    record_fit,
    save_fit,
    values_changed_by_fit,
)
from filamentry.library.in_use import keep_in_use
from filamentry.library.in_use_then import revisions_in_use_at
from filamentry.library.other_names import (
    add_other_name,
    delete_other_name,
    list_other_names,
    merge_other_names,
    rename_other_name,
)
from filamentry.library.own_tags import keep_tag, set_own_tags_only
from filamentry.library.page import model_page
from filamentry.library.page_files import files_of_page
from filamentry.library.part_moves import (
    PartOfPlate,
    already_printed,
    check_not_printed,
    merge_parts,
    split_by_plate,
    split_part,
)
from filamentry.library.parts import (
    add_part,
    model_of_part,
    parts_merged_into,
    parts_of,
    parts_of_models,
    rename_part,
    reorder_parts,
    suggest_first_part_name,
    update_part,
)
from filamentry.library.parts_together import PartEdit, save_parts
from filamentry.library.prints import (
    imported_prints_of,
    lock_models_of_prints,
    record_imported_print,
    record_prints,
)
from filamentry.library.ranking import ModelCache, library_counts, ranked_models
from filamentry.library.recent_searches import (
    clear_recent_searches,
    decline_name,
    name_offer,
    recent_searches,
    record_search,
)
from filamentry.library.records import model_names, recorded_as_demo
from filamentry.library.related import answer_related, answered_pairs
from filamentry.library.revisions import (
    RevisionName,
    add_older_revision,
    add_revision,
    add_revision_with_entry,
    delete_revision,
    every_revision_of,
    every_revision_of_models,
    next_revision_label,
    revision_refs,
    save_revision,
    set_preferred,
    update_revision,
)
from filamentry.library.saved_searches import (
    create_saved_search,
    delete_saved_search,
    list_saved_searches,
    update_saved_search,
)
from filamentry.library.search import search
from filamentry.library.sizes import size_of
from filamentry.library.sources import (
    ModelMatch,
    add_source,
    find_source,
    link_only_matches,
    mark_source,
    remove_source,
    saved_elsewhere,
    update_source,
)
from filamentry.library.suggesting import near_misses, suggest
from filamentry.library.summaries import PlanningModel, model_summaries, planning_models
from filamentry.library.tag_names import create_tag, delete_tag, list_tags, merge_tags, rename_tag
from filamentry.library.tag_suggestions import (
    DecidedSuggestion,
    SuggestionOutcome,
    close_suggestion,
    decide_tag,
    decided_suggestions,
    is_as_accepted,
    open_suggestions,
    suggest_tag,
)
from filamentry.library.tags import add_tag, is_same_tag, remove_tag, set_tag_lock
from filamentry.library.take_back import (
    RowBefore,
    Rows,
    RowsWanted,
    changed_rows,
    put_model_back,
    put_rows_back,
    read_rows,
    rows_of_model,
    state_of_new_model,
    state_of_rows,
    take_back_new_model,
    values_of,
)
from filamentry.library.undo_values import description_value, revision_unused, tag_value
from filamentry.library.undoing import undo, undo_several
from filamentry.library.units import note_unit, set_model_size, set_unit
from filamentry.library.unused_files import release_file, remove_unused
from filamentry.library.views import last_good_prints

__all__ = [
    "DecidedSuggestion",
    "ModelCache",
    "ModelDetails",
    "ModelMatch",
    "PartEdit",
    "PartOfPlate",
    "PlanningModel",
    "RevisionName",
    "RowBefore",
    "Rows",
    "RowsWanted",
    "SuggestionOutcome",
    "add_older_revision",
    "add_other_name",
    "add_part",
    "add_revision",
    "add_revision_with_entry",
    "add_source",
    "add_tag",
    "added_model_item",
    "already_printed",
    "answer_related",
    "answered_pairs",
    "attach_file",
    "bulk_archive",
    "bulk_collections",
    "bulk_favourites",
    "bulk_tags",
    "changed_rows",
    "check_not_printed",
    "clear_fit_of_print",
    "clear_recent_searches",
    "close_suggestion",
    "compared_sides",
    "create_collection",
    "create_model",
    "create_saved_search",
    "create_tag",
    "decide_tag",
    "decided_suggestions",
    "decline_name",
    "delete_collection",
    "delete_model",
    "delete_other_name",
    "delete_revision",
    "delete_saved_search",
    "delete_tag",
    "deletion_preview",
    "derived_file",
    "description_value",
    "every_revision_of",
    "every_revision_of_models",
    "files_of_page",
    "filter_choices",
    "find_source",
    "get_derivative",
    "hold_file",
    "imported_prints_of",
    "is_as_accepted",
    "is_chosen",
    "is_empty",
    "is_same_tag",
    "keep_in_use",
    "keep_tag",
    "last_good_prints",
    "library_counts",
    "link_only_matches",
    "list_collections",
    "list_other_names",
    "list_saved_searches",
    "list_tags",
    "lock_models_of_prints",
    "mark_collection_opened",
    "mark_file_missing",
    "mark_opened",
    "mark_source",
    "merge_collections",
    "merge_other_names",
    "merge_parts",
    "merge_tags",
    "model_context",
    "model_files_of",
    "model_names",
    "model_of_part",
    "model_page",
    "model_summaries",
    "move_file_to_model",
    "move_file_to_revision",
    "name_offer",
    "near_misses",
    "next_revision_label",
    "note_unit",
    "open_suggestions",
    "parts_merged_into",
    "parts_of",
    "parts_of_models",
    "planning_models",
    "put_model_back",
    "put_rows_back",
    "ranked_models",
    "read_rows",
    "recent_searches",
    "record_derivative",
    "record_filaments",
    "record_fit",
    "record_geometry",
    "record_imported_print",
    "record_model_added",
    "record_parse_problem",
    "record_prints",
    "record_search",
    "recorded_as_demo",
    "release_file",
    "remove_file",
    "remove_source",
    "remove_tag",
    "remove_unused",
    "rename_collection",
    "rename_file",
    "rename_other_name",
    "rename_part",
    "rename_tag",
    "reorder_parts",
    "reported_prints",
    "restore_file",
    "revision_refs",
    "revision_unused",
    "revisions_in_use_at",
    "rows_of_model",
    "save_details",
    "save_fit",
    "save_parts",
    "save_revision",
    "saved_elsewhere",
    "search",
    "set_archived",
    "set_description",
    "set_favourite",
    "set_model_size",
    "set_own_tags_only",
    "set_part_filaments",
    "set_preferred",
    "set_revision_size",
    "set_tag_lock",
    "set_unit",
    "size_of",
    "split_by_plate",
    "split_part",
    "state_of_new_model",
    "state_of_rows",
    "store_file",
    "stored_file_path",
    "suggest",
    "suggest_first_part_name",
    "suggest_tag",
    "tag_value",
    "take_back_new_model",
    "undo",
    "undo_several",
    "update_model",
    "update_part",
    "update_revision",
    "update_saved_search",
    "update_source",
    "values_changed_by_fit",
    "values_of",
]
