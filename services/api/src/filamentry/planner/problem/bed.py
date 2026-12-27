"""What is on the bed now, and from when the printer is free."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlanFigures
from filamentry.planner.plan_contracts import EndKnownFrom
from filamentry.printer import service as printer
from filamentry.printer.contracts import ActiveAttempt, PrintEnd, SourceState, UnsettledPrint


@dataclass(frozen=True)
class RunningPrint:
    attempt_id: UUID
    planned_run_id: UUID | None
    name: str | None
    spool_ids: tuple[UUID, ...]
    ends_at: datetime | None  # None: nobody knows
    end_known_from: EndKnownFrom | None


@dataclass(frozen=True)
class Bed:
    running: tuple[RunningPrint, ...]
    # Marked as started by hand, and by their estimate they are done: they wait to be confirmed.
    ended: frozenset[UUID]

    @property
    def end_is_unknown(self) -> bool:
        return any(one.ends_at is None for one in self.running)

    def free_from(self, now: datetime) -> datetime | None:
        """None: the end of the running print isn't known."""
        ends = [one.ends_at for one in self.running]
        known = [end for end in ends if end is not None]

        return max([now, *known]) if len(known) == len(ends) else None

    @property
    def last(self) -> RunningPrint | None:
        """The one that keeps the printer the longest. An unknown end is the longest of all."""
        last: RunningPrint | None = None

        for one in self.running:
            if one.ends_at is None:
                return one

            if last is None or last.ends_at is None or one.ends_at > last.ends_at:
                last = one

        return last


def look_at_bed(session: Session, now: datetime, source: SourceState) -> Bed:
    """The end comes from the printer, else from the start plus the estimate of the plate.

    ASSUMPTION(end-by-owner): an end that the owner entered isn't stored anywhere yet.
    """
    seen = {one.attempt_id: one for one in printer.active_attempts(session)}
    going_on = [
        one
        for one in printer.unsettled_prints(session)
        if one.end is not PrintEnd.ENDED
        # A print on another printer, such as the recorded one, doesn't keep this bed.
        and (one.attempt_id not in seen or seen[one.attempt_id].printer_id == source.printer_id)
    ]
    durations = _durations(session, going_on)
    running: list[RunningPrint] = []
    ended: set[UUID] = set()

    for one in going_on:
        ends_at, known_from = _end_of(one, seen.get(one.attempt_id), durations, now)

        if known_from is EndKnownFrom.ESTIMATE and ends_at is not None and ends_at <= now:
            ended.add(one.attempt_id)
            continue

        spool_ids = {
            spool.spool_id
            for filament in one.filaments
            for spool in filament.spools
            if spool.is_certain
        }
        running.append(
            RunningPrint(
                attempt_id=one.attempt_id,
                planned_run_id=one.planned_run_id,
                name=one.name,
                spool_ids=tuple(sorted(spool_ids)),
                ends_at=ends_at,
                end_known_from=known_from,
            )
        )

    return Bed(tuple(running), frozenset(ended))


def _durations(session: Session, prints: list[UnsettledPrint]) -> dict[UUID, int]:
    plate_ids = sorted({one.plate_id for one in prints if one.plate_id is not None})
    figures = imports.figures_for_new_plan(session, plate_ids) if plate_ids else {}

    return {
        plate_id: one.duration_s
        for plate_id, one in figures.items()
        if isinstance(one, PlanFigures) and one.duration_s is not None
    }


def _end_of(
    one: UnsettledPrint,
    seen: ActiveAttempt | None,
    durations: dict[UUID, int],
    now: datetime,
) -> tuple[datetime | None, EndKnownFrom | None]:
    reported = None if seen is None else seen.expected_finish_at

    if reported is not None:
        # Paused, without contact, or longer than it said: the reported end means nothing then.
        if one.end is PrintEnd.RUNNING and reported >= now:
            return reported, EndKnownFrom.PRINTER

        return None, None

    duration_s = None if one.plate_id is None else durations.get(one.plate_id)

    if one.started_at is None or duration_s is None:
        return None, None

    ends_at = one.started_at + timedelta(seconds=duration_s)

    # The printer says that it still prints, so the estimate was too short.
    if one.end is PrintEnd.RUNNING and ends_at <= now:
        return None, None

    return ends_at, EndKnownFrom.ESTIMATE
