"""The transfer manifest and one durable receipt per member."""

from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base


class Drop(Base):
    __tablename__ = "imports_drops"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    expected_count: Mapped[int | None]
    finished: Mapped[bool] = mapped_column(default=False)
    undone: Mapped[bool] = mapped_column(default=False)


class DropItem(Base):
    __tablename__ = "imports_drop_items"

    drop_id: Mapped[UUID] = mapped_column(ForeignKey("imports_drops.id"), primary_key=True)
    item_id: Mapped[UUID] = mapped_column(primary_key=True)
    request_key: Mapped[str]
    receipt: Mapped[dict[str, Any]] = mapped_column(JSONB)
    file_name: Mapped[str]
    relative_path: Mapped[str | None]
