"""The words of the planner's history entries (docs/design/D9.md, "What is written down")."""

from datetime import date
from typing import Any

from filamentry.activity.contracts import Wording
from filamentry.activity.sentences import amount, counted
from filamentry.core.clock import local_timezone, utc_now
from filamentry.planner.contracts import DateKind, DateValues, HourLine, PlannerValues

SWAP_HOURS = ("weekday_hours", "weekend_hours")
SLEEP_HOURS = "sleep_hours"

_HOURS_LABELS = {
    "weekday_hours": "Monday to Friday",
    "weekend_hours": "Saturday and Sunday",
    "sleep_hours": "Asleep",
}

_SWITCH_LABELS = {
    "prints_may_run_overnight": "Prints may run overnight",
    "avoid_night_ends": "Avoid prints that end at night",
    "fewer_loads": "Change spools less often",
    "avoid_leftovers": "Avoid small leftovers",
}

# Label and unit. Durations are stored in seconds and written in minutes.
_NUMBER_LABELS = {
    "finish_later_s": ("Finish later to save a visit", "min"),
    "swap_time_s": ("Time for a swap", "min"),
    "extra_percent": ("Extra on top of the estimate", "%"),
    "extra_g": ("Plus a fixed amount", "g"),
    "weigh_old_after_days": ("Call a weighing old after", "days"),
}


def unit_of(field: str) -> str | None:
    """The unit of the value as it is stored."""
    if field.endswith("_s"):
        return "s"

    return _NUMBER_LABELS[field][1] if field in _NUMBER_LABELS else None


# --- Settings -------------------------------------------------------------------------------------


def settings_sentence(after: PlannerValues, changed: list[str]) -> Wording:
    """``changed`` are the fields that read differently, at least one."""
    if all(field in SWAP_HOURS for field in changed):
        what = "swap hours"

        return t"Changed your {what}"

    if changed == [SLEEP_HOURS]:
        what = "sleep hours"

        return t"Changed your {what}"

    if len(changed) > 1:
        settings = counted(len(changed), "setting")

        return t"Changed {settings}"

    field = changed[0]

    if field in _SWITCH_LABELS:
        label = _SWITCH_LABELS[field]
        state = "on" if getattr(after, field) else "off"

        return t'Turned "{label}" {state}'

    label = _NUMBER_LABELS[field][0]

    return t'Changed "{label}"'


def settings_detail(before: PlannerValues, after: PlannerValues, changed: list[str]) -> str:
    """One line per field, old to new."""
    # Only with one setting does the sentence already name it.
    is_named = len(changed) > 1

    return " ".join(
        setting_line(field, getattr(before, field), getattr(after, field), is_named=is_named)
        for field in changed
    )


def setting_line(field: str, old: Any, new: Any, *, is_named: bool) -> str:
    """Hours always have their name."""
    if field in _HOURS_LABELS:
        return f"{_HOURS_LABELS[field]}: {_hours(old)}, now {_hours(new)}."

    if field in _SWITCH_LABELS:
        if is_named:
            return f"{_SWITCH_LABELS[field]} {_on_off(old)} to {_on_off(new)}."

        return f"{_on_off(old).capitalize()} to {_on_off(new)}."

    label = f"{_NUMBER_LABELS[field][0]} " if is_named else ""

    return f"{label}{_number(field, old)} to {_number(field, new)}."


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def _number(field: str, value: Any) -> str:
    unit = _NUMBER_LABELS[field][1]

    if unit == "min":
        return f"{value // 60} min"

    if unit == "g":
        return amount(value)

    if unit == "days":
        return counted(value, "day")

    return f"{format(value.normalize(), 'f')} %"


def _hours(value: HourLine | tuple[HourLine, ...] | None) -> str:
    if value is None:
        return "not set"

    lines = (value,) if isinstance(value, HourLine) else value

    return " and ".join(f"{line.start} to {line.end}" for line in lines) or "none"


# --- Dates ----------------------------------------------------------------------------------------


def dates_sentence(wanted: DateValues) -> Wording:
    first = _day(wanted.first_day)
    last = _day(wanted.last_day)

    return t"Added dates: {first} to {last}"


def dates_changed_sentence(verb: str) -> Wording:
    """ "Changed dates" or "Removed dates"."""
    return t"{verb} dates"


def dates_detail(wanted: DateValues) -> str:
    if wanted.kind is DateKind.AWAY:
        return "Away."

    return f"Home, {wanted.from_time} to {wanted.until_time}."


def _day(day: date) -> str:
    """``24 January``, with the year when it is another one."""
    this_year = utc_now().astimezone(local_timezone()).year
    year = "" if day.year == this_year else f" {day.year}"

    return f"{day.day} {day:%B}{year}"
