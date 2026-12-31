"""The books of spools: the rows that say what is on them, and the answer of the one rule."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.spools.administration import DEFAULT_WEIGHT_OLD_AFTER_DAYS, EntryKind
from filamentry.spools.contracts import ReservationState
from filamentry.spools.free_filament import what_is_free
from filamentry.spools.free_filament_types import (
    Anchor,
    AnchorKind,
    Change,
    FreeFilament,
    PlannedHold,
    SpoolFacts,
)
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    ReservationRow,
    SettlementLine,
    Spool,
    SpoolSettings,
    Tare,
    WeighIn,
)
from filamentry.spools.open_uses import open_uses
from filamentry.spools.preferences import spare_wanted
from filamentry.spools.print_facts import SpoolReadings, prints_on_spool
from filamentry.spools.print_rows import PrintRows, load_prints, open_or_unclear

ACTIVE_STATES = (ReservationState.HELD, ReservationState.AWAITING_SETTLEMENT)


@dataclass(frozen=True)
class SpoolBook:
    """One spool, the facts about it, and what follows from them.

    ``reading`` is the anchor: the last absolute amount that counts. ``holds`` are the reservations
    that were not closed; ``free.holds`` says which of them still count.
    """

    spool: Spool
    reading: WeighIn | None
    holds: tuple[ReservationRow, ...]
    facts: SpoolFacts
    free: FreeFilament


def load_books(
    session: Session,
    spool_ids: Iterable[UUID],
    *,
    demo_now: datetime | None = None,
    without_readings: Collection[UUID] = (),
    for_measurement: bool = False,
) -> dict[UUID, SpoolBook]:
    """The current books of these spools; unknown IDs are left out. A fixed number of queries.

    ``demo_now`` is the clock of the recorded demo. ``without_readings`` answers as if these
    weigh-ins had not been saved.
    """
    wanted = set(spool_ids)

    if not wanted:
        return {}

    spools = session.scalars(
        select(Spool)
        .where(Spool.id.in_(wanted))
        .order_by(Spool.code)
        .execution_options(populate_existing=True)
    ).all()
    readings = readings_of(session, wanted, without_readings)
    changes = _changes(session, wanted, without_readings)
    holds = _active_reservations(session, wanted)
    prints = _prints(session, wanted, without_readings)
    uses = {
        attempt_id: open_uses(prints, attempt, for_measurement=for_measurement)
        for attempt_id, attempt in prints.attempts.items()
    }
    old_after = timedelta(days=_old_after_days(session))
    planned_run_ids = {
        attempt.planned_run_id
        for attempt in prints.attempts.values()
        if attempt.planned_run_id is not None
    }
    spare = spare_wanted(session, planned_run_ids)
    books = {}

    for spool in spools:
        of_spool = readings[spool.id]
        on_this_spool = {
            attempt_id: found
            for attempt_id, all_uses in uses.items()
            if (found := [use for use in all_uses if use.spool.spool_id == spool.id])
        }
        facts = SpoolFacts(
            anchor=to_anchor(of_spool.anchor),
            changes=tuple(changes[spool.id]),
            planned=tuple(_planned(hold, prints) for hold in holds[spool.id]),
            prints=prints_on_spool(
                prints, spool.id, on_this_spool, of_spool, holds[spool.id], spare
            ),
        )
        books[spool.id] = SpoolBook(
            spool=spool,
            reading=of_spool.anchor,
            holds=tuple(holds[spool.id]),
            facts=facts,
            free=what_is_free(
                facts, now=_present(spool, of_spool.anchor, demo_now), old_after=old_after
            ),
        )

    return books


def load_book(session: Session, spool_id: UUID, *, demo_now: datetime | None = None) -> SpoolBook:
    book = load_books(session, [spool_id], demo_now=demo_now).get(spool_id)

    if book is None:
        raise NotFoundError("This spool does not exist.", code="spool_not_found")

    return book


# --- Weigh-ins ------------------------------------------------------------------------------------


def counts() -> ColumnElement[bool]:
    """The weigh-ins that count, as ``WeighIn.why_not_counted`` says for one row."""
    return and_(
        WeighIn.undone_at.is_(None),
        WeighIn.not_counted.is_(None),
        or_(WeighIn.stated_net_g.is_not(None), WeighIn.tare.has(Tare.tare_g <= WeighIn.gross_g)),
    )


def in_order(reading: WeighIn) -> tuple[datetime, datetime, UUID]:
    """At the same place in the history, the one saved last counts."""
    return reading.place_at, reading.created_at, reading.id


def spools_with_weighing_notes(session: Session, spool_ids: Collection[UUID]) -> set[UUID]:
    """Spools with a weighing that could need a note on the list."""
    return set(
        session.scalars(
            select(WeighIn.spool_id)
            .where(
                WeighIn.spool_id.in_(spool_ids),
                WeighIn.undone_at.is_(None),
                or_(
                    WeighIn.during_attempt_id.is_not(None),
                    WeighIn.not_counted.is_not(None),
                    and_(WeighIn.stated_net_g.is_(None), WeighIn.tare_id.is_(None)),
                ),
            )
            .distinct()
        )
    )


def readings_of(
    session: Session, spool_ids: Collection[UUID], without: Collection[UUID] = ()
) -> dict[UUID, SpoolReadings]:
    """The last one that counts, and those that are kept without counting."""
    counted: dict[UUID, list[WeighIn]] = defaultdict(list)
    uncounted: dict[UUID, list[WeighIn]] = defaultdict(list)

    for reading in session.scalars(
        select(WeighIn)
        .where(
            WeighIn.spool_id.in_(spool_ids),
            WeighIn.undone_at.is_(None),
            WeighIn.id.not_in(without),
        )
        .execution_options(populate_existing=True)
    ):
        kept = counted if reading.why_not_counted is None else uncounted
        kept[reading.spool_id].append(reading)

    return {
        spool_id: SpoolReadings(
            anchor=max(counted[spool_id], key=in_order, default=None),
            uncounted=uncounted[spool_id],
        )
        for spool_id in spool_ids
    }


def to_anchor(reading: WeighIn | None) -> Anchor | None:
    if reading is None:
        return None

    assert reading.net_g is not None  # noqa: S101 - otherwise it doesn't count

    return Anchor(
        net_g=reading.net_g,
        placed_at=reading.place_at,
        read_at=reading.measured_at,
        kind=AnchorKind.ROUGH if reading.is_rough else AnchorKind.WEIGHED,
        saved_at=reading.created_at,
    )


def _present(spool: Spool, anchor: WeighIn | None, demo_now: datetime | None) -> datetime:
    """The clock by which the age of the anchor counts.

    What the owner weighs on a sample spool has the real time. The weighings that came with the
    sample data go by the recording's clock; away from the recorded demo they have no age (D9,
    "Which clock").
    """
    is_sample = spool.simulated and anchor is not None and anchor.place_at == anchor.measured_at

    if anchor is None or not is_sample:
        return utc_now()

    return demo_now or anchor.measured_at


def _old_after_days(session: Session) -> int:
    return (
        session.scalar(select(SpoolSettings.weight_old_after_days)) or DEFAULT_WEIGHT_OLD_AFTER_DAYS
    )


# --- What changed since ---------------------------------------------------------------------------


def _after_anchor(
    spool_id: InstrumentedAttribute[UUID] | InstrumentedAttribute[UUID | None],
    moment: InstrumentedAttribute[datetime] | InstrumentedAttribute[datetime | None],
    without: Collection[UUID],
) -> ColumnElement[bool]:
    """Whether something may have changed the spool after its anchor; the rule decides exactly.

    Leaves out most of a long history, which the anchor surely contains. At the same moment both
    are possible.
    """
    placed_at = (
        select(func.max(WeighIn.place_at))
        .where(WeighIn.spool_id == spool_id, counts(), WeighIn.id.not_in(without))
        .scalar_subquery()
    )

    return or_(placed_at.is_(None), moment >= placed_at)


def _changes(
    session: Session, spool_ids: Collection[UUID], without: Collection[UUID]
) -> dict[UUID, list[Change]]:
    """Filament thrown away or added. An undo of it counts from the same moment."""
    changes: dict[UUID, list[Change]] = defaultdict(list)

    # An undo has the moment of what it takes back, so both are among these or neither is.
    entries = session.scalars(
        select(LedgerEntry)
        .where(
            LedgerEntry.spool_id.in_(spool_ids),
            LedgerEntry.kind != EntryKind.USAGE,
            _after_anchor(LedgerEntry.spool_id, LedgerEntry.occurred_at, without),
        )
        .order_by(LedgerEntry.occurred_at, LedgerEntry.id)
    ).all()

    for entry, change in changes_by_hand(entries):
        changes[entry.spool_id].append(change)

    return changes


def changes_by_hand(entries: Sequence[LedgerEntry]) -> list[tuple[LedgerEntry, Change]]:
    """``entries``: what was thrown away or added, with every undo of it.

    An undo takes the place of what it takes back, also between two weigh-ins at that moment.
    """
    by_id = {entry.id: entry for entry in entries}
    changes = []

    for entry in entries:
        first = entry

        while first.reverses_id is not None:
            first = by_id[first.reverses_id]

        changes.append((entry, Change(entry.grams, entry.occurred_at, saved_at=first.created_at)))

    return changes


def _prints(session: Session, spool_ids: Collection[UUID], without: Collection[UUID]) -> PrintRows:
    has_line = exists().where(
        SettlementLine.attempt_id == AttemptUsage.attempt_id,
        SettlementLine.superseded_by_id.is_(None),
        SettlementLine.spool_id.in_(spool_ids),
        _after_anchor(SettlementLine.spool_id, AttemptUsage.effective_at, without),
    )

    return load_prints(session, [has_line, open_or_unclear()])


def _active_reservations(
    session: Session, spool_ids: Collection[UUID]
) -> dict[UUID, list[ReservationRow]]:
    holds: dict[UUID, list[ReservationRow]] = defaultdict(list)

    for hold in session.scalars(
        select(ReservationRow)
        .where(ReservationRow.spool_id.in_(spool_ids), ReservationRow.state.in_(ACTIVE_STATES))
        .order_by(ReservationRow.id)
        .execution_options(populate_existing=True)
    ):
        holds[hold.spool_id].append(hold)

    return holds


def _planned(hold: ReservationRow, prints: PrintRows) -> PlannedHold:
    print_id = next(
        (
            attempt.attempt_id
            for attempt in prints.attempts.values()
            if attempt.planned_run_id == hold.planned_run_id and not attempt.is_removed
        ),
        None,
    )

    # Of a plate that ended without a report about its print, the plate itself is all there is.
    if print_id is None and hold.state == ReservationState.AWAITING_SETTLEMENT:
        print_id = hold.planned_run_id

    return PlannedHold(
        planned_run_id=hold.planned_run_id,
        channel=hold.channel,
        label=hold.label,
        reserved_g=hold.reserved_g,
        estimate_g=hold.estimate_g,
        print_id=print_id,
        waste_missing=hold.waste_missing,
    )
