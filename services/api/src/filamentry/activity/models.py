"""Tables owned by the activity module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.clock import utc_now
from filamentry.core.database import Base, IdMixin


class ActivityRecord(IdMixin, Base):
    """Append-only: rows are never updated or deleted."""

    __tablename__ = "activity_events"
    __table_args__ = (
        Index("ix_activity_events_occurred_at", "occurred_at", "id"),
        Index("ix_activity_events_target", "target_type", "target_id", "occurred_at"),
        Index("ix_activity_events_correlation_id", "correlation_id"),
    )

    occurred_at: Mapped[datetime] = mapped_column(default=utc_now)
    actor_type: Mapped[str]
    actor_name: Mapped[str]
    action: Mapped[str]
    target_type: Mapped[str]
    target_id: Mapped[UUID | None]
    target_label: Mapped[str | None]
    outcome: Mapped[str]
    summary: Mapped[str] = mapped_column(Text)
    changes: Mapped[dict[str, Any]]
    source: Mapped[str | None]
    ai: Mapped[dict[str, Any] | None]
    correlation_id: Mapped[str | None]
    corrects_event_id: Mapped[UUID | None]
    dedupe_key: Mapped[str | None] = mapped_column(unique=True)
