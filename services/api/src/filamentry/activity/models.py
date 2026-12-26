"""Tables owned by the activity module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, IdMixin


class ActivityRecord(IdMixin, Base):
    """Append-only: rows are never updated or deleted.

    An undo is a step on the entry it started from (``undo_root_id``), numbered from 1: undone,
    put back, undone again. So an entry is undone when its last step has an odd number.
    """

    __tablename__ = "activity_events"
    __table_args__ = (
        Index("ix_activity_events_occurred_at", "occurred_at", "id"),
        # What was written since a page was loaded, asked every 30 seconds.
        Index("ix_activity_events_recorded_at", "recorded_at"),
        Index("ix_activity_events_target", "target_type", "target_id", "occurred_at"),
        Index("ix_activity_events_correlation_id", "correlation_id"),
        Index("ix_activity_events_corrects_event_id", "corrects_event_id"),
        # "Contains this item" and "has one of these keys".
        Index(
            "ix_activity_events_items",
            "items",
            postgresql_using="gin",
            postgresql_ops={"items": "jsonb_path_ops"},
        ),
        Index("ix_activity_events_ends_undo", "ends_undo", postgresql_using="gin"),
        UniqueConstraint("undo_root_id", "undo_number"),
    )

    occurred_at: Mapped[datetime] = mapped_column(default=utc_now)
    # Always the real clock at the moment of writing: it decides what is newer than a backup.
    recorded_at: Mapped[datetime] = mapped_column(default=utc_now)
    actor_type: Mapped[str]
    actor_name: Mapped[str]
    action: Mapped[str]
    target_type: Mapped[str]
    target_id: Mapped[UUID | None]
    target_label: Mapped[str | None]
    outcome: Mapped[str]
    # The finished text, as typed parts (``contracts.SentencePart``).
    sentence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB(none_as_null=True))
    detail: Mapped[list[dict[str, Any]]] = mapped_column(JSONB(none_as_null=True))
    # The same words without the parts, for search.
    summary: Mapped[str] = mapped_column(Text)
    changes: Mapped[dict[str, Any]]
    source: Mapped[str | None]
    ai: Mapped[dict[str, Any] | None]
    correlation_id: Mapped[str | None]
    corrects_event_id: Mapped[UUID | None]
    dedupe_key: Mapped[str | None] = mapped_column(unique=True)
    facts: Mapped[dict[str, Any]]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB(none_as_null=True))
    sample: Mapped[bool]

    undo_possible: Mapped[bool]
    undo_reason: Mapped[str | None]
    undo_depends_on: Mapped[list[str]]
    ends_undo: Mapped[dict[str, Any]]
    undoes_event_id: Mapped[UUID | None]
    undo_root_id: Mapped[UUID | None]
    undo_number: Mapped[int | None]
