"""Additive fields of the upload receipt and the drop actions."""

from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.quick_contracts import QuickResult, QuickWrite
from filamentry.imports.schemas_adding import ImportRowOut


class UploadReceipt(BaseModel):
    stored: bool
    file_id: UUID | None = None
    entry_id: UUID | None = None
    reason: str | None = None


class UploadOut(ImportRowOut, UploadReceipt):
    pass


class FinishDrop(QuickWrite):
    item_ids: list[UUID] = Field(min_length=1)


class UndoDrop(QuickWrite):
    basis: str = Field()


class DropOut(QuickResult):
    saved: int
    refused: int
    pending: int
    review: int
    basis: str
    finished: bool
    undone: bool
