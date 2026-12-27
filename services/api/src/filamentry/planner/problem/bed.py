"""What is on the bed now, and from when the printer is free."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.imports import service as imports
from filamentry.imports.contracts import PlanFigures
from filamentry.planner.follow.spoken_ends import SaidMoment, moments_said
from filamentry.planner.plan_contracts import EndKnownFrom
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, SourceKind, SourceState, UnsettledPrint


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
    """The end comes from the printer, else from the owner, else from the start plus the estimate:
    the same rule as in ``follow.facts``, for when there is no accepted plan too."""
    seen = {one.attempt_id: one for one in printer.active_attempts(session)}
    going_on = [
        one
        for one in printer.unsettled_prints(session)
        if one.end is not PrintEnd.ENDED
        and not (one.is_demo and source.kind is not SourceKind.DEMO)
        # A print on another printer, such as the recorded one, doesn't keep this bed.
        and (one.attempt_id not in seen or seen[one.attempt_id].printer_id == source.printer_id)
    ]
    durations = _durations(session, going_on)
    said = moments_said(session, SaidMoment.ENDS, [one.attempt_id for one in going_on])
    running: list[RunningPrint] = []
    ended: set[UUID] = set()

    for one in going_on:
        active = seen.get(one.attempt_id)
        reported = None if active is None else active.expected_finish_at
        guesses = _guesses(one, said.get(one.attempt_id), durations)
        ends_at: datetime | None = None
        known_from: EndKnownFrom | None = None

        # Paused, or without a fresh status, the last reported end says nothing.
        if one.end is PrintEnd.RUNNING and reported is not None and reported >= now:
            ends_at, known_from = reported, EndKnownFrom.PRINTER
        else:
            coming = [guess for guess in guesses if guess[0] > now]

            if coming:
                ends_at, known_from = coming[0]
            elif _is_over(session, one, guesses):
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


def _guesses(
    one: UnsettledPrint, said: datetime | None, durations: dict[UUID, int]
) -> list[tuple[datetime, EndKnownFrom]]:
    """The better one first."""
    guesses: list[tuple[datetime, EndKnownFrom]] = []
    duration_s = None if one.plate_id is None else durations.get(one.plate_id)

    if said is not None:
        guesses.append((said, EndKnownFrom.OWNER))

    if one.started_at is not None and duration_s is not None:
        guesses.append((one.started_at + timedelta(seconds=duration_s), EndKnownFrom.ESTIMATE))

    return guesses


def _is_over(
    session: Session, one: UnsettledPrint, guesses: list[tuple[datetime, EndKnownFrom]]
) -> bool:
    """Nobody watches a print that was written down, so it is over when its time is. One that the
    printer reported goes on until the printer, or without contact the owner, says."""
    if one.end is PrintEnd.RUNNING or not guesses:
        return False

    was_said = guesses[0][1] is EndKnownFrom.OWNER

    return was_said or printer.last_status_at(session, one.attempt_id) is None


def _durations(session: Session, prints: list[UnsettledPrint]) -> dict[UUID, int]:
    plate_ids = sorted({one.plate_id for one in prints if one.plate_id is not None})
    figures = imports.figures_for_new_plan(session, plate_ids) if plate_ids else {}

    return {
        plate_id: one.duration_s
        for plate_id, one in figures.items()
        if isinstance(one, PlanFigures) and one.duration_s is not None
    }
