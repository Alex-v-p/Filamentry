"""Tables for changes to the library that AI proposed. A question and its answer are in ``Run``."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, IdMixin, TimestampMixin, VersionMixin


class LibraryChange(IdMixin, VersionMixin, TimestampMixin, Base):
    """A proposed change. Nothing in the library changes before the owner accepts it."""

    __tablename__ = "ai_changes"

    run_id: Mapped[UUID] = mapped_column(ForeignKey("ai_runs.id"), unique=True)
    sort: Mapped[str]  # contracts.ChangeSort
    # The collection that gets or loses models. None for a new one and for a tag.
    collection_id: Mapped[UUID | None]
    # The name of the new collection, or the tag.
    name: Mapped[str | None]
    # The affected models: ID, name, and whether it goes in or out.
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB(none_as_null=True))
    state: Mapped[str]  # contracts.ChangeState
    sample: Mapped[bool]
    # Set while its save is worked on: then nothing may end it.
    save_key: Mapped[str | None]
    # 24 hours after it was made, on the real clock.
    ends_at: Mapped[datetime]
    decided_at: Mapped[datetime | None]
    # What accepting really added, so an undo takes back only that.
    outcome: Mapped[dict[str, Any] | None]


class ChangePanel(Base):
    """A panel that has the change open. Closing the last one ends an undecided change."""

    __tablename__ = "ai_change_panels"

    change_id: Mapped[UUID] = mapped_column(
        ForeignKey("ai_changes.id", ondelete="CASCADE"), primary_key=True
    )
    panel_id: Mapped[UUID] = mapped_column(primary_key=True)  # made by the browser
    opened_at: Mapped[datetime]
