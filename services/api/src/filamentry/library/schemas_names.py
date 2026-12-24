"""Bodies of the routes for collections, tags, other names, saved searches and bulk changes."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.errors import Problem
from filamentry.library.contracts import LostFilter
from filamentry.library.plain_text import ListName, Name, TagLabel
from filamentry.library.saved_filters import SavedFilters

ModelIds = Annotated[list[UUID], Field(min_length=1, max_length=500)]
# Each one is applied to every chosen model, so one request stays short.
SeveralIds = Annotated[list[UUID], Field(max_length=50)]
SeveralTags = Annotated[list[TagLabel], Field(max_length=50)]


class Change(BaseModel):
    """What was changed. ``event_id`` is what Undo takes; null when nothing had to change."""

    id: UUID
    event_id: UUID | None
    models: int | None = None  # how many models it changed, archived ones too


class CollectionCreate(BaseModel):
    name: ListName


class CollectionRename(BaseModel):
    version: int
    name: ListName


class TagCreate(BaseModel):
    name: TagLabel


class TagRename(BaseModel):
    version: int
    name: TagLabel


class MergeInto(BaseModel):
    into_id: UUID


class OtherNameCreate(BaseModel):
    model_id: UUID
    name: ListName


class OtherNameRename(BaseModel):
    version: int
    name: ListName


class SavedSearchCreate(BaseModel):
    name: ListName
    filters: SavedFilters


class SavedSearchUpdate(SavedSearchCreate):
    version: int


class SavedSearchOut(BaseModel):
    id: UUID
    name: str
    version: int
    filters: SavedFilters
    # Tags and collections in ``filters`` that were deleted since; the search leaves them out.
    lost_filters: list[LostFilter]


# --- Several models at once ---------------------------------------------------------------------


class BulkTags(BaseModel):
    model_ids: ModelIds
    add: SeveralTags = []
    # Tags from before may be longer than what can be typed now.
    remove: Annotated[list[Name], Field(max_length=50)] = []


class BulkCollections(BaseModel):
    model_ids: ModelIds
    add: SeveralIds = []
    remove: SeveralIds = []


class BulkFavourites(BaseModel):
    model_ids: ModelIds
    favourite: bool


class BulkItemOut(BaseModel):
    id: UUID
    name: str | None  # null for a model that is gone
    state: Literal["done", "refused"]
    problem: Problem | None  # why it was refused


class BulkAnswer(BaseModel):
    """The result per model. What could be done is done, also when other models were refused."""

    items: list[BulkItemOut]
    changed: int  # how many models really changed, 0 when nothing did
    event_id: UUID | None  # what Undo takes; null when no model had to change
