"""Prints that still hold filament, and which spools each of them uses or may use.

A print that runs, or ended without all of its grams confirmed, keeps filament from new plates
(D1, "Filament of a running or unconfirmed print is not free"; D4, "Unknown spool"). This says what
is known about each one. How much that leaves is the rule of ``spools.service.what_is_free``.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.signals import SignalState
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, EstimateState, PlateRequirement
from filamentry.printer import signals
from filamentry.printer.completion import to_confirm
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contents import used_channels
from filamentry.printer.contracts import (
    AttemptState,
    PrintEnd,
    PrinterStatus,
    PrintFilament,
    SpoolOfPrint,
    UnsettledPrint,
)
from filamentry.printer.models import Attempt, AttemptContentRow, Job, Printer
from filamentry.printer.own_slots import slots_id
from filamentry.printer.print_filaments import has_slots, is_same_filament, is_same_name
from filamentry.printer.results import is_by_hand
from filamentry.printer.saved_form import as_stored, waiting_form
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotAssignment, SlotKind, SpoolStock


@dataclass(frozen=True)
class _Slot:
    """Where a colour comes from. ``kind`` None: the printer didn't say which slot."""

    kind: SlotKind | None
    channel: int | None = None

    def holds(self, assignment: SlotAssignment) -> bool:
        return (assignment.slot_kind, assignment.channel) == (self.kind, self.channel)


_UNKNOWN_SLOT = _Slot(None)


@dataclass(frozen=True)
class _Around:
    """What is the same for every print, read once."""

    stock: Sequence[SpoolStock]
    plates: Mapping[UUID, PlateRequirement]
    states_of_grams: Mapping[UUID, EstimateState | None]
    revisions: Mapping[UUID, tuple[UUID, ...]]


def unsettled_prints(session: Session) -> list[UnsettledPrint]:
    """Every print that runs, or ended while grams are still to be confirmed; oldest first."""
    attempts = _waiting(session)

    if not attempts:
        return []

    attempt_ids = [attempt.id for attempt in attempts]
    plate_ids = [attempt.plate_id for attempt in attempts if attempt.plate_id is not None]
    around = _Around(
        stock=spools.list_stock(session),
        plates=imports.plate_requirements(session, plate_ids) if plate_ids else {},
        states_of_grams=imports.states_of_known_grams(session, plate_ids) if plate_ids else {},
        revisions=_revisions(session, attempt_ids),
    )

    return [_unsettled(session, attempt, around) for attempt in attempts]


def _waiting(session: Session) -> Sequence[Attempt]:
    running = select(Attempt.id).where(
        Attempt.state == AttemptState.RUNNING,
        Attempt.merged_into_id.is_(None),
        Attempt.removed_at.is_(None),
    )
    unconfirmed = to_confirm().with_only_columns(Attempt.id)

    return session.scalars(
        select(Attempt)
        .where(or_(Attempt.id.in_(running), Attempt.id.in_(unconfirmed)))
        .order_by(Attempt.started_at.asc().nulls_first(), Attempt.id)
    ).all()


def _revisions(session: Session, attempt_ids: Sequence[UUID]) -> Mapping[UUID, tuple[UUID, ...]]:
    by_attempt: dict[UUID, tuple[UUID, ...]] = {}

    for attempt_id, revision_id in session.execute(
        select(AttemptContentRow.attempt_id, AttemptContentRow.revision_id)
        .where(AttemptContentRow.attempt_id.in_(attempt_ids))
        .order_by(AttemptContentRow.attempt_id, AttemptContentRow.revision_id)
    ):
        by_attempt[attempt_id] = (*by_attempt.get(attempt_id, ()), revision_id)

    return by_attempt


# --- One print ------------------------------------------------------------------------------------


def _unsettled(session: Session, attempt: Attempt, around: _Around) -> UnsettledPrint:
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    job = session.get(Job, attempt.observed_job_id) if attempt.observed_job_id else None
    is_running = attempt.state == AttemptState.RUNNING
    seen_until = job.last_seen_at if is_running and job is not None else attempt.ended_after
    is_demo = attempt.simulated
    search = _SpoolSearch(session, attempt, printer, job, around, is_demo=is_demo)

    return UnsettledPrint(
        attempt_id=attempt.id,
        name=attempt.label,
        end=_end_of(attempt, printer, job),
        is_demo=is_demo,
        planned_run_id=attempt.planned_run_id,
        plate_id=attempt.plate_id,
        revision_ids=around.revisions.get(attempt.id, ()),
        started_at=attempt.started_at,
        seen_running_until=seen_until,
        ended_by=None if is_running else _ended_by(attempt),
        usage_confirmed=attempt.usage_confirmed,
        filaments=search.filaments(),
        printer_name=None if printer is None else printer.display_name,
    )


def _ended_by(attempt: Attempt) -> datetime:
    """A print that was logged with a result ended at the latest when it was logged."""
    return attempt.ended_by or attempt.created_at


def _end_of(attempt: Attempt, printer: Printer | None, job: Job | None) -> PrintEnd:
    if attempt.state != AttemptState.RUNNING:
        return PrintEnd.ENDED

    if printer is None or job is None or not printer.configured or printer.paused:
        return PrintEnd.NOT_KNOWN

    status = signals.read_signal(
        printer,
        "status",
        signals.printer_now(printer),
        get_printer_settings(),
        supported=True,
    )
    is_printing = status.state is SignalState.FRESH and status.value == PrinterStatus.PRINTING

    return PrintEnd.RUNNING if is_printing else PrintEnd.NOT_KNOWN


# --- Its spools -----------------------------------------------------------------------------------


class _SpoolSearch:
    """Finds the spools of one print, colour by colour."""

    def __init__(
        self,
        session: Session,
        attempt: Attempt,
        printer: Printer | None,
        job: Job | None,
        around: _Around,
        *,
        is_demo: bool,
    ) -> None:
        self._attempt = attempt
        self._printer = printer
        self._job = job
        plate = around.plates.get(attempt.plate_id) if attempt.plate_id else None
        # The filaments of the linked plate. Empty: no plate, or one that doesn't say.
        self._needed = [] if plate is None else used_channels(plate)
        self._has_current_grams = (
            attempt.plate_id is not None
            and around.states_of_grams.get(attempt.plate_id) is EstimateState.CURRENT
        )
        # A demo print uses sample spools only, and any other print the owner's own.
        self._stock = {
            stock.spool_id: stock for stock in around.stock if stock.simulated == is_demo
        }
        self._start = attempt.started_at or attempt.ended_after or attempt.ended_by
        self._end = None if attempt.state == AttemptState.RUNNING else _ended_by(attempt)
        self._loaded: Sequence[SlotAssignment] = ()

        if self._start is not None:
            slots = slots_id(attempt.printer_id, simulated=attempt.simulated)
            self._loaded = spools.slots_during(session, slots, self._start, self._end)

    def filaments(self) -> tuple[PrintFilament, ...]:
        if self._attempt.usage_confirmed:
            return self._partly_confirmed()

        kept = waiting_form(self._attempt)
        named = [] if kept is None else self._of_lines(as_stored(kept.lines or ()))

        # No printer said anything about a print logged by hand: what the owner named is all.
        if is_by_hand(self._attempt):
            return tuple(named)

        reported = self._reported()
        known = {one.spool_id for filament in reported for one in filament.spools}

        return (
            *reported,
            *(one for one in named if not {spool.spool_id for spool in one.spools} <= known),
        )

    def _reported(self) -> tuple[PrintFilament, ...]:
        slots = self._slots_used()

        if slots:
            return tuple(self._of_slot(slot, slots_used=len(slots)) for slot in slots)

        # The plate says which filaments it needs, but never from which slots: the owner can put
        # filament 1 of the slicer in slot 3. So each filament comes from an unknown slot.
        wanted = [[need] for need in self._needed] or [[]]

        return tuple(
            PrintFilament(
                channel=None,
                spools=tuple(self._candidates(_UNKNOWN_SLOT, needs, besides=())),
                estimate_g=None,
            )
            for needs in wanted
        )

    def _slots_used(self) -> list[_Slot]:
        """The slots it certainly prints from. Empty when nobody knows."""
        if self._printer is None:
            return []

        channels = self._channels()

        if channels:
            return [_Slot(SlotKind.FEEDER, channel) for channel in channels]

        return [] if has_slots(self._printer) else [_Slot(SlotKind.EXTERNAL)]

    def _channels(self) -> list[int]:
        if self._job is not None and self._job.channels:
            return sorted(set(self._job.channels))

        return _reported_channels(self._printer, self._job)

    def _of_slot(self, slot: _Slot, *, slots_used: int) -> PrintFilament:
        certain, is_complete = self._loaded_in(slot)
        found = list(certain)

        if not is_complete:
            found += self._candidates(slot, self._needed, besides={one.spool_id for one in certain})

        return PrintFilament(
            channel=slot.channel,
            spools=tuple(found),
            estimate_g=self._estimate(found, slots_used) if is_complete else None,
        )

    def _loaded_in(self, slot: _Slot) -> tuple[list[SpoolOfPrint], bool]:
        """The spools that were in the slot during the print, and whether that is all of it.

        A stretch in which the slot was unknown leaves something open. So does one in which it was
        empty, or held a spool of the other kind: the print used something else then.
        """
        if self._start is None:
            return [], False

        known_until = self._start
        is_complete = slot.kind is not None
        found: dict[UUID, SpoolOfPrint] = {}

        for assignment in self._loaded:
            if not slot.holds(assignment):
                continue

            is_complete &= assignment.loaded_from <= known_until

            if assignment.spool_id in self._stock and assignment.spool_id is not None:
                joined_at = max(assignment.loaded_from, self._start)
                found.setdefault(
                    assignment.spool_id,
                    SpoolOfPrint(
                        assignment.spool_id, is_certain=True, joined_at=self._began(joined_at)
                    ),
                )
            else:
                is_complete = False

            if assignment.loaded_until is None:
                return list(found.values()), is_complete

            known_until = max(known_until, assignment.loaded_until)

        reaches_the_end = self._end is not None and known_until >= self._end and bool(found)

        return list(found.values()), is_complete and reaches_the_end

    def _began(self, joined_at: datetime) -> datetime | None:
        """Of a print that was seen only part way, nobody knows when it began."""
        is_from_start = joined_at == self._start

        if is_from_start and (self._attempt.started_at is None or self._attempt.joined_late):
            return None

        return joined_at

    def _candidates(
        self, slot: _Slot, wanted: Sequence[ChannelRequirement], besides: Collection[UUID]
    ) -> list[SpoolOfPrint]:
        """Every spool of the same kind that it may be: not in another known slot, and of the
        material and colour of the linked plate. Without a plate that is all of them."""
        elsewhere: set[UUID | None] = set()

        # When the slot itself isn't known, no slot counts as another one.
        if slot.kind is not None:
            elsewhere = {
                one.spool_id
                for one in self._loaded
                if one.loaded_until is None
                and one.slot_kind is not SlotKind.UNKNOWN
                and not slot.holds(one)
            }

        return [
            SpoolOfPrint(spool_id, is_certain=False, joined_at=self._began_somewhere())
            for spool_id, stock in self._stock.items()
            if spool_id not in elsewhere
            and spool_id not in besides
            and (not wanted or any(_may_be(stock, one) for one in wanted))
        ]

    def _began_somewhere(self) -> datetime | None:
        return None if self._start is None else self._began(self._start)

    def _estimate(self, found: Sequence[SpoolOfPrint], slots_used: int) -> Decimal | None:
        """Only for one spool during the whole print, and for the filament that is on it.

        Which filament of the plate a slot has is known by its material and colour only. Two of
        the same kind, or another number of slots than filaments, leave that open.
        """
        if len(found) != 1 or slots_used != len(self._needed) or not self._has_current_grams:
            return None

        stock = self._stock[found[0].spool_id]
        on_spool = [need for need in self._needed if is_same_filament(stock, need)]

        return on_spool[0].grams if len(on_spool) == 1 else None

    # --- Confirmed, but not completely ---

    def _partly_confirmed(self) -> tuple[PrintFilament, ...]:
        """Without the lines that are settled: their grams are off the spool."""
        lines = [
            line
            for line in self._attempt.usage_lines
            if line["spool_id"] is None or line["grams"] is None
        ]

        return tuple(replace(one, is_confirmed=True) for one in self._of_lines(lines))

    def _of_lines(self, lines: Sequence[Mapping[str, Any]]) -> list[PrintFilament]:
        """The spools that the owner named, and for "Unknown spool" those that it may be."""
        known = {UUID(line["spool_id"]) for line in lines if line["spool_id"] is not None}

        return [
            filament
            for line in lines
            if (filament := self._of_line(line, besides=known)) is not None
        ]

    def _of_line(self, line: Mapping[str, Any], besides: Collection[UUID]) -> PrintFilament | None:
        channel = line["channel"]
        grams = None if line["grams"] is None else Decimal(line["grams"])

        if line["spool_id"] is not None:
            spool_id = UUID(line["spool_id"])
            used = [SpoolOfPrint(spool_id, is_certain=True, joined_at=self._began_somewhere())]

            return PrintFilament(channel, tuple(used), estimate_g=None)

        # 0 g on an unknown spool means that there was no other spool.
        if grams == 0 or (
            is_by_hand(self._attempt)
            and not besides
            and not any(one.get("spool_id") for one in self._attempt.usage_lines)
        ):
            return None

        slot = _UNKNOWN_SLOT if channel is None else _Slot(SlotKind.FEEDER, channel)
        maybe = self._candidates(slot, self._needed, besides=besides)

        return PrintFilament(channel, tuple(maybe), estimate_g=None)


def _reported_channels(printer: Printer | None, job: Job | None) -> list[int]:
    """For a job without its own ``channels``: those of the job that the printer shows now.

    Only the recorded printer names the slots of a job. The Centauri Carbon 2 only says which slot
    is active now, which doesn't tell all slots of a print in several colours. So the slots of its
    prints stay unknown, and every spool that fits may be the one."""
    shown = (printer.signals.get("job") or {}).get("value") if printer is not None else None

    if job is None or not shown:
        return []

    if (shown.get("external_id"), shown.get("label")) != (job.external_id, job.label):
        return []

    return sorted(set(shown.get("channels") or ()))


def _colour_of(filament: SpoolStock | ChannelRequirement) -> str | None:
    return imports.colour_name(filament.colour_name, filament.colour_hex)


def _may_be(stock: SpoolStock, need: ChannelRequirement) -> bool:
    """What the plate doesn't say leaves no spool out."""
    colour = _colour_of(need)

    return (need.material is None or is_same_name(stock.material, need.material)) and (
        colour is None or is_same_name(_colour_of(stock), colour)
    )
