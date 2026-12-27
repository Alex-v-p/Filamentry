"""The title and the text of an alert, by the words of docs/design/D7.md ("Kinds", C1, C39).

Pure: the facts go in, two texts come out. They follow the alert, so "No camera picture" becomes "No
camera picture for 10 min" once it is back. Each change stores them with the alert, and the inbox
makes them again with the names of now.
"""

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from filamentry.activity.sentences import amount
from filamentry.alerts.contracts import (
    AlertCode,
    AlertFacts,
    AlertNames,
    PrintedMeanwhile,
    Stretch,
)
from filamentry.alerts.history_text import TIMES, clock_time

type Told = tuple[str, str]

_PAUSED_WATCHING = "monitoring_paused"
_NO_LONGER_WATCHED = "no_longer_watched"

_POSSIBLE = {
    AlertCode.LOOSE_STRANDS: "Possible loose strands",
    AlertCode.LIFTED_CORNER: "Possible lifted corner",
    AlertCode.PART_MOVED: "Possible part off the bed",
}

_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

_CLOSES = "closes after 60 s without problems."
_NO_WASTE = "Colour-change waste probably not included."


def words(facts: AlertFacts, names: AlertNames) -> Told:
    return _WRITERS[facts.code](facts, names)


# --- Small pieces ---------------------------------------------------------------------------------


def _moment(evidence: dict[str, Any], name: str) -> datetime | None:
    text = evidence.get(name)

    return None if text is None else datetime.fromisoformat(text)


def _capital(text: str) -> str:
    return f"{text[:1].upper()}{text[1:]}"


def _join(sentences: Sequence[str | None]) -> str:
    return " ".join(sentence for sentence in sentences if sentence)


def _times(count: int) -> str:
    return TIMES.get(count, f"{count:,} times")


def how_long(duration: timedelta) -> str:
    """``45 s``, ``10 min``, ``2 h 5 min``."""
    seconds = max(round(duration.total_seconds()), 0)

    if seconds < 60:
        return f"{seconds} s"

    hours, minutes = divmod(round(seconds / 60), 60)

    if hours == 0:
        return f"{minutes} min"

    return f"{hours:,} h {minutes} min" if minutes else f"{hours:,} h"


def _lasted(stretch: Stretch) -> timedelta:
    """Without the time in which Filamentry itself wasn't running: nobody knows that part."""
    assert stretch.ended_at is not None  # noqa: S101 - only asked for one that ended
    whole = stretch.ended_at - stretch.began_at

    return whole - sum((end - begin for begin, end in stretch.unwatched), timedelta(0))


def _from_to(stretch: Stretch) -> str:
    began = clock_time(stretch.began_at, stretch.began_at)

    if stretch.ended_at is None:
        return f"since {began}"

    return f"from {began} to {clock_time(stretch.ended_at, stretch.began_at)}"


def _stretches(facts: AlertFacts) -> str:
    """``From 18:16 to 18:26 and from 18:31 to 18:36.`` The newest three are named."""
    named = [_from_to(stretch) for stretch in facts.stretches[-3:]]
    listed = f"{', '.join(named[:-1])} and {named[-1]}" if len(named) > 1 else named[0]

    return f"{_capital(listed)}."


def _since(facts: AlertFacts, verb: str) -> str:
    began = facts.stretches[-1].began_at
    since = clock_time(began, began)

    if len(facts.stretches) == 1:
        return f"Since {since}."

    return f"{verb} {_times(len(facts.stretches))}, now since {since}."


def _is_there(facts: AlertFacts) -> bool:
    return facts.stretches[-1].ended_at is None


def _back(facts: AlertFacts) -> str:
    """Gone, but not for long enough to close."""
    stretch = facts.stretches[-1]
    assert stretch.ended_at is not None  # noqa: S101 - see ``_is_there``

    return f"Back at {clock_time(stretch.ended_at, stretch.began_at)}, {_CLOSES}"


def _end_unseen(facts: AlertFacts, unknown: str) -> str | None:
    """Closed because nobody watches any more: never as if it had come back."""
    if facts.closed_by != _PAUSED_WATCHING or facts.not_watched_from is None:
        return None

    began = facts.stretches[-1].began_at
    not_watched = f"Not watched from {clock_time(facts.not_watched_from, began)}"

    if _is_there(facts):
        return f"Since {clock_time(began, began)}. {not_watched}, so {unknown} is unknown."

    return f"{_capital(_from_to(facts.stretches[-1]))}. {not_watched}."


def _has_left(facts: AlertFacts) -> bool:
    return facts.closed_by == _NO_LONGER_WATCHED


_LEFT = "Closed because Filamentry stopped watching this printer."


# --- Contact lost ---------------------------------------------------------------------------------


def _outage(facts: AlertFacts, *, lost: str, meanwhile: str, afterwards: str, back: str) -> Told:
    """``back`` is what nobody can know when the watching stopped."""
    if _has_left(facts):
        return lost, f"{_LEFT} Whether the {back} came back is unknown."

    unseen = _end_unseen(facts, "when it came back")

    if unseen is not None:
        return lost, unseen

    if _is_there(facts):
        return lost, _join([_since(facts, "Lost"), meanwhile])

    if len(facts.stretches) > 1:
        title = f"{lost}, {_times(len(facts.stretches))}"
    else:
        title = f"{lost} for {how_long(_lasted(facts.stretches[-1]))}"

    return title, _join([_stretches(facts), afterwards if facts.is_closed else _back(facts)])


def _printed_meanwhile(facts: AlertFacts) -> str:
    """Only what is known: a print can start, or go unseen, after the picture was lost."""
    # It opened while a print ran, so a part of that print went by without a picture.
    if facts.has_print:
        return "The print wasn't checked in that time."

    match facts.evidence.get("printed_meanwhile"):
        case PrintedMeanwhile.YES:
            return "The print wasn't checked in that time."
        case PrintedMeanwhile.NO:
            return "Nothing was printing."
        case _:
            return "Whether something was printing is unknown."


def _camera_lost(facts: AlertFacts, names: AlertNames) -> Told:
    is_printing = facts.evidence.get("is_printing", facts.has_print)

    return _outage(
        facts,
        lost="No camera picture",
        meanwhile="The print isn't checked now." if is_printing else "",
        afterwards=_printed_meanwhile(facts),
        back="camera",
    )


def _status_lost(facts: AlertFacts, names: AlertNames) -> Told:
    return _outage(
        facts,
        lost="No printer status",
        meanwhile="What the printer does now is unknown.",
        afterwards="What the printer did in that time is unknown.",
        back="status",
    )


# --- What the printer said while it printed -------------------------------------------------------


def _printer_paused(facts: AlertFacts, names: AlertNames) -> Told:
    title = "Printer needs you"

    if _has_left(facts):
        return title, _LEFT

    unseen = _end_unseen(facts, "when it went on")

    if unseen is not None:
        return title, unseen

    if facts.is_closed:
        ending = _capital(_stretches(facts).removesuffix("."))
        went_on = (
            ", then it went on." if facts.evidence.get("went_on") else ". The print has ended."
        )

        if len(facts.stretches) > 1:
            return f"The printer was paused {_times(len(facts.stretches))}", f"{ending}{went_on}"

        lasted = how_long(_lasted(facts.stretches[-1]))

        return f"The printer was paused for {lasted}", f"{ending}{went_on}"

    since = _since(facts, "Paused")
    progress = facts.evidence.get("progress_pct")

    if progress is not None and len(facts.stretches) == 1:
        since = f"At {progress:.0f} %, since {since.removeprefix('Since ')}"

    return title, f"{since} Look at the printer's own screen."


def _nozzle_dropped(facts: AlertFacts, names: AlertNames) -> Told:
    now_c, before_c = facts.evidence["nozzle_c"], facts.evidence["before_c"]
    back_c = facts.evidence.get("back_c")
    title = f"Nozzle dropped {before_c - now_c:.0f} °C, to {now_c:.0f} °C"
    was = f"It was {before_c:.0f} °C before."

    if _has_left(facts):
        return title, _LEFT

    unseen = _end_unseen(facts, "when it was normal again")

    if unseen is not None:
        return title, unseen

    has_ended = "The print has ended." if facts.evidence.get("print_ended") else None

    # A print that ends closes the alert too, and then nobody saw the nozzle come back.
    if _is_there(facts) or back_c is None:
        again = _since(facts, "Dropped") if len(facts.stretches) > 1 else None

        return title, _join([again, was, has_ended or "The cause is unknown."])

    stretch = facts.stretches[-1]
    assert stretch.ended_at is not None  # noqa: S101 - checked above
    back_at = clock_time(stretch.ended_at, stretch.began_at)

    if facts.is_closed:
        return title, _join([f"{back_c:.0f} °C again at {back_at}.", has_ended])

    return title, f"{back_c:.0f} °C again. {_back(facts)}"


def _finish_moved(facts: AlertFacts, names: AlertNames) -> Told:
    is_outside = facts.evidence.get("fits") is False

    if is_outside or (facts.is_closed and "fits_at" in facts.evidence):
        return _visit_moved(facts, names)

    finishes = [
        datetime.fromisoformat(finish["finish_at"]) for finish in facts.evidence["finishes"]
    ]
    began = facts.stretches[-1].began_at
    now = clock_time(finishes[-1], began)
    title = f"Finish moved to {now}"

    if _has_left(facts):
        return title, _LEFT

    earlier = [clock_time(finish, began) for finish in finishes[:-1]]

    if not earlier:
        was = None
    elif len(earlier) == 1:
        was = f"It was {earlier[0]}."
    else:
        was = f"It was {earlier[0]}, then {earlier[-1]}."

    has_ended = "The print has ended." if facts.evidence.get("print_ended") else None

    return title, _join([was, _hours(facts, began), has_ended]) or "The printer expects it now."


def _hours(facts: AlertFacts, began: datetime) -> str | None:
    """Against the hours of the plan. None: it isn't in a plan."""
    fits = facts.evidence.get("fits")

    if fits is None:
        return None

    if fits:
        return "Your plan still works."

    needed_at = _moment(facts.evidence, "needed_at")
    start_at = _moment(facts.evidence, "window_start_at")
    end_at = _moment(facts.evidence, "window_end_at")

    if needed_at is None or start_at is None or end_at is None:
        return None

    if needed_at < start_at:
        return f"You swap plates from {clock_time(start_at, began)}."

    return f"You swap plates until {clock_time(end_at, began)}."


def _visit_moved(facts: AlertFacts, names: AlertNames) -> Told:
    began = facts.stretches[-1].began_at
    needed_at = _moment(facts.evidence, "needed_at")
    assert needed_at is not None  # noqa: S101 - every forecast has it
    needed = clock_time(needed_at, began)
    who = names.print
    title = f"{who} now ends at {needed}" if who else f"You are now needed at {needed}"

    if _has_left(facts):
        return title, _LEFT

    fits_at = _moment(facts.evidence, "fits_at")

    if facts.is_closed and fits_at is not None:
        at = clock_time(fits_at, began)
        title = f"{who} ends at {at} again" if who else f"You are needed at {at} again"

        return title, f"It was {needed} for a while. Your plan works."

    has_ended = "The print has ended." if facts.evidence.get("print_ended") else None

    return title, _join([_hours(facts, began), has_ended])


# --- How a print ended ----------------------------------------------------------------------------


def _at_percent(facts: AlertFacts) -> str:
    progress = facts.evidence.get("progress_pct")

    return "" if progress is None else f" at {progress:.0f} %"


def _print_failed(facts: AlertFacts, names: AlertNames) -> Told:
    seen_at = _moment(facts.evidence, "seen_at")
    last_printing_at = _moment(facts.evidence, "last_printing_at")
    reported = "The printer reported it."

    # Nobody saw the end itself: contact was lost before it.
    if seen_at is not None and last_printing_at != seen_at:
        at = clock_time(seen_at, facts.stretches[-1].began_at)
        reported = f"It failed{_at_percent(facts)}, before {at}. The printer reported it at {at}."

    return (
        f"{names.print or 'A print'} failed{_at_percent(facts)}",
        f"{reported} How much filament it used is unknown.",
    )


def _print_finished(facts: AlertFacts, names: AlertNames) -> Told:
    duration_s = facts.evidence.get("duration_s")
    took = None if duration_s is None else f"It took {how_long(timedelta(seconds=duration_s))}."

    return (
        f"{names.print or 'A print'} finished",
        _join([took, "Confirm it to book the filament."]),
    )


def _result_unknown(facts: AlertFacts, names: AlertNames) -> Told:
    began = facts.stretches[-1].began_at
    seen_at = _moment(facts.evidence, "seen_at")
    last_printing_at = _moment(facts.evidence, "last_printing_at")
    title = "Print ended, result unknown"
    who = names.print or "The print"

    if seen_at is None or last_printing_at is None:
        return title, f"{who} ended, and nobody saw how."

    was = clock_time(last_printing_at, began)

    return title, f"{who} was printing at {was} and gone at {clock_time(seen_at, began)}."


def _print_cancelled(facts: AlertFacts, names: AlertNames) -> Told:
    at = _at_percent(facts)

    return (
        f"{names.print or 'A print'} was cancelled",
        f"The printer reported it cancelled{f',{at}' if at else ''}.",
    )


# --- Seen by the camera ---------------------------------------------------------------------------


def _possible_problem(facts: AlertFacts, names: AlertNames) -> Told:
    return _POSSIBLE[facts.code], _join(
        [
            facts.evidence.get("seen_as"),
            seen_in_pictures(facts),
            "From the demo recording." if facts.is_scripted else None,
        ]
    )


def seen_in_pictures(facts: AlertFacts) -> str:
    first = clock_time(facts.first_seen_at, facts.first_seen_at)
    last = clock_time(facts.last_seen_at, facts.first_seen_at)
    apart = facts.last_seen_at - facts.first_seen_at

    if facts.seen_in == 1:
        return f"Seen in one picture, at {first}."

    count = _NUMBERS[facts.seen_in] if facts.seen_in < len(_NUMBERS) else f"{facts.seen_in:,}"

    if facts.seen_in > 2:
        return f"Seen in {count} pictures, from {first} to {last}."

    if apart < timedelta(minutes=1):
        return f"Seen in two pictures, at {first} and {how_long(apart)} later."

    return f"Seen in two pictures, at {first} and {last}."


# --- About the plan -------------------------------------------------------------------------------


def _spool_short(facts: AlertFacts, names: AlertNames) -> Told:
    spool = names.spool or "A spool"

    if facts.is_closed:
        return f"{spool} has enough again", _join(
            [
                "The plates of your plan fit again.",
                _NO_WASTE if facts.evidence.get("waste_unknown") else None,
            ]
        )

    plates = [plate["name"] for plate in facts.evidence["plates"] if plate["name"]]
    short = amount(Decimal(facts.evidence["short_g"]))

    if not plates:
        text = "A plate of your plan doesn't fit any more."
    elif len(plates) == 1:
        text = f"{_capital(plates[0])} doesn't fit any more."
    else:
        text = f"{_capital(', '.join(plates[:-1]))} and {plates[-1]} don't fit any more."

    return f"{spool} is {short} short", text


_REMINDER_ENDS = {
    "weighed": "You weighed it.",
    "confirmed": "You confirmed the print with its grams.",
    "withdrawn": "This reminder was taken back.",
}


def _weigh_spool(facts: AlertFacts, names: AlertNames) -> Told:
    title = f"Weigh {names.spool or 'the spool'} now"
    ended = _REMINDER_ENDS.get(facts.evidence.get("ended", ""))

    if ended is not None:
        return title, ended

    print_ended = f"{names.print} has ended." if names.print else "The print has ended."

    return title, f"{print_ended} You asked for this reminder."


_ROOM_ENDS = {
    "planned": "You planned {plate}.",
    "kept_out": "You kept {plate} out of the plan.",
    "no_longer_fits": "{plate} no longer fits.",
}


def _room_in_plan(facts: AlertFacts, names: AlertNames) -> Told:
    title = "There is room in your plan"
    plate = names.plate or "a plate"
    ended = _ROOM_ENDS.get(facts.evidence.get("ended", ""))

    if ended is not None:
        return title, _capital(ended.format(plate=plate))

    return title, _join(
        [
            f"{_capital(plate)} fits now. Your plan stays as it is until you change it.",
            _NO_WASTE if facts.evidence.get("waste_unknown") else None,
        ]
    )


_WRITERS: dict[AlertCode, Callable[[AlertFacts, AlertNames], Told]] = {
    **dict.fromkeys(_POSSIBLE, _possible_problem),
    AlertCode.CAMERA_LOST: _camera_lost,
    AlertCode.STATUS_LOST: _status_lost,
    AlertCode.PRINTER_PAUSED: _printer_paused,
    AlertCode.NOZZLE_DROPPED: _nozzle_dropped,
    AlertCode.FINISH_MOVED: _finish_moved,
    AlertCode.VISIT_MOVED: _visit_moved,
    AlertCode.PRINT_FAILED: _print_failed,
    AlertCode.PRINT_FINISHED: _print_finished,
    AlertCode.RESULT_UNKNOWN: _result_unknown,
    AlertCode.PRINT_CANCELLED: _print_cancelled,
    AlertCode.SPOOL_SHORT: _spool_short,
    AlertCode.WEIGH_SPOOL: _weigh_spool,
    AlertCode.ROOM_IN_PLAN: _room_in_plan,
}
