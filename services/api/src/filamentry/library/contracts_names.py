"""Names the owner gives (collections, tags, other names, saved searches) and changes of several.

Other modules import these from ``contracts.py``.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True)
class SavedChange:
    """What a change did. ``event_id`` is its entry in the history, which Undo takes.

    None: it already was so, and nothing was written.
    """

    id: UUID
    event_id: UUID | None = None
    # How many models it changed, archived ones too. None: it is not about models.
    models: int | None = None


@dataclass(frozen=True)
class CollectionInfo:
    id: UUID
    name: str
    version: int
    models: int  # without archived ones
    last_used_at: datetime  # opened, or a model added


class TagAddedBy(StrEnum):
    YOU = "you"
    AI_ACCEPTED = "ai_accepted"  # every use came from a suggestion that was accepted
    AI_AUTOMATIC = "ai_automatic"  # at least one use was added by AI alone, and none by you
    YOU_AND_AI = "you_and_ai"


@dataclass(frozen=True)
class TagInfo:
    id: UUID
    name: str
    version: int
    models: int  # without archived ones
    added_by: TagAddedBy
    is_sample: bool  # a use of it came from the sample AI


@dataclass(frozen=True)
class TagOverview:
    tags: tuple[TagInfo, ...]  # most used first
    suggestions_waiting: int


@dataclass(frozen=True)
class OtherName:
    id: UUID
    model_id: UUID
    model_name: str
    name: str
    version: int


# --- Several models at once ---------------------------------------------------------------------


@dataclass(frozen=True)
class Refusal:
    code: str  # not_found, model_archived, too_many_tags
    detail: str


@dataclass(frozen=True)
class BulkItem:
    """The result for one model. ``name`` is None for a model that is gone."""

    model_id: UUID
    name: str | None
    refusal: Refusal | None = None  # None: done, also when it already was so
    changed: bool = False  # False for a refused model and for one that already was so


@dataclass(frozen=True)
class BulkResult:
    """One entry in the history covers every model that changed; None when none did."""

    items: tuple[BulkItem, ...]
    event_id: UUID | None = None

    @property
    def changed(self) -> int:
        """How many models really changed: what the message counts."""
        return sum(item.changed for item in self.items)


# --- Deleting for good --------------------------------------------------------------------------


@dataclass(frozen=True)
class DeletedFile:
    name: str
    size_bytes: int


@dataclass(frozen=True)
class KeptFile:
    """``used_by`` are other models; empty when something else in the app still uses the file."""

    name: str
    used_by: tuple[str, ...]


@dataclass(frozen=True)
class DeletionPreview:
    model_id: UUID
    model_name: str
    tags: int
    revisions: int
    prints: int  # stay in the history, with the filament they used
    files_deleted: tuple[DeletedFile, ...]
    files_kept: tuple[KeptFile, ...]
    # A watched folder still holds a file, so a later look offers it again.
    is_in_watched_folder: bool


@dataclass(frozen=True)
class LostFilter:
    """A tag or collection that a saved search used and that was deleted since."""

    filter: str  # "tag_ids" or "collection_ids"
    id: UUID
    name: str
