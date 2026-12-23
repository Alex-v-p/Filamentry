"""Tables owned by the alerts module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


class Incident(IdMixin, TimestampMixin, Base):
    """One problem, however often it was seen: one entry in the inbox.

    ``first_observed_at``, ``started_at``, ``last_observed_at`` and a ``resolved_at`` that the
    problem caused are on the clock of whoever observed it (the recording's, for a replay).
    ``new_since``, ``handled_at`` and a closing by the owner are on the server's clock.
    """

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

    incident_key: Mapped[str] = mapped_column(index=True)
    category: Mapped[str]
    severity: Mapped[str]
    title: Mapped[str]
    detail: Mapped[str] = mapped_column(Text)
    # Of the newest finding.
    evidence: Mapped[dict[str, Any]]
    printer_id: Mapped[UUID | None]
    attempt_id: Mapped[UUID | None] = mapped_column(index=True)
    simulated: Mapped[bool]
    first_observed_at: Mapped[datetime]
    # When the newest period began.
    started_at: Mapped[datetime] = mapped_column(index=True)
    last_observed_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    # "problem" (it ended by itself), "owner" or "monitoring_paused"; empty while open.
    closed_by: Mapped[str | None]
    # Empty handled_at is what "new" means: the dot and the number on the bell.
    new_since: Mapped[datetime]
    handled_at: Mapped[datetime | None] = mapped_column(index=True)
    answer: Mapped[str | None]
    # When the owner noted how the print ended; such an alert is never "to look at" again.
    result_noted_at: Mapped[datetime | None]


class Period(IdMixin, Base):
    """One stretch during which the problem was there. A second one means "lost twice"."""

    __tablename__ = "alerts_periods"

    incident_id: Mapped[UUID] = mapped_column(ForeignKey("alerts_incidents.id"), index=True)
    started_at: Mapped[datetime]
    # Empty while the problem is there, or when nobody saw it end.
    ended_at: Mapped[datetime | None]


class Finding(IdMixin, CreatedMixin, Base):
    __tablename__ = "alerts_findings"

    finding_key: Mapped[str] = mapped_column(unique=True)
    incident_id: Mapped[UUID] = mapped_column(ForeignKey("alerts_incidents.id"), index=True)
    detail: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime]
    evidence: Mapped[dict[str, Any]]


class KindChoice(VersionMixin, TimestampMixin, Base):
    """Whether the owner muted a kind. No row means it was never muted."""

    __tablename__ = "alerts_kind_choices"

    kind: Mapped[str] = mapped_column(primary_key=True)
    muted: Mapped[bool]
    # Both empty on a muted kind: until the owner turns it on again.
    muted_until: Mapped[datetime | None]
    until_attempt_id: Mapped[UUID | None]
