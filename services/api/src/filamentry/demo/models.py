"""Tables owned by the demo module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base

SINGLE_ROW = 1


class DemoStateRow(Base):
    """Whether the demo data is loaded. One row, made at the first load."""

    __tablename__ = "demo_state"
    __table_args__ = (
        CheckConstraint(f"id = {SINGLE_ROW}", name="only_one"),
        CheckConstraint("state IN ('none', 'loading', 'loaded')", name="state_known"),
        CheckConstraint("(state = 'loaded') = (loaded_at IS NOT NULL)", name="loaded_has_a_time"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    state: Mapped[str]
    # While loading: how many sample models are there already, stored apart from the load itself.
    models_done: Mapped[int] = mapped_column(default=0)
    job_id: Mapped[UUID | None]
    # Why the last load failed, in words for the owner. None: it didn't.
    problem: Mapped[str | None] = mapped_column(Text)
    # On the real clock: what was added to a sample after this is the owner's own work.
    loaded_at: Mapped[datetime | None]
    # Since then the recorded printer isn't watched. Empty again once the demo data is loaded.
    removed_at: Mapped[datetime | None]
    # What was different because something of the owner was in the way: a list of sentences.
    differences: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # The tags, collections and saved searches that loading made: ``library.demo_removal.Shared``.
    # They have no mark of their own, because the owner's models can use them too.
    made: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
