"""Every sentence the alerts module writes into the history, in one place.

They read like docs/design/D9.md, "How prints and alerts read" and the group Alerts in "What is
written down", with the words of D7. They are stored for good, so a change here only changes new
entries. What stands between the braces is data.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from filamentry.activity.contracts import LinkedItem, Wording
from filamentry.activity.sentences import counted, moment
from filamentry.alerts.contracts import AlertCategory, AlertKind, CameraProblem
from filamentry.alerts.unwatched import Gap, total
from filamentry.core.clock import local_timezone


@dataclass(frozen=True)
class Words:
    """The sentence of an entry and the line under it."""

    sentence: Wording
    detail: Wording | None = None
    # For the history of the print, model or spool it is about, after who did it. Empty: the same.
    in_item: Wording | None = None


KINDS = {
    AlertKind.POSSIBLE_PROBLEM: "Possible problem on camera",
    AlertKind.PRINTER_FAILURE: "Failure reported by the printer",
    AlertKind.NEEDS_ATTENTION: "Printer needs you",
    AlertKind.TEMPERATURE: "Unusual temperature",
    AlertKind.CAMERA: "Camera lost or back",
    AlertKind.STATUS: "Printer status lost or back",
    AlertKind.HOURS: "Finish outside your hours",
    AlertKind.FILAMENT: "Filament for the plan",
    AlertKind.ENDED: "Print ended",
    AlertKind.FOLDERS: "Folder out of reach",
}

# --- Times --------------------------------------------------------------------------------------

TIMES = {2: "twice", 3: "three times", 4: "four times"}


def _is_same_day(first: datetime, second: datetime) -> bool:
    zone = local_timezone()

    return first.astimezone(zone).date() == second.astimezone(zone).date()


def clock_time(instant: datetime, entry_at: datetime) -> str:
    """``18:16``, with the day when that is not the day of the entry."""
    if _is_same_day(instant, entry_at):
        return f"{instant.astimezone(local_timezone()):%H:%M}"

    return moment(instant)


def _how_long(duration: timedelta) -> str:
    minutes = round(duration.total_seconds() / 60)

    if minutes < 1:
        return "less than a minute"

    if minutes < 60:
        return counted(minutes, "minute")

    hours, rest = divmod(minutes, 60)

    return f"{hours:,} h {rest} min" if rest else f"{hours:,} h"


# --- Contact lost and back ----------------------------------------------------------------------

_STREAMS = {
    AlertCategory.CAMERA_INTERRUPTED: ("Camera picture", "picture"),
    AlertCategory.TELEMETRY_INTERRUPTED: ("Printer status", "status"),
}


def is_outage(category: AlertCategory) -> bool:
    return category in _STREAMS


def contact_lost(category: AlertCategory, since: datetime, *, printer_answered: bool) -> Words:
    """``printer_answered``: only the camera was lost, as far as anyone knows."""
    stream, reading = _STREAMS[category]
    detail = f"No new {reading} since {clock_time(since, since)}."

    if category is AlertCategory.CAMERA_INTERRUPTED and printer_answered:
        detail = f"{detail} The printer itself still answered."

    return Words(sentence=t"{stream} lost", detail=detail)


def contact_lost_again(
    category: AlertCategory, *, since: datetime, times: int, first_at: datetime
) -> Words:
    stream, _ = _STREAMS[category]
    how_often = TIMES.get(times, f"{times:,} times")

    return Words(
        sentence=t"{stream} lost again",
        detail=(
            f"Lost {how_often}, now since {clock_time(since, since)}. "
            f"Same alert as at {clock_time(first_at, since)}."
        ),
    )


def contact_back(
    category: AlertCategory,
    *,
    lost_at: datetime,
    back_at: datetime,
    not_watched: Sequence[Gap] = (),
) -> Words:
    """``not_watched``: when Filamentry itself was off, which is no part of the duration."""
    stream, _ = _STREAMS[category]
    lasted = _how_long(back_at - lost_at - total(not_watched))
    lost, back = clock_time(lost_at, back_at), clock_time(back_at, back_at)
    detail = f"There was none for {lasted}, from {lost} to {back}."

    if not_watched:
        times = " and ".join(
            f"from {clock_time(gap.start, back_at)} to {clock_time(gap.end, back_at)}"
            for gap in not_watched
        )
        detail = f"{detail} Filamentry wasn't running {times}, not counted."

    return Words(sentence=t"{stream} is back", detail=detail)


# --- Other alerts -------------------------------------------------------------------------------


_PROBLEMS = {
    CameraProblem.LOOSE_STRANDS: "possible loose strands",
    CameraProblem.LIFTED_CORNER: "a possible lifted corner",
    CameraProblem.PART_MOVED: "a possible part off the bed",
}


def problem_on_recording(problem: CameraProblem | None, print_item: LinkedItem | None) -> Words:
    """Found on a picture by the recording. What a model found is written down by the AI module."""
    what = "a possible problem" if problem is None else _PROBLEMS[problem]

    return Words(
        sentence=t"Found {what} on {print_item}" if print_item else t"Found {what}",
        detail=(
            "Found by: Demo recording, in one simulated picture. "
            "The print result and your filament are unchanged."
        ),
        in_item=t"Found {what}",
    )


def alert_opened(alert: LinkedItem, detail: str) -> Words:
    """The title and the text of the alert at that moment."""
    return Words(sentence=t"{alert}", detail=detail or None)


# --- What the owner did -------------------------------------------------------------------------

ANSWERS = {"confirmed": "I saw it too", "dismissed": "Looks fine"}


def answered(
    alert: LinkedItem, print_item: LinkedItem | None, *, old: str | None, new: str | None
) -> Words:
    """``print_item`` is the print, when its name is known."""
    verb = "Answered" if old is None else "Changed the answer to"
    now = "not answered" if new is None else ANSWERS[new]
    in_item = t"{verb} the alert {alert}"

    return Words(
        sentence=t"{in_item} of {print_item}" if print_item else in_item,
        detail=f"{now}." if old is None else f"{ANSWERS[old]} to {now}.",
        in_item=in_item,
    )


def answer_line(old: str | None, new: str | None) -> str:
    """What undoing an answer, or putting it back, changes."""
    before = "Not answered" if old is None else ANSWERS[old]
    after = "not answered" if new is None else ANSWERS[new]

    return f"{before} to {after}."


def undo_line(changes: Mapping[str, Mapping[str, Any]]) -> str:
    """What an undo does to an answer or a dot, for its window."""
    if "answer" in changes:
        return answer_line(changes["answer"]["from"], changes["answer"]["to"])

    return "New to seen." if changes["seen"]["to"] else "Seen to new."


def marked_as_seen(alerts: Sequence[LinkedItem]) -> Words:
    """One alert or several."""
    if len(alerts) == 1:
        return Words(sentence=t"Marked the alert {alerts[0]} as seen")

    return Words(sentence=t"Marked {len(alerts)} alerts as seen", detail=t"{list(alerts)}")


def marked_as_new(alerts: Sequence[LinkedItem]) -> Words:
    if len(alerts) == 1:
        return Words(sentence=t"Marked the alert {alerts[0]} as new")

    return Words(sentence=t"Marked {len(alerts)} alerts as new", detail=t"{list(alerts)}")


# --- Pictures -----------------------------------------------------------------------------------


def pictures_deleted(alert: LinkedItem, count: int, *, is_answered: bool) -> Words:
    stays = "The alert and your answer stay." if is_answered else "The alert and its times stay."

    return Words(
        sentence=t"Deleted {counted(count, 'picture')} of the alert {alert}",
        detail=f"{stays} Can't be undone: the pictures are gone.",
    )


KEEP_PICTURES = "Keep pictures with an alert"


def picture_keeping_changed(before: int | None, after: int | None) -> Words:
    return Words(sentence=t'Changed "{KEEP_PICTURES}"', detail=keeping_line(before, after))


def keeping_line(before: int | None, after: int | None) -> str:
    """``7 days to 30 days.``"""
    old = _keeping(before)

    return f"{old[:1].upper()}{old[1:]} to {_keeping(after)}."


def _keeping(seconds: int | None) -> str:
    return "until you delete them" if seconds is None else counted(seconds // 86_400, "day")


# --- Muting -------------------------------------------------------------------------------------


def kind_muted(
    kind: AlertKind, *, until: datetime | None, until_print_ends: bool, now: datetime
) -> Words:
    """``now`` is the time at the printer the app follows, as ``until`` is."""
    end = _end_of_mute(until=until, until_print_ends=until_print_ends, now=now)

    return Words(sentence=t'Muted "{KINDS[kind]}"', detail=None if end is None else f"Until {end}.")


def muted_again(*, until: datetime | None, until_print_ends: bool, now: datetime) -> str:
    """What an undo that mutes a kind does, for its window."""
    end = _end_of_mute(until=until, until_print_ends=until_print_ends, now=now)

    return "Muted." if end is None else f"Muted until {end}."


def _end_of_mute(*, until: datetime | None, until_print_ends: bool, now: datetime) -> str | None:
    if until_print_ends:
        return "this print ends"

    return None if until is None else _moment_ahead(until, now)


def _moment_ahead(until: datetime, now: datetime) -> str:
    if _is_same_day(until, now):
        return clock_time(until, now)

    if _is_same_day(until, now + timedelta(days=1)):
        return f"tomorrow {clock_time(until, until)}"

    return moment(until)


def kind_unmuted(kind: AlertKind) -> Words:
    return Words(sentence=t'Turned "{KINDS[kind]}" on again')
