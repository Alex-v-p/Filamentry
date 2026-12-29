"""A question saved alongside its slot change. Grams are a snapshot for review."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base
from filamentry.core.ids import new_id


class SlotReview(Base):
    __tablename__ = "filament_slot_reviews"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=new_id)
    slot_event_id: Mapped[UUID]
    printer_id: Mapped[UUID] = mapped_column(index=True)
    attempt_id: Mapped[UUID] = mapped_column(index=True)
    settlement_number: Mapped[int]
    from_spool_id: Mapped[UUID]
    to_spool_id: Mapped[UUID]
    channel: Mapped[int | None]
    grams: Mapped[Decimal | None]
    keep_event_id: Mapped[UUID | None]
    move_event_id: Mapped[UUID | None]
