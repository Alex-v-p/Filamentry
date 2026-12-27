"""The table for search by meaning."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import LargeBinary, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin


class MeaningText(IdMixin, CreatedMixin, Base):
    """One text of a model, with its place in the space of one embedding model."""

    __tablename__ = "ai_meaning_texts"
    __table_args__ = (UniqueConstraint("model_id", "field", "text_sha256"),)

    model_id: Mapped[UUID]
    field: Mapped[str]  # contracts.MeaningField
    text: Mapped[str] = mapped_column(Text)
    text_sha256: Mapped[str]
    # None until it was compared. Vectors of another embedding model are never compared with it.
    embedding_model: Mapped[str | None]
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)  # 32-bit floats, little-endian
    compared_at: Mapped[datetime | None]
