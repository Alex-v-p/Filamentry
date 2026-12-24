"""Tables owned by the alerts module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


class Incident(IdMixin, TimestampMixin, Base):
    """One problem, however often it was seen: one entry in the inbox.

    ``first_observed_at``, ``started_at``, ``last_observed_at`` and a ``resolved_at`` that the
    problem caused are on the clock of whoever observed it (the recording's, for a replay). So is a
    closing by the owner. ``new_since`` and ``handled_at`` are on the server's clock.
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
    # Of the newest finding. For an outage also when Filamentry was off (``unwatched.py``).
    evidence: Mapped[dict[str, Any]]
    # The print, its models and the spool, for the history: kind, id, name and code.
    about: Mapped[list[dict[str, Any]]] = mapped_column(JSONB(none_as_null=True))
    printer_id: Mapped[UUID | None]
    attempt_id: Mapped[UUID | None] = mapped_column(index=True)
    simulated: Mapped[bool]
    first_observed_at: Mapped[datetime]
    # When the newest period began.
    started_at: Mapped[datetime] = mapped_column(index=True)
    last_observed_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    # "problem" (it ended by itself), "owner", "monitoring_paused" or "no_longer_watched"; empty
    # while open.
    closed_by: Mapped[str | None]
    # Empty handled_at is what "new" means: the dot and the number on the bell.
    new_since: Mapped[datetime]
    handled_at: Mapped[datetime | None] = mapped_column(index=True)
    answer: Mapped[str | None]
    # The answer took the dot away, so taking the answer back returns it.
    handled_by_answer: Mapped[bool] = mapped_column(default=False)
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
    # ``muted_until`` is a time of the demo recording, not of the real clock.
    until_on_recording: Mapped[bool] = mapped_column(default=False)


class NotedResult(Base):
    """A print whose result the owner noted, also when no alert said that it ended."""

    __tablename__ = "alerts_noted_results"

    attempt_id: Mapped[UUID] = mapped_column(primary_key=True)
    noted_at: Mapped[datetime]


class PrinterLook(Base):
    """The last look at a printer, good or not."""

    __tablename__ = "alerts_printer_looks"

    printer_id: Mapped[UUID] = mapped_column(primary_key=True)
    # How far a recording was read, on its own clock. Empty for a printer on the real clock, which
    # a demo printer can be too.
    recorded_at: Mapped[datetime | None]
    # On the server's clock, with how long after it the next look was planned.
    looked_at: Mapped[datetime]
    next_look_after_s: Mapped[float]


class FinishReference(Base):
    """The finish of a print that a new one is compared with, so small steps add up."""

    __tablename__ = "alerts_finish_references"

    attempt_id: Mapped[UUID] = mapped_column(primary_key=True)
    finish_at: Mapped[datetime]
