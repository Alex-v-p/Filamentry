"""Whether a status is about the print that is followed, and how its start is known.

The rules are in docs/design/D6.md: "Is it the same print?" and "Start". A gap never ends a print
by itself, and nothing here joins two prints: what is uncertain becomes a question for the owner.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    StartKnown,
)
from filamentry.printer.models import Job, Observation, Printer

ACTIVE = (PrinterStatus.PREPARING, PrinterStatus.PRINTING, PrinterStatus.PAUSED)

# What the printer says while no print runs.
_NOT_PRINTING = (
    PrinterStatus.IDLE,
    PrinterStatus.FINISHED,
    PrinterStatus.FAILED,
    PrinterStatus.CANCELLED,
)

# Seen without the print this shortly before its first status, the start counts as seen.
_START_SEEN_WITHIN = timedelta(seconds=30)
_START_KNOWN_WITHIN = timedelta(minutes=5)


# --- The same print or another one ----------------------------------------------------------------


def is_nameless(job: Job | ObservedJob) -> bool:
    return job.external_id is None and job.label is None


def is_same_number(job: Job, observation: PrinterObservation) -> bool | None:
    """None when the provider does not count its prints."""
    if job.print_number is None or observation.print_number is None:
        return None

    return job.print_number == observation.print_number


def elapsed_s(seen: ObservedJob, observation: PrinterObservation) -> int | None:
    """How far the print is, calculated from the printer's own total and its time left."""
    remaining_s = observation.remaining_s.value
    total_s = seen.nominal_duration_s

    if remaining_s is None or total_s is None or remaining_s > total_s:
        return None

    return total_s - remaining_s


def is_after_gap(
    printer: Printer, job: Job, observation: PrinterObservation, *, had_contact: bool
) -> bool:
    """Whether there was no status for a while since this print was last seen."""
    # The steps of a recording lie minutes apart, so only a gap in the recording counts.
    if printer.simulated:
        return not had_contact

    silence_s = (observation.observed_at - job.last_seen_at).total_seconds()

    return silence_s > get_printer_settings().telemetry_stale_s


def is_same_print(
    job: Job, seen: ObservedJob | None, observation: PrinterObservation, *, after_gap: bool
) -> bool:
    """The identity that the printer gives decides. Without one, the name and how far it is."""
    has_same_number = is_same_number(job, observation)

    # A printer that stops naming the job is still printing the same one, unless the provider saw
    # another print begin.
    if seen is None:
        return has_same_number is not False

    if job.external_id is not None and seen.external_id is not None:
        return job.external_id == seen.external_id

    # The provider saw one print end and another begin, whatever they are called.
    if has_same_number is False:
        return False

    # Its name came later than the app waited for it.
    if has_same_number and is_nameless(job):
        return True

    if job.label != seen.label:
        return False

    # Once it ended, how far it was says nothing about when it began.
    return observation.status.value not in ACTIVE or _goes_on(
        job, seen, observation, after_gap=after_gap
    )


def _goes_on(
    job: Job, seen: ObservedJob, observation: PrinterObservation, *, after_gap: bool
) -> bool:
    progress = observation.progress_pct.value
    before = job.last_progress_pct
    is_progress_known = progress is not None and before is not None
    fell_back = progress is not None and before is not None and progress < before
    elapsed = elapsed_s(seen, observation)

    if elapsed is None or job.last_elapsed_s is None:
        return not (after_gap and fell_back)

    # The elapsed time is calculated, so it also gets smaller when the printer only expects to
    # finish later. The percentage doesn't.
    if elapsed < job.last_elapsed_s and (fell_back or not is_progress_known):
        return False

    # Without a gap nothing else can have started. While it is paused its own time stands still,
    # so the calculated start moves on with the clock.
    if not after_gap or observation.status.value == PrinterStatus.PAUSED:
        return True

    return observation.observed_at - timedelta(seconds=elapsed) <= job.last_seen_at


def is_possibly_the_same(
    previous: Job | None, seen: ObservedJob, observation: PrinterObservation
) -> bool:
    """Whether the owner is asked if this new print is the one before it."""
    if previous is None:
        return False

    is_idle_between = previous.last_state == PrinterStatus.IDLE

    if previous.external_id is not None and seen.external_id is not None:
        progress = observation.progress_pct.value
        is_part_way = progress is not None and progress > 1

        # An identity that comes back part way is more likely one print that a wrong "idle" cut in
        # two than a second print.
        return previous.external_id == seen.external_id and (is_part_way or not is_idle_between)

    if is_idle_between:
        return False

    return previous.label is None or seen.label is None or previous.label == seen.label


# --- The start ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Start:
    start_is: StartKnown
    # The first status of the print, for "between" the end of that stretch.
    at: datetime
    # The last moment without it. Only for ``RANGE``.
    after: datetime | None = None


def start_of(
    session: Session, printer: Printer, observation: PrinterObservation, previous: Job | None
) -> Start:
    """How the start of a print that is new now is known. The first rule that applies."""
    at = observation.observed_at
    not_yet_at = _last_seen_without_it(session, printer, at, previous)

    if not_yet_at is not None and at - not_yet_at <= _START_SEEN_WITHIN:
        return Start(StartKnown.SEEN, at)

    if not_yet_at is not None and at - not_yet_at <= _START_KNOWN_WITHIN:
        return Start(StartKnown.RANGE, at, not_yet_at)

    if _says_it_just_began(observation) and not observation.start_unseen:
        return Start(StartKnown.FIRST_REPORT, at)

    return Start(StartKnown.ALREADY_PRINTING, at)


def _last_seen_without_it(
    session: Session, printer: Printer, at: datetime, previous: Job | None
) -> datetime | None:
    """The last time the printer was idle, had ended a print, or printed another one."""
    not_printing_at = session.scalar(
        select(func.max(Observation.observed_at)).where(
            Observation.printer_id == printer.id,
            Observation.observed_at >= at - _START_KNOWN_WITHIN,
            Observation.observed_at < at,
            Observation.status.in_(_NOT_PRINTING),
        )
    )
    moments = [not_printing_at, None if previous is None else previous.last_seen_at]

    return max((moment for moment in moments if moment is not None), default=None)


def _says_it_just_began(observation: PrinterObservation) -> bool:
    progress = observation.progress_pct.value

    # While it prepares nothing is printed yet, also when it sends no percentage.
    if progress is None:
        return observation.status.value == PrinterStatus.PREPARING

    return progress < 1
