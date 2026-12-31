"""Tables owned by the spools module. No other module reads or writes them."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, object_session, relationship

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin
from filamentry.spools.administration import DEFAULT_WEIGHT_OLD_AFTER_DAYS
from filamentry.spools.contracts import AmountState, SlotKind, SlotStart
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.inputs import less_empty_spool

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
    material: Mapped[str | None]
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
    lot: Mapped[str | None]
    # When a print window with its label was last opened. Null: never printed.
    label_printed_at: Mapped[datetime | None]


class CodeCounter(Base):
    """The last number given out per letter. It only goes up, so a code is never reused."""

    __tablename__ = "spools_code_counters"

    letter: Mapped[str] = mapped_column(primary_key=True)
    last_number: Mapped[int]


class SpoolSettings(TimestampMixin, VersionMixin, Base):
    """One row, created at the first change. Until then the defaults apply."""

    __tablename__ = "spools_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("weight_old_after_days BETWEEN 1 AND 365", name="old_after_a_year_at_most"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    low_stock_g: Mapped[Decimal | None]
    weight_old_after_days: Mapped[int] = mapped_column(default=DEFAULT_WEIGHT_OLD_AFTER_DAYS)


# --- Weigh-ins ----------------------------------------------------------------------------------


class Tare(IdMixin, CreatedMixin, Base):
    """One version of the empty-spool weight. The highest number not undone is the current one."""

    __tablename__ = "spools_tares"
    __table_args__ = (
        UniqueConstraint("spool_id", "number"),
        CheckConstraint("tare_g >= 0", name="not_negative"),
    )

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    number: Mapped[int]
    tare_g: Mapped[Decimal]
    reason: Mapped[str | None] = mapped_column(Text)
    # Copied from a similar spool, until the owner confirms it.
    is_guess: Mapped[bool] = mapped_column(default=False)
    copied_from_label: Mapped[str | None]
    undone_at: Mapped[datetime | None]


class WeighIn(IdMixin, CreatedMixin, Base):
    """An absolute amount: a scale reading, or grams the owner typed.

    The last one that counts is the anchor of the balance. A scale reading stores the gross weight
    and the tare version, never the net weight, so a tare correction restates it. It doesn't count
    without a tare, while ``not_counted`` says why, or once it is undone.
    """

    __tablename__ = "spools_weigh_ins"
    __table_args__ = (
        CheckConstraint(
            "(gross_g IS NOT NULL AND stated_net_g IS NULL)"
            " OR (gross_g IS NULL AND tare_id IS NULL AND stated_net_g >= 0)",
            name="weighed_or_stated",
        ),
        CheckConstraint(
            "relation IS NULL OR during_attempt_id IS NOT NULL", name="relation_names_the_print"
        ),
        Index("ix_spools_weigh_ins_latest", "spool_id", "place_at"),
    )

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    # The time to show: when it was weighed, always on the real clock for what the owner did.
    measured_at: Mapped[datetime]
    # Its place in the history, which decides what it already contains. The same as ``measured_at``,
    # except "before the print started" and on a sample spool, which goes by the recording's clock.
    place_at: Mapped[datetime]
    gross_g: Mapped[Decimal | None]
    tare_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_tares.id"))
    stated_net_g: Mapped[Decimal | None]
    # "The number was wrong", in place of a first or rough amount.
    corrects_amount: Mapped[bool] = mapped_column(default=False)
    note: Mapped[str | None] = mapped_column(Text)

    # The print that used the spool, and the owner's answer (``WeighedWhen``).
    during_attempt_id: Mapped[UUID | None]
    relation: Mapped[str | None]
    # ``NotCountedReason.ORDER_UNKNOWN``. A missing tare isn't stored: it follows from the row.
    not_counted: Mapped[str | None]
    undone_at: Mapped[datetime | None]

    tare: Mapped[Tare | None] = relationship(lazy="joined")

    @property
    def net_g(self) -> Decimal | None:
        """None: weighed without a known empty weight."""
        if self.gross_g is None:
            return self.stated_net_g

        if self.tare is None or self.below_tare:
            return None

        return less_empty_spool(self.gross_g, self.tare.tare_g)

    @property
    def below_tare(self) -> bool:
        return (
            self.gross_g is not None and self.tare is not None and self.gross_g < self.tare.tare_g
        )

    @property
    def amount_state(self) -> AmountState:
        """Of the reading alone; what happened since can make it another state."""
        return AmountState.ROUGH if self.is_rough else AmountState.MEASURED

    @property
    def is_rough(self) -> bool:
        return self.gross_g is None or (self.tare is not None and self.tare.is_guess)

    @property
    def why_not_counted(self) -> NotCountedReason | None:
        if self.undone_at is not None:
            return NotCountedReason.UNDONE
        if self.not_counted is not None:
            return NotCountedReason(self.not_counted)

        if self.below_tare:
            return NotCountedReason.BELOW_EMPTY_WEIGHT

        return NotCountedReason.EMPTY_WEIGHT_UNKNOWN if self.net_g is None else None


# --- Slots --------------------------------------------------------------------------------------


class SlotInterval(IdMixin, CreatedMixin, Base):
    """What was in a slot during an interval, as the owner stated it.

    ``spool_id`` null: the slot was empty. No row at all: nobody has said, so it is unknown.
    ``voided_at`` marks a row that a later statement about an earlier time replaced.
    ``start_given`` is how the owner gave ``loaded_from`` (``SlotStart``). Null: not recorded, which
    counts as no time given. ``came_back_from``: from then on the undo of a change gave this content
    back (D4, "a change of its slot is undone afterwards"). It always lies before ``loaded_until``.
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

    # The set of slots: ``contracts.OWN_SLOTS``, or the printer of the recorded demo. So it is in
    # every table here.
    printer_id: Mapped[UUID]
    slot_kind: Mapped[str]
    channel: Mapped[int | None]
    spool_id: Mapped[UUID | None] = mapped_column(ForeignKey("spools_spools.id"))
    loaded_from: Mapped[datetime]
    loaded_until: Mapped[datetime | None]
    # The recorded boundary for a clear whose physical time the owner did not know.
    # Matching the instant lets Undo restore an earlier boundary without losing the flag.
    uncertain_end: Mapped[datetime | None]
    voided_at: Mapped[datetime | None]
    start_given: Mapped[str | None]
    came_back_from: Mapped[datetime | None]

    def end_at(self, until: datetime | None) -> None:
        """Another end, and not because of an undo. What came back stays marked as long as the
        content lasts beyond that moment."""
        self.loaded_until = until

        if until is not None and self.came_back_from is not None and until <= self.came_back_from:
            self.came_back_from = None

    def give_back(self, until: datetime | None) -> None:
        """The end that an undo gives. When it is later, the content is back from the old end on."""
        old_end = self.loaded_until
        is_later = old_end is not None and (until is None or until > old_end)
        self.end_at(until)

        if is_later:
            self._mark_from(old_end)

    def give_back_whole(self) -> None:
        """An undo lets this row count again."""
        self.voided_at = None
        self._mark_from(self.loaded_from)

    def _mark_from(self, moment: datetime | None) -> None:
        known = [one for one in (moment, self.came_back_from) if one is not None]
        self.came_back_from = min(known, default=None)

    @property
    def since_unknown(self) -> bool:
        return self.start_given == SlotStart.UNKNOWN

    @property
    def has_entered_start(self) -> bool:
        """Whether the owner said when it went in. Otherwise it can have been there earlier."""
        return self.start_given == SlotStart.ENTERED


class SlotColour(CreatedMixin, Base):
    """The owner's answer that a slot holds this spool although the printer reported a colour."""

    __tablename__ = "spools_slot_colour_answers"

    # The place as text (``feeder:2``), because a channel can be null.
    printer_id: Mapped[UUID] = mapped_column(primary_key=True)
    place: Mapped[str] = mapped_column(primary_key=True)
    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    reported_colour: Mapped[str]


# --- Attempts, reservations and settlements -----------------------------------------------------


class AttemptUsage(TimestampMixin, Base):
    """This module's own copy of what it needs to know about an attempt.

    ``reported_*`` and what follows are what ``report_print`` told last. ``started_at`` to
    ``effective_at`` are the times of the first settlement: a correction keeps them, and only after
    a void the next settlement gives them again.
    """

    __tablename__ = "spools_attempts"

    attempt_id: Mapped[UUID] = mapped_column(primary_key=True)
    planned_run_id: Mapped[UUID | None] = mapped_column(unique=True)
    simulated: Mapped[bool]
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    # When the usage took effect: the latest moment at which the print can have ended.
    effective_at: Mapped[datetime | None]
    # The newest settlement; 0 while the usage was never confirmed.
    settlement_number: Mapped[int]
    # The newest settlement took everything back, so nothing is confirmed.
    is_voided: Mapped[bool] = mapped_column(default=False)

    label: Mapped[str | None]
    printer_id: Mapped[UUID | None]
    reported_started_at: Mapped[datetime | None]
    reported_ended_after: Mapped[datetime | None]
    # Null: it runs, or nobody knows that it ended.
    reported_ended_by: Mapped[datetime | None]
    running_seen_at: Mapped[datetime | None]
    # The earliest ``running_seen_at`` that was told: from when it was certainly there while its
    # start is unknown.
    first_seen_at: Mapped[datetime | None]
    result: Mapped[str | None]
    # The other records of this print, as text (``PrintReport.merged_ids``).
    merged_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Those of them that are only a later part of it (``PrintReport.later_part_ids``).
    later_part_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # The ``PrintUse``s. Null: this print was never reported.
    uses: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    is_removed: Mapped[bool] = mapped_column(default=False)
    same_print_open: Mapped[bool] = mapped_column(default=False)

    @property
    def is_settled(self) -> bool:
        """The owner confirmed its usage, though maybe not all of it."""
        return self.settlement_number > 0 and not self.is_voided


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
    waste_missing: Mapped[bool] = mapped_column(default=False)
    simulated: Mapped[bool] = mapped_column(default=False)
    label: Mapped[str]
    state: Mapped[str]
    # Known once the run ended; used to see whether a weigh-in already contains its usage.
    started_at: Mapped[datetime | None]
    ended_after: Mapped[datetime | None]
    ended_by: Mapped[datetime | None]
    # The attempt whose settlement closed it, so undoing a wrong link can restore it. Stays when
    # that settlement is taken back: its filament was free in between, so it may be promised.
    closed_by_attempt_id: Mapped[UUID | None]
    # The print that was no longer this run while nobody would print the run again, so that it came
    # free. Linking that print to it again, as an undo does, holds it again when it still fits.
    given_up_by_attempt_id: Mapped[UUID | None]
    # From then on its filament could be promised to other runs.
    closed_at: Mapped[datetime | None]


class SettlementRow(IdMixin, CreatedMixin, Base):
    __tablename__ = "spools_settlements"
    __table_args__ = (UniqueConstraint("attempt_id", "number"),)

    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("spools_attempts.attempt_id"))
    number: Mapped[int]
    # Set when it took the usage back (``VoidReason``); it has no lines then.
    void_reason: Mapped[str | None]
    # The times of the print that its lines were booked with. A later booking can have others.
    started_at: Mapped[datetime | None]
    effective_at: Mapped[datetime | None]
    # The spools of every form that the owner saved with it (``forms_shown``). Empty: the app booked
    # it, for a slot change or an undo.
    forms_shown: Mapped[list[list[dict[str, Any]]]] = mapped_column(JSONB, default=list)
    # Lines opened when it was booked again, and the IDs of lines added by slot history
    # (``reopened_prints`` and ``forms_shown``).
    opened_lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)


class RepeatedConfirmation(IdMixin, CreatedMixin, Base):
    """The same usage was confirmed again. It changed nothing; the spool's history lists it."""

    __tablename__ = "spools_repeated_confirmations"

    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("spools_attempts.attempt_id"), index=True)
    settlement_number: Mapped[int]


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
            postgresql_where=text("superseded_by_id IS NULL AND spool_id IS NOT NULL"),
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
    part_after_unknown: Mapped[bool] = mapped_column(default=False)
    # When the spool joined the print: its start, or the swap. Null: unknown.
    began_at: Mapped[datetime | None]
    # The weighing during the print that ``after_weigh_in_g`` is about: its place.
    split_at: Mapped[datetime | None]
    waste_missing: Mapped[bool] = mapped_column(default=False)
    # What the print started with, for "Slicer and real use". Never replaced.
    estimate_g: Mapped[Decimal | None]
    estimate_was_current: Mapped[bool | None]

    booking: Mapped[SettlementRow] = relationship(foreign_keys=[settlement_id], viewonly=True)

    @property
    def weigh_in_id(self) -> UUID | None:
        if self.booking and (self.part_after_unknown or self.after_weigh_in_g is not None):
            for fact in self.booking.opened_lines or ():
                if fact.get("answered_line_id") == str(self.id):
                    return UUID(fact["weigh_in_id"])
            # Before IDs, a numeric split recorded its exact ledger boundary.
            # Only a single matching reading can identify it, even after Undo.
            if self.split_at is not None and (session := object_session(self)):
                ids = session.scalars(
                    select(WeighIn.id).where(
                        WeighIn.spool_id == self.spool_id,
                        WeighIn.place_at == self.split_at,
                        WeighIn.created_at <= self.created_at,
                    )
                ).all()
                if len(ids) == 1:
                    return ids[0]
        return None

    @property
    def counted_at_log(self) -> bool:
        # A debit ordered at logging is evidence, even on a pre-identity row.
        return bool(
            self.booking
            and self.booking.started_at is None
            and self.began_at is not None
            and self.began_at == self.booking.effective_at
            and self.after_weigh_in_g is None
            and not self.part_after_unknown
        )

    @property
    def line_id(self) -> UUID:
        """A correction keeps the originating ID in the booking's existing line facts."""
        # A proposed line can be moved before it has a booking or a correction history.
        if self.booking is None or not self.booking.opened_lines:
            return self.id

        for fact in self.booking.opened_lines:
            if fact.get("replacement_id") == str(self.id):
                return UUID(fact["line_id"])

        return self.id


class LedgerEntry(IdMixin, CreatedMixin, Base):
    """One change of a spool's amount. Append-only: a correction adds a compensating entry.

    ``occurred_at`` is when the change took effect and decides whether a weigh-in already contains
    it; ``created_at`` is when it was recorded. The filament of a print left the spool between
    ``began_at`` and ``occurred_at``. A weigh-in may fall in between, now or after an undo, so what
    comes off is worked out at every read. Changes by hand have no ``began_at``.
    """

    __tablename__ = "spools_ledger_entries"
    __table_args__ = (Index("ix_spools_ledger_entries_effect", "spool_id", "occurred_at"),)

    spool_id: Mapped[UUID] = mapped_column(ForeignKey("spools_spools.id"))
    kind: Mapped[str]
    grams: Mapped[Decimal]  # negative: filament left the spool
    began_at: Mapped[datetime | None]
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
