"""What other modules may know about filament on hand."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.core.quick_contracts import ResultPatch
from filamentry.core.signals import Provenance


class AmountState(StrEnum):
    """How the remaining amount is known, worst first (D4, "States of an amount").

    The same values as ``free_filament_types.AmountCertainty``. ``unknown`` spools stay out of
    plans and are named.
    """

    UNKNOWN = "unknown"
    PROBABLY_EMPTY = "probably_empty"
    AT_MOST = "at_most"
    ROUGH = "rough"  # typed in by the owner, or weighed with a guessed empty weight
    OLD_READING = "old_reading"
    ESTIMATED = "estimated"  # slicer estimates came off since the last weighing
    MEASURED = "measured"


@dataclass(frozen=True)
class SpoolStock:
    """One physical spool.

    ``net_g`` is the book balance: the last absolute amount plus everything that changed after it.
    It can be below 0 ("probably empty, weigh this spool") and is then never clamped.
    ``available_g`` is what a new plate may use, by the one rule in ``free_filament``: 0 while a
    print holds the spool whole, None while the amount is unknown. It is not always
    ``net_g - reserved_g``.
    """

    spool_id: UUID
    label: str
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    brand: str | None
    finish: str | None
    amount_state: AmountState
    net_g: Decimal | None
    reserved_g: Decimal
    available_g: Decimal | None
    measured_at: datetime | None
    # Grams deducted from estimates since the last weigh-in: the uncertain part of the balance.
    estimated_since_g: Decimal
    # Goes up with every change a plan depends on. Pass the revisions that a preview was based on
    # to ``replace_reservations`` and it refuses when the stock has changed since.
    stock_revision: int = 0
    code: str | None = None  # short code on the spool's label, such as "B-07"
    family: str | None = None
    retired: bool = False
    # A sample spool, which came with the demo data. Demo prints use only these.
    simulated: bool = False
    # "At most": a part of what a print used may still have to come off ``net_g``.
    is_upper_bound: bool = False
    # A print since the last weighing uses or used an estimate that leaves out colour-change waste,
    # so callers say "Probably enough" (D2, criterion 74).
    prints_miss_waste: bool = False

    @property
    def remaining_g(self) -> Decimal | None:
        """Physical amount. The signed balance stays available for reconciliation."""
        if self.net_g is None or self.is_upper_bound:
            return None

        return max(self.net_g, Decimal(0))

    @property
    def discrepancy_g(self) -> Decimal | None:
        return None if self.net_g is None else max(-self.net_g, Decimal(0))


@dataclass(frozen=True)
class DemoSpool:
    """Marks a spool as sample data, with its fixed code and the moment on the demo's clock."""

    code: str
    added_at: datetime
    # The same each time the demo data is loaded, so that the history finds it again.
    spool_id: UUID | None = None


class ReservationState(StrEnum):
    """``held -> awaiting_settlement -> consumed | released``, or ``held -> released``.

    A run that ended keeps its full reservation until the owner confirms the usage, so filament
    that may be gone is never shown as free. What-if plans hold nothing.
    """

    HELD = "held"
    AWAITING_SETTLEMENT = "awaiting_settlement"
    CONSUMED = "consumed"
    RELEASED = "released"


@dataclass(frozen=True)
class ReservationLine:
    """One planned run, one spool, one channel.

    ``reserved_g`` includes the safety margin. ``estimate_g`` does not: it feeds the expected
    leftover and the suggested usage after the print.
    """

    planned_run_id: UUID
    spool_id: UUID
    channel: int | None
    reserved_g: Decimal
    estimate_g: Decimal
    estimate_provenance: Provenance
    label: str  # what the owner sees, for example "Plate 06 · Front hood and grille"
    simulated: bool = False  # a sample plate, which only takes sample spools
    waste_missing: bool = False  # the estimate probably leaves out colour-change waste


class SlotKind(StrEnum):
    """An external spool holder and an unknown slot are different facts."""

    FEEDER = "feeder"
    EXTERNAL = "external"
    UNKNOWN = "unknown"


class SlotStart(StrEnum):
    """What the owner answered to "Since when". Only ``entered`` says when the spool went in; the
    others count from the moment of saving."""

    JUST_NOW = "just_now"
    UNKNOWN = "unknown"
    ENTERED = "entered"


@dataclass(frozen=True)
class SlotAssignment:
    """Which spool was loaded where, and when. ``spool_id`` None means the slot was empty."""

    id: UUID
    printer_id: UUID
    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID | None
    loaded_from: datetime
    loaded_until: datetime | None
    # The owner didn't know since when: ``loaded_from`` is the moment of saving.
    since_unknown: bool = False


@dataclass(frozen=True)
class Reservation:
    line: ReservationLine
    state: ReservationState


@dataclass(frozen=True)
class AttemptTimes:
    """When an attempt ran. After a telemetry gap the end is a range, never a guess."""

    started_at: datetime | None
    ended_after: datetime | None
    ended_by: datetime | None


@dataclass(frozen=True)
class UsageLine:
    """Filament one attempt took from one spool.

    ``grams`` None: the amount is unknown, so new plates can't use the spool until it is entered
    or the spool is weighed after the print. ``spool_id`` None: the spool is unknown; the grams are
    kept as history, and every spool that it may be is held until a correction names it. 0 g on an
    unknown spool says that there was no other spool.

    A spool weighed during the print needs one of the two answers to "do you know what came off
    after that?" (D6, "Weighed during the print"): ``after_weigh_in_g``, or ``part_after_unknown``
    for "I don't know". ``after_weigh_in_g`` may stand without ``grams``: 0 says that the print was
    done by then, more is a total of "at least" that much.

    Both together, without ``grams``, is what moving usage can leave (H33.7): at least
    ``after_weigh_in_g`` in all, and nobody knows how it lies around a weighing.
    """

    spool_id: UUID | None
    channel: int | None
    grams: Decimal | None
    provenance: Provenance
    # Only when a weigh-in fell during the print: how much was used after that weigh-in.
    after_weigh_in_g: Decimal | None = None
    part_after_unknown: bool = False
    # Kept beside the line, for "Slicer and real use" (D5). Not part of what is a repeat, and a
    # correction keeps the first values for the same colour: a later estimate never replaces them.
    waste_missing: bool = field(default=False, compare=False)
    estimate_g: Decimal | None = field(default=None, compare=False)  # when the print started
    estimate_was_current: bool | None = field(default=None, compare=False)
    # The slot history alone added this line. Kept in the settlement's line facts.
    from_slot_history: bool = field(default=False, compare=False)
    from_slot_uncertainty: bool = field(default=False, compare=False)
    # The first booking's ID. Corrections keep it while appending new accounting rows.
    line_id: UUID | None = field(default=None, compare=False)
    weigh_in_id: UUID | None = field(default=None, compare=False)
    counted_at_log: bool = field(default=False, compare=False)
    # A moved holder line has no feeder number, but its source is known.
    from_holder: bool = field(default=False, compare=False)

    @property
    def is_at_least(self) -> bool:
        return self.grams is None and bool(self.after_weigh_in_g) and self.part_after_unknown


@dataclass(frozen=True)
class PrintChanges:
    """What the caller changed about the print in the same act, for the one history entry of both.

    A confirmation with grams, counts and an outcome is one act, so it has one entry: that of the
    settlement. It is only written when ``SettlementResult.changed`` is True. Otherwise the usage
    was already confirmed, and the caller records its own changes itself.

    ``called`` is what was printed: ``t"{model}, revision b"``. ``result`` stands before the grams:
    "Printed, fits." ``changes`` and ``facts`` are those of ``ActivityEvent`` and are added to the
    ones of the settlement (``settlement_number``, ``used``, ``net_g``; ``settlement_number``,
    ``complete``, ``simulated``); the same name twice is refused. ``items`` are the other things it
    belongs to: the model, the plate.

    Everything the caller changed must be in ``result`` or ``changes``: with either of them the
    history offers no undo, because spools can only take back the grams.

    ``ends_undo`` is that of ``ActivityEvent``: the caller's values that this gives a new value, so
    that older entries about them can't be undone any more. Spools adds the usage itself.
    """

    called: Wording | None = None
    result: Wording | None = None
    changes: Mapping[str, Any] = field(default_factory=dict)
    facts: Mapping[str, Any] = field(default_factory=dict)
    items: tuple[LinkedItem, ...] = ()
    ends_undo: Mapping[str, str] = field(default_factory=dict)


# The fact that says which settlement an entry is about, so that a correction finds it.
SETTLEMENT_NUMBER_FACT = "settlement_number"

# The prints of which a slot change opened or closed a line, so that an undo reads them again.
PRINTS_WITH_OTHER_LINES_FACT = "prints_with_other_lines"


@dataclass(frozen=True)
class ShownSpool:
    """A spool that the result form asked about. ``spool_id`` None: "Unknown spool". ``slot_kind``
    None: only the number of the slot was known.

    ``is_answered``: it was saved with grams, 0 included. "Don't know yet" is no answer. An unknown
    spool is answered too by saying which one it was."""

    spool_id: UUID | None
    slot_kind: SlotKind | None
    channel: int | None
    is_answered: bool = False
    # The owner submitted this spool with "Don't know yet", even if the amount didn't change.
    named_without_grams: bool = False


@dataclass(frozen=True)
class SpoolToSpool:
    """``channel``: only the line of this slot. None: every line of the spool.

    ``named_in``: only the line without a slot. The spool was in this one when the owner named it.
    """

    from_spool_id: UUID
    to_spool_id: UUID
    channel: int | None = None
    named_in: int | Literal[SlotKind.EXTERNAL] | None = None

    def takes(self, spool_id: UUID | None, channel: int | None) -> bool:
        """Whether it is about the line with this spool and slot."""
        if self.named_in is not None:
            return spool_id == self.from_spool_id and channel is None

        return spool_id == self.from_spool_id and self.channel in (None, channel)


@dataclass(frozen=True)
class Settlement:
    """The complete usage of one attempt, as confirmed by the owner.

    Settlements are numbered per attempt and the latest one counts. The same lines again change
    nothing, with the same or a new ``request_key``. The same key with other lines is a conflict
    (``idempotency_key_reused``). Other lines with a new key need ``corrects``, the number being
    corrected; without it they conflict (``already_settled``). Lines are the same only when
    everything about them is: the spool, channel and grams, where the grams come from, and what
    is known about the part after a weigh-in. A correction keeps the original effective time.

    After ``void_usage`` nothing is confirmed: the next settlement needs no ``corrects`` and its
    ``times`` count again.

    A demo print (``simulated``) uses sample spools only and any other print the owner's own. The
    other kind is a conflict (``demo_print_own_spool``, ``own_print_demo_spool``).

    ``record_event`` False: the caller writes one entry about several prints, with the action
    ``ledger.consumed_together``. It holds an item per print with ``SETTLEMENT_NUMBER_FACT`` in
    its facts, and ends the undo of ``spools.usage_value``. ``also`` then goes unused.

    ``form_showed`` is what the owner had in the form that says this. None: no form, or one of
    before, because the app books again what was taken back.

    ``books_again``: the owner gave these lines earlier and says nothing about them now. What a
    line says about the part after a weighing is then about the weighing of that time.

    ``moved``: all that this does is move filament to another spool, so the history says that and
    offers to undo it.
    """

    attempt_id: UUID
    planned_run_id: UUID | None
    times: AttemptTimes
    lines: tuple[UsageLine, ...]
    request_key: str
    corrects: int | None = None
    simulated: bool = False  # a demo print; it stays one for good
    label: str | None = None  # what the history calls the print
    also: PrintChanges = field(default_factory=PrintChanges)  # not part of what is a repeat
    record_event: bool = True
    form_showed: tuple[ShownSpool, ...] | None = None
    books_again: bool = False
    moved: tuple[SpoolToSpool, ...] = ()
    # Original F1 fields, before filling omissions. Used for replay and warning consent.
    quick: ResultPatch | None = None
    preview_tokens: list[str] | None = None
    usage_only: bool = False


class LineEffect(StrEnum):
    DEDUCTED = "deducted"
    # The attempt ended before the latest weigh-in, which already contains this usage.
    ALREADY_WEIGHED = "already_weighed"
    UNKNOWN_GRAMS = "unknown_grams"
    # Only the total is known of a print that a weigh-in fell in, so nothing comes off yet.
    PART_UNKNOWN = "part_unknown"
    HISTORY_ONLY = "history_only"  # the spool is unknown


@dataclass(frozen=True)
class SettledLine:
    """A line as the ledger holds it. Show this one, never the line of the request."""

    spool_id: UUID | None
    channel: int | None
    grams: Decimal | None
    effect: LineEffect
    net_g: Decimal | None
    provenance: Provenance
    after_weigh_in_g: Decimal | None
    part_after_unknown: bool = False
    line_id: UUID | None = field(default=None, compare=False)
    weigh_in_id: UUID | None = field(default=None, compare=False)
    counted_at_log: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class ReservationNote:
    """What a change of reservations adds to the history entry of its plan or print.

    A reservation is never an entry of its own (D9), so the caller puts ``detail`` in the line
    under its sentence, and ``items`` and ``changes`` in its event. An item stands in an event
    once or with the same texts, so the caller gives no spool of these a second text of its own.
    Empty: nothing to say.

    ``restored`` and ``short_g`` are the answer of ``unlink_run``. ``short_g`` names per spool how
    much it lacks for what the plate needs; with ``restored`` False nothing is reserved for the
    plate until there is a new plan.
    """

    detail: Wording | None = None
    items: tuple[LinkedItem, ...] = ()
    changes: Mapping[str, Any] = field(default_factory=dict)
    restored: bool = True
    short_g: Mapping[UUID, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class SettlementResult:
    number: int
    changed: bool  # False when this was a repeat
    # False while a line is open: unknown grams that no later weighing settled, an unknown spool, or
    # a spool that joined during the print and has no line yet.
    complete: bool
    lines: tuple[SettledLine, ...]
    # Only when the usage was already confirmed and this request linked the planned run: there is
    # no settlement entry then, so the caller's own entry says it.
    reservations: ReservationNote = field(default_factory=ReservationNote)
    event_id: UUID | None = field(default=None, compare=False)


# --- Slots --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotChange:
    """The owner's statement: since ``since`` this is in the slot. ``spool_id`` None: empty.

    ``move`` allows taking the spool out of the slot it is recorded in; without it that is a
    conflict, because one spool cannot be in two places.

    ``since`` can't lie before the last change of this slot, or of the slot the spool came from
    (``before_last_change``, with that time). ``since_unknown`` is "I don't know": it counts from
    the moment of saving, so a running print then has both spools.

    ``now`` is the present on the clock of the printer: for the recorded demo the furthest moment
    of the recording. None is the real clock. ``simulated`` says whether it is the recorded demo,
    whose slots take sample spools only; None leaves that unchecked, because only the caller knows
    the printer.

    ``moves_print`` is the print that the caller moves to another spool because ``since`` changed.
    The history entry of the new time links it too, and it is refused with any other change.
    Record the move of the print before calling: the entry can only be undone while that print's
    usage is not changed afterwards.

    ``running_print`` is the print that is going on now, which only the caller knows. The entry
    about other content in the slot links it. A new start time for the same content leaves it out.
    """

    printer_id: UUID
    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID | None
    since: datetime | None = None
    move: bool = False
    moves_print: LinkedItem | None = None
    running_print: LinkedItem | None = None
    since_unknown: bool = False
    now: datetime | None = None
    simulated: bool | None = None


# The owner's own slots: one set, for the source "Off" and for the own printer (D4, "Your own
# slots"). Every place belongs to a set, and only the recorded demo has another one.
OWN_SLOTS = UUID(int=0)


class SlotContent(StrEnum):
    """What the owner said about a place. Unknown is never treated as empty."""

    SPOOL = "spool"
    EMPTY = "empty"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SlotState:
    """One place of a printer. ``spool_id`` is only set when there is a spool in it."""

    slot_kind: SlotKind
    channel: int | None
    content: SlotContent
    spool_id: UUID | None = None
    # Of an unknown content: when that began. None: nobody ever said what was there.
    since: datetime | None = None
    since_unknown: bool = False


@dataclass(frozen=True)
class SlotStates:
    """Every place of one set: the slots in their order, and the spool holder last.

    ``printer_id`` is ``OWN_SLOTS``, or the printer of the recorded demo."""

    printer_id: UUID
    slots: tuple[SlotState, ...]
    holder: SlotState


@dataclass(frozen=True)
class AttemptToReview:
    """A settled print that was charged to a spool which, it now turns out, was not loaded."""

    attempt_id: UUID
    settlement_number: int
    charged_spool_id: UUID
    grams: Decimal | None
    ended_by: datetime
    # The slot of the line with these grams. None: the line has none.
    channel: int | None


@dataclass(frozen=True)
class SlotChangeResult:
    """``attempts_to_review``: ask whether their grams came off ``review_to_spool_id``. That is the
    new spool, or the one from before when the present one turned out to have gone in later."""

    changed: bool
    assignment: SlotAssignment
    attempts_to_review: tuple[AttemptToReview, ...]
    # Confirmed prints that this change gives a second spool, or an unknown one, without grams yet.
    prints_with_open_lines: tuple[UUID, ...] = ()
    review_to_spool_id: UUID | None = None
    # Contradicted too, but there is no spool that their grams could move to.
    attempts_that_stay: tuple[AttemptToReview, ...] = ()


@dataclass(frozen=True)
class SlotColourAnswer:
    """ "White is right": the owner confirmed the spool although the printer reported this colour.

    It counts until the printer reports another colour name there or the slot gets another spool.
    """

    printer_id: UUID
    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID
    reported_colour: str  # a name, as from ``core.colours``


# --- Confirmed usage and cost -------------------------------------------------------------------


@dataclass(frozen=True)
class AttemptCost:
    """Filament cost of a settled attempt.

    ``known_cost`` None: nothing is known. ``complete`` False: a price, an amount or a spool is
    missing, so the real cost is higher than, or different from, the known part.
    """

    known_cost: Decimal | None
    complete: bool
    is_minimum: bool = False  # "at least": a part of what was used has no price or no grams


@dataclass(frozen=True)
class SettledUsageLine:
    settlement_number: int
    recorded_at: datetime
    superseded_by: int | None  # the correction that replaced this line
    spool_id: UUID | None
    channel: int | None
    grams: Decimal | None
    provenance: Provenance
    after_weigh_in_g: Decimal | None = None
    part_after_unknown: bool = False
    waste_missing: bool = False
    # The slicer's estimate that the print started with, and whether it was current then.
    estimate_g: Decimal | None = None
    estimate_was_current: bool | None = None
    line_id: UUID | None = field(default=None, compare=False)
    weigh_in_id: UUID | None = field(default=None, compare=False)
    counted_at_log: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class AttemptUsageReport:
    """``complete`` False is "partly settled". ``history`` holds the lines that were corrected.

    ``total_g`` adds up what is known, None when nothing is. ``total_is_minimum``: at least that
    much, because a part is unknown.
    """

    attempt_id: UUID
    planned_run_id: UUID | None
    settlement_number: int
    simulated: bool
    complete: bool
    lines: tuple[SettledUsageLine, ...]
    history: tuple[SettledUsageLine, ...]
    cost: AttemptCost
    total_g: Decimal | None = None
    total_is_minimum: bool = False
