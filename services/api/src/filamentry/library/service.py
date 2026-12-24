"""Public functions of the library module. Other modules call these, never the tables.

The work lives in the files of this module; this is the one door to it.
"""

from filamentry.library.bulk import bulk_collections, bulk_tags
from filamentry.library.catalogue import (
    ModelDetails,
    added_model_item,
    create_model,
    is_empty,
    mark_opened,
    record_model_added,
    set_archived,
    set_description,
    set_favourite,
    update_model,
)
from filamentry.library.context import model_context
from filamentry.library.file_moves import move_file_to_model, move_file_to_revision
from filamentry.library.files import (
    attach_file,
    hold_file,
    mark_file_missing,
    record_derivative,
    record_geometry,
    record_parse_problem,
    store_file,
    stored_file_path,
)
from filamentry.library.part_moves import merge_parts, split_part
from filamentry.library.parts import (
    add_part,
    parts_of,
    rename_part,
    reorder_parts,
    suggest_first_part_name,
    update_part,
)
from filamentry.library.prints import (
    lock_models_of_prints,
    record_imported_print,
    record_prints,
)
from filamentry.library.records import recorded_as_demo
from filamentry.library.revisions import (
    add_older_revision,
    add_revision,
    record_fit,
    revision_refs,
    set_preferred,
    update_revision,
    values_changed_by_fit,
)
from filamentry.library.search import search
from filamentry.library.sources import (
    ModelMatch,
    add_source,
    find_source,
    link_only_matches,
    remove_source,
    saved_elsewhere,
    update_source,
)
from filamentry.library.tag_suggestions import (
    DecidedSuggestion,
    SuggestionOutcome,
    close_suggestion,
    decide_tag,
    decided_suggestions,
    is_as_accepted,
    suggest_tag,
)
from filamentry.library.tags import add_tag, is_same_tag, remove_tag, set_tag_lock
from filamentry.library.undo_values import description_value, revision_unused, tag_value

__all__ = [
    "DecidedSuggestion",
    "ModelDetails",
    "ModelMatch",
    "SuggestionOutcome",
    "add_older_revision",
    "add_part",
    "add_revision",
    "add_source",
    "add_tag",
    "added_model_item",
    "attach_file",
    "bulk_collections",
    "bulk_tags",
    "close_suggestion",
    "create_model",
    "decide_tag",
    "decided_suggestions",
    "description_value",
    "find_source",
    "hold_file",
    "is_as_accepted",
    "is_empty",
    "is_same_tag",
    "link_only_matches",
    "lock_models_of_prints",
    "mark_file_missing",
    "mark_opened",
    "merge_parts",
    "model_context",
    "move_file_to_model",
    "move_file_to_revision",
    "parts_of",
    "record_derivative",
    "record_fit",
    "record_geometry",
    "record_imported_print",
    "record_model_added",
    "record_parse_problem",
    "record_prints",
    "recorded_as_demo",
    "remove_source",
    "remove_tag",
    "rename_part",
    "reorder_parts",
    "revision_refs",
    "revision_unused",
    "saved_elsewhere",
    "search",
    "set_archived",
    "set_description",
    "set_favourite",
    "set_preferred",
    "set_tag_lock",
    "split_part",
    "store_file",
    "stored_file_path",
    "suggest_first_part_name",
    "suggest_tag",
    "tag_value",
    "update_model",
    "update_part",
    "update_revision",
    "update_source",
    "values_changed_by_fit",
]
