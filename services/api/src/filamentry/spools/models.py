"""Tables owned by the spools module. No other module reads or writes them."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin
from filamentry.spools.contracts import AmountState, SlotKind

# --- Spools -------------------------------------------------------------------------------------


class Spool(IdMixin, TimestampMixin, VersionMixin, Base):
    """One physical spool. Its balance is never stored: it follows from weigh-ins and entries."""

    __tablename__ = "spools_spools"
    __table_args__ = (
        # Two spools in use must be tellable apart; a retired one may have had the same name.
        Index(
            "uq_spools_spools_label_in_use",
            func.lower(text("label")),
            unique=True,
            postgresql_where=text("retired_at IS NULL"),
        ),
        CheckConstraint("price >= 0", name="price_not_negative"),
        CheckConstraint("bought_net_g > 0", name="bought_net_positive"),
    )

    code: Mapped[str] = mapped_column(unique=True)
    label: Mapped[str]
    material: Mapped[str]
    colour_name: Mapped[str | None]
    colour_hex: Mapped[str | None]
    brand: Mapped[str | None]
    finish: Mapped[str | None]
    family: Mapped[str | None]
    notes: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    bought_net_g: Mapped[Decimal | None]
    retired_at: Mapped[datetime | None]
    # Counts changes that matter to a plan. Unlike ``version`` it says nothing about owner edits.
    stock_revision: Mapped[int]
    # Came with the sample data. Only loading it sets this.
    simulated: Mapped[bool]


class CodeCounter(Base):
    """The last number given out per letter. It only goes up, so a code is never reused."""

    __tablename__ = "spools_code_counters"

    letter: Mapped[str] = mapped_column(primary_key=True)
    last_number: Mapped[int]


class SpoolSettings(TimestampMixin, VersionMixin, Base):
    """One row, created at the first change. Until then the defaults apply."""

    __tablename__ = "spools_settings"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    low_stock_g: Mapped[Decimal | None]


# --- Weigh-ins ----------------------------------------------------------------------------------


class Tare(IdMixin, CreatedMixin, Base):
    """One version of the empty-spool weight. The highest number is the current one."""

    __tablename__ = "spools_tares"
    __table_args__ = (
        UniqueConstraint("spool_id", "number"),
        CheckConstraint("tare_g >= 0", name="not_negative"),
    )

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    number: Mapped[int]
    tare_g: Mapped[Decimal]
    reason: Mapped[str | None] = mapped_column(Text)


class WeighIn(IdMixin, CreatedMixin, Base):
    """An anchor of the balance: a scale reading, or an amount the owner stated.

    A scale reading stores the gross weight and the tare version, never the net weight, so a tare
    correction restates it.
    """

    __tablename__ = "spools_weigh_ins"
    __table_args__ = (
        CheckConstraint(
            "(gross_g IS NOT NULL AND tare_id IS NOT NULL AND stated_net_g IS NULL)"
            " OR (gross_g IS NULL AND tare_id IS NULL AND stated_net_g >= 0)",
            name="weighed_or_stated",
        ),
        Index("ix_spools_weigh_ins_latest", "spool_id", "measured_at"),
    )

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    measured_at: Mapped[datetime]
    gross_g: Mapped[Decimal | None]
    tare_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_tares.id"))
    stated_net_g: Mapped[Decimal | None]

    tare: Mapped[Tare | None] = relationship(lazy="joined")

    @property
    def net_g(self) -> Decimal:
        if self.gross_g is not None and self.tare is not None:
            return self.gross_g - self.tare.tare_g

        assert self.stated_net_g is not None  # noqa: S101 - the check constraint guarantees it

        return self.stated_net_g

    @property
    def amount_state(self) -> AmountState:
        return AmountState.ROUGH if self.gross_g is None else AmountState.MEASURED


# --- Slots --------------------------------------------------------------------------------------


class SlotInterval(IdMixin, CreatedMixin, Base):
    """What was in a slot during an interval, as the owner stated it.

    ``spool_id`` null: the slot was empty. No row at all: nobody has said, so it is unknown.
    ``voided_at`` marks a row that a later statement about an earlier time replaced.
    """

    __tablename__ = "spools_slot_intervals"
    __table_args__ = (
        CheckConstraint(
            "(slot_kind = 'feeder') = (channel IS NOT NULL)", name="only_feeders_have_channels"
        ),
        CheckConstraint(
            f"slot_kind <> '{SlotKind.UNKNOWN}' OR spool_id IS NOT NULL",
            name="unknown_slot_holds_a_spool",
        ),
        CheckConstraint("loaded_until > loaded_from", name="ends_after_start"),
        # Several spools can be in "some slot, unknown which", so that kind is left out here.
        ExcludeConstraint(
            ("printer_id", "="),
            ("slot_kind", "="),
            (text("coalesce(channel, 0)"), "="),
            (text("tstzrange(loaded_from, loaded_until)"), "&&"),
            name="ex_spools_slot_intervals_one_content",
            using="gist",
            where=text("voided_at IS NULL AND slot_kind <> 'unknown'"),
        ),
        ExcludeConstraint(
            ("spool_id", "="),
            (text("tstzrange(loaded_from, loaded_until)"), "&&"),
            name="ex_spools_slot_intervals_one_place",
            using="gist",
            where=text("voided_at IS NULL AND spool_id IS NOT NULL"),
        ),
    )

    printer_id: Mapped[UUID]
    slot_kind: Mapped[str]
    channel: Mapped[int | None]
    spool_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_spools.id"))
    loaded_from: Mapped[datetime]
    loaded_until: Mapped[datetime | None]
    voided_at: Mapped[datetime | None]


# --- Attempts, reservations and settlements -----------------------------------------------------


class AttemptUsage(TimestampMixin, Base):
    """This module's own copy of what it needs to know about an attempt.

    The times are those of the first settlement: a correction keeps the original effective time.
    """

    __tablename__ = "spools_attempts"

    attempt_id: Mapped[UUID] = mapped_column(primary_key=True)
    planned_run_id: Mapped[UUID | None] = mapped_column(unique=True)
    simulated: Mapped[bool]
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    # When the usage took effect: the latest moment at which the print can have ended.
    effective_at: Mapped[datetime | None]
    # The settlement that counts; 0 while the usage is not confirmed.
    settlement_number: Mapped[int]


class ReservationRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "spools_reservations"
    __table_args__ = (
        Index(
            "uq_spools_reservations_active",
            "planned_run_id",
            "spool_id",
            "channel",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("state IN ('held', 'awaiting_settlement')"),
        ),
        CheckConstraint("reserved_g > 0 AND estimate_g >= 0", name="amounts_valid"),
    )

    planned_run_id: Mapped[UUID] = mapped_column(index=True)
    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"), index=True)
    channel: Mapped[int | None]
    reserved_g: Mapped[Decimal]
    estimate_g: Mapped[Decimal]
    estimate_provenance: Mapped[str]
    label: Mapped[str]
    state: Mapped[str]
    # Known once the run ended; used to see whether a weigh-in already contains its usage.
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    ended_by: Mapped[datetime | None]
    # The attempt whose settlement closed it, so undoing a wrong link can restore it.
    closed_by_attempt_id: Mapped[UUID | None]
    # From then on its filament could be promised to other runs.
    closed_at: Mapped[datetime | None]


class SettlementRow(IdMixin, CreatedMixin, Base):
    __tablename__ = "spools_settlements"
    __table_args__ = (UniqueConstraint("attempt_id", "number"),)

    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("spools_attempts.attempt_id"))
    number: Mapped[int]


class SettlementLine(IdMixin, CreatedMixin, Base):
    """Usage of one spool on one channel. Lines that no correction replaced are the current ones."""

    __tablename__ = "spools_settlement_lines"
    __table_args__ = (
        Index(
            "uq_spools_settlement_lines_active",
            "attempt_id",
            "spool_id",
            "channel",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("superseded_by_id IS NULL"),
        ),
        CheckConstraint("grams >= 0", name="grams_not_negative"),
    )

    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("spools_attempts.attempt_id"))
    settlement_id: Mapped[UUID] = mapped_column(ForeignKey("spools_settlements.id"), index=True)
    superseded_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_settlements.id"))
    spool_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_spools.id"), index=True)
    channel: Mapped[int | None]
    grams: Mapped[Decimal | None]
    provenance: Mapped[str]
    after_weigh_in_g: Mapped[Decimal | None]


class LedgerEntry(IdMixin, CreatedMixin, Base):
    """One change of a spool's amount. Append-only: a correction adds a compensating entry.

    ``occurred_at`` is when the change took effect and decides whether a weigh-in already contains
    it; ``created_at`` is when it was recorded.
    """

    __tablename__ = "spools_ledger_entries"
    __table_args__ = (Index("ix_spools_ledger_entries_effect", "spool_id", "occurred_at"),)

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    kind: Mapped[str]
    grams: Mapped[Decimal]  # negative: filament left the spool
    occurred_at: Mapped[datetime]
    provenance: Mapped[str]
    reason: Mapped[str | None] = mapped_column(Text)
    settlement_line_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("spools_settlement_lines.id"), index=True
    )
    # Unique: an entry can be compensated only once.
    reverses_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("spools_ledger_entries.id"), unique=True
    )
