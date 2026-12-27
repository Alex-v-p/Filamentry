"""Time in which Filamentry itself was off while an outage was open.

Nobody knows what the printer did then, so it never counts as part of the outage. It is kept in the
evidence of the alert: ``{"not_watched": [{"from": ..., "until": ...}]}``, oldest first.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from filamentry.alerts.models import Incident, Period

KEY = "not_watched"


@dataclass(frozen=True)
class Gap:
    start: datetime
    end: datetime


def _gaps(incident: Incident) -> list[Gap]:
    return [
        Gap(datetime.fromisoformat(gap["from"]), datetime.fromisoformat(gap["until"]))
        for gap in incident.evidence.get(KEY, [])
    ]


def add(incident: Incident, start: datetime, end: datetime) -> None:
    gap = {"from": start.isoformat(), "until": end.isoformat()}
    # A new dict, because a change inside the stored one is not noticed.
    incident.evidence = {**incident.evidence, KEY: [*incident.evidence.get(KEY, []), gap]}


def during(incident: Incident, period: Period) -> list[Gap]:
    """The gaps inside a period, also while the problem is still there."""
    if period.ended_at is not None:
        return within(incident, period)

    return [
        Gap(max(gap.start, period.started_at), gap.end)
        for gap in _gaps(incident)
        if gap.end > period.started_at
    ]


def within(incident: Incident, period: Period) -> list[Gap]:
    """The gaps inside a period that has ended, cut to fit it."""
    if period.ended_at is None:
        return []

    cut = [
        Gap(max(gap.start, period.started_at), min(gap.end, period.ended_at))
        for gap in _gaps(incident)
    ]

    return [gap for gap in cut if gap.start < gap.end]


def total(gaps: Sequence[Gap]) -> timedelta:
    return sum((gap.end - gap.start for gap in gaps), timedelta(0))


def end_of(incident: Incident, period: Period, back_since: datetime) -> datetime:
    """When the problem was gone, for a problem that is now seen to be gone since ``back_since``.

    A return that was seen before a gap stays the end, however many looks after the gap fail. Only
    a loss that is reported again, which starts a new period, ends that.
    """
    seen_end = period.ended_at

    if seen_end is not None and any(gap.start >= seen_end for gap in _gaps(incident)):
        return seen_end

    return back_since
