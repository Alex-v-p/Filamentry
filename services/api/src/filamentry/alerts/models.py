"""Tables owned by the alerts module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin


class Incident(IdMixin, TimestampMixin, Base):
    __tablename__ = "alerts_incidents"
    __table_args__ = (
        # One open incident per key. A key can come back later as a new incident.
        Index(
            "uq_alerts_incidents_open_key",
            "incident_key",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )

    incident_key: Mapped[str]
    category: Mapped[str]
    severity: Mapped[str]
    title: Mapped[str]
    detail: Mapped[str] = mapped_column(Text)
    printer_id: Mapped[UUID | None]
    attempt_id: Mapped[UUID | None] = mapped_column(index=True)
    simulated: Mapped[bool]
    first_observed_at: Mapped[datetime]
    last_observed_at: Mapped[datetime] = mapped_column(index=True)
    resolved_at: Mapped[datetime | None]


class Finding(IdMixin, CreatedMixin, Base):
    __tablename__ = "alerts_findings"

    finding_key: Mapped[str] = mapped_column(unique=True)
    incident_id: Mapped[UUID] = mapped_column(ForeignKey("alerts_incidents.id"), index=True)
    detail: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime]
    evidence: Mapped[dict[str, Any]]
