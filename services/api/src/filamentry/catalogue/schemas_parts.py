"""What the pages send and get when the parts of a model are edited."""

from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.core.quantities import UtcInstant
from filamentry.core.text import VisibleName
from filamentry.library.contracts import PartKind
from filamentry.printer.contracts import OwnerResult

PartName = Annotated[VisibleName, Field(max_length=120)]
Needed = Annotated[int, Field(ge=1, le=999)]
Copies = Annotated[int, Field(ge=1, le=99)]


class PartEditIn(BaseModel):
    """One row. ``id`` null: a new part. Its ``version`` is the one that the page was read with."""

    id: UUID | None = None
    version: int | None = None
    # Null only for the one part of a simple model, which goes by the name of the model.
    name: PartName | None = None
    quantity: Needed
    kind: PartKind
    is_removed: bool = False
    # Merged into this part. The number of that row is the one that counts.
    merge_into_id: UUID | None = None


class PartsEditIn(BaseModel):
    """Every part of the model, also those without a change."""

    parts: Annotated[list[PartEditIn], Field(min_length=1, max_length=1000)]


class MergeIn(BaseModel):
    into_part_id: UUID


class PlatePartIn(BaseModel):
    """A part of the model, or with ``revision_id`` a line that is on the plate already. That is how
    a removed part, or a part of another model, stays on it."""

    part_id: UUID | None = None
    revision_id: UUID | None = None
    copies: Copies

    @model_validator(mode="after")
    def _names_one(self) -> Self:
        if (self.part_id is None) == (self.revision_id is None):
            raise ValueError("Name a part or a revision, not both.")

        return self


class PlateContentsSaidIn(BaseModel):
    """Everything that is on the plate."""

    version: int
    dismiss_unassigned: bool = Field(default_factory=bool)
    contents: Annotated[list[PlatePartIn], Field(min_length=1, max_length=200)]


class NamedPieceIn(BaseModel):
    """The revision that was just named for a piece, and how many of it are on the plate."""

    revision_id: UUID
    copies: Copies


class PieceToCountOut(BaseModel):
    revision_id: UUID
    copies: int
    # What to fill in beforehand. Null: empty.
    proposed_good: int | None


class PrintToCountOut(BaseModel):
    """Ask "How many were good?" for this print, and save it as its good pieces."""

    attempt_id: UUID
    version: int
    result: OwnerResult
    ended_at: UtcInstant | None
    pieces: list[PieceToCountOut]


class ContentsSaidOut(BaseModel):
    # For Undo of what is on the plate. Null: it had these contents already.
    event_id: UUID | None = None
    # For Undo of what its prints held (``/printer/undo``). Null: no print was filled in.
    prints_undo_id: UUID | None
    # Newest first.
    to_count: list[PrintToCountOut]
    # Prints that are still "not set": nobody can tell from this what they held.
    still_unknown: list[UUID] = []
