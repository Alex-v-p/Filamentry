"""The calendar file with the visits of the accepted plan (D5, "Calendar file").

The key of an entry is made from the plan and the first plate it starts, so a new download replaces
the old entries. No weights of spools and no addresses in it.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.planner.follow.facts import PlanNow, read_plan_now
from filamentry.planner.follow.filament import PlanFilament
from filamentry.planner.follow.forecast import forecast_of
from filamentry.planner.follow.names import Names
from filamentry.planner.follow.rows import PlanRows
from filamentry.planner.follow.times import visit_views
from filamentry.planner.follow.words import clock_time
from filamentry.planner.plan_contracts import PlanRefusal
from filamentry.planner.schemas_plan import (
    PlannedLineView,
    PlateView,
    SpoolInPlan,
    VisitStepView,
    VisitView,
)

_AT_LEAST = timedelta(minutes=15)
_LINE_BYTES = 75


@dataclass(frozen=True)
class CalendarFile:
    name: str
    text: str  # iCalendar, with times in UTC


def calendar_file(session: Session) -> CalendarFile:
    """One entry per visit. ConflictError ``no_accepted_plan`` without one."""
    now = read_plan_now(session)

    if now is None:
        raise ConflictError("There is no accepted plan.", code=PlanRefusal.NO_ACCEPTED_PLAN)

    forecast = forecast_of(now)
    names = Names(now)
    rows = PlanRows(now, forecast, names, PlanFilament(now))
    views = visit_views(now, forecast, rows)
    lasts = [visit.last_action_at for visit in forecast.visits]
    entries = [
        line
        for view, last_action_at in zip(views, lasts, strict=True)
        for line in _entry(now, view, last_action_at)
    ]
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Filamentry//Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        *entries,
        "END:VCALENDAR",
    ]

    return CalendarFile(
        name=f"{_file_name(now, names)}-visits.ics",
        text="".join(f"{_folded(line)}\r\n" for line in lines),
    )


# --- One visit ------------------------------------------------------------------------------------


def _entry(now: PlanNow, view: VisitView, last_action_at: datetime) -> list[str]:
    starts_at = view.steps[0].at
    ends_at = max(last_action_at, starts_at + _AT_LEAST)
    started = [step.starts for step in view.steps if step.starts is not None]
    key = started[0].run_id if started else "last"
    stamp = utc_now()

    return [
        "BEGIN:VEVENT",
        f"UID:{now.plan.plan_id}-{key}@filamentry",
        f"DTSTAMP:{_utc(stamp)}",
        # A higher number replaces the entry of an earlier download.
        f"SEQUENCE:{int(stamp.timestamp()) // 60}",
        f"DTSTART:{_utc(starts_at)}",
        f"DTEND:{_utc(ends_at)}",
        f"SUMMARY:{_escaped(_title(view, started))}",
        f"DESCRIPTION:{_escaped(chr(10).join(_steps(view)))}",
        "END:VEVENT",
    ]


def _title(view: VisitView, started: list[PlateView]) -> str:
    if started:
        others = f" and {len(started) - 1} more" if len(started) > 1 else ""
        title = f"Swap plates: {_called(started[0])}{others}"
    else:
        title = "Take off the last one"

    return f"{title} (tentative)" if view.is_tentative else title


def _steps(view: VisitView) -> list[str]:
    """What to do, in order, with the moment before the first thing of each swap."""
    found = []

    for step in view.steps:
        moment = clock_time(step.at)
        when = f"About {moment} (tentative)" if step.is_tentative else moment
        found.append(f"{when}: {', then '.join(_acts(step))}")

    return found


def _acts(step: VisitStepView) -> list[str]:
    acts = []

    if step.takes_off is not None:
        acts.append(f"take off {_called(step.takes_off)}")

    if step.checks_fit_of is not None:
        acts.append(f"check the fit of {_called(step.checks_fit_of)}")

    acts += [_slot_act(line) for line in step.lines if _needs_loading(line)]

    if step.starts is not None:
        acts.append(f"start {_called(step.starts)} in OrcaSlicer")

    return acts or ["take off the last one"]


def _needs_loading(line: PlannedLineView) -> bool:
    return line.spool is not None and line.slot is not None and not line.slot_is_loaded


def _slot_act(line: PlannedLineView) -> str:
    """The words of D5, "What the slot line says"."""
    assert line.spool is not None  # noqa: S101 - only for a colour that has one
    spool = _coded(line.spool)

    if line.takes_out is not None:
        return f"take {_coded(line.takes_out)} out of slot {line.slot}, load {spool}"

    if line.slot_is_unknown:
        return f"check that slot {line.slot} is empty, then load {spool}"

    return f"load {spool} in slot {line.slot}"


def _coded(spool: SpoolInPlan) -> str:
    return spool.label if spool.code is None else f"{spool.label} {spool.code}"


def _called(plate: PlateView) -> str:
    name = plate.name or plate.number or "a plate"

    return f"{name}, copy {plate.copy_number}" if plate.has_copies else name


# --- The format -----------------------------------------------------------------------------------


def _file_name(now: PlanNow, names: Names) -> str:
    project_ids = {run.project_id for run in now.plan.runs}

    if len(project_ids) != 1:
        return "plan"

    [project_id] = project_ids
    name = names.project(project_id) or "plan"
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()

    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "plan"


def _utc(moment: datetime) -> str:
    """Cut to the minute, as everywhere on the page."""
    return f"{moment.astimezone(UTC):%Y%m%dT%H%M00Z}"


def _escaped(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")

    return escaped.replace("\r", "").replace("\n", "\\n")


def _folded(line: str) -> str:
    """At most 75 bytes per line, never cut inside a character."""
    pieces = [""]

    for character in line:
        if len((pieces[-1] + character).encode()) > _LINE_BYTES:
            pieces.append(" ")

        pieces[-1] += character

    return "\r\n".join(pieces)
