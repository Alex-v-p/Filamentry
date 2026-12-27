"""Public functions of the catalogue. Nobody calls them, except its routes and later the AI.

This module joins what the others know for the screens of the library. It has no tables, and a rule
about a plate, a spool or a print belongs to the module that owns it.
"""

from filamentry.catalogue.browsing import choices, contents, list_models
from filamentry.catalogue.previews import preview, thumbnail
from filamentry.catalogue.removal import (
    archive,
    delete_model,
    deletion_of,
    take_back_file,
    undo,
    undo_several,
)
from filamentry.catalogue.rows import check_again, fits, grams
from filamentry.catalogue.spools_on_hand import loaded_spools, suggest
from filamentry.catalogue.tile_facts import facts

__all__ = [
    "archive",
    "check_again",
    "choices",
    "contents",
    "delete_model",
    "deletion_of",
    "facts",
    "fits",
    "grams",
    "list_models",
    "loaded_spools",
    "preview",
    "suggest",
    "take_back_file",
    "thumbnail",
    "undo",
    "undo_several",
]
