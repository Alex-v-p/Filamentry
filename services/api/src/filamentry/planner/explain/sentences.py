"""The sentences about a plan: fixed templates that are filled in here (docs/design/D5.md, "Written
sentences"). AI writes none of them. Parts that are zero or the same are left out."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from filamentry.core.clock import local_timezone
from filamentry.core.quantities import ceil_grams, format_decimal
from filamentry.planner.explain.names import PlanNames, joined
from filamentry.planner.plan_contracts import (
    Cause,
    CauseCode,
    LeftOut,
    PlanLeftOutReason,
    PlanRun,
    PlanTotals,
    StoredPlan,
)

_MINUTE_S = 60
_HOUR_S = 60 * _MINUTE_S
_DAYS_WITHOUT_DATE = 7


# --- Times ----------------------------------------------------------------------------------------


def duration_text(seconds: int) -> str:
    """ "14 h", "2 h 49 min", "16 min". Rounded to whole minutes."""
    minutes = (seconds + _MINUTE_S // 2) // _MINUTE_S
    hours, rest = divmod(minutes, 60)
    parts = [f"{hours} h"] if hours else []

    if rest or not hours:
        parts.append(f"{rest} min")

    return " ".join(parts)


def day_and_time(moment: datetime, now: datetime) -> str:
    """ "Monday at 09:49"; from the eighth day after today with its date."""
    zone = local_timezone()
    local = moment.astimezone(zone)
    is_far = (local.date() - now.astimezone(zone).date()).days > _DAYS_WITHOUT_DATE
    day = f"{local:%A} {local.day} {local:%B}" if is_far else f"{local:%A}"

    return f"{day} at {local:%H:%M}"


def _part_of_day(moment: datetime) -> str:
    local = moment.astimezone(local_timezone())
    part = "morning" if local.hour < 12 else "afternoon" if local.hour < 18 else "evening"

    return f"{local:%A} {part}"


def grams_text(grams: Decimal) -> str:
    return f"{format_decimal(ceil_grams(grams))} g"


# --- Titles ---------------------------------------------------------------------------------------


def title_of(causes: Sequence[Cause]) -> str:
    """A plan is called after its cause. More causes: the first, "and 2 more"."""
    if not causes:
        return "Calculated again"

    first = _title(causes[0])

    return first if len(causes) == 1 else f"{first} and {len(causes) - 1} more"


def cause_line(causes: Sequence[Cause]) -> str:
    """Every cause, under the title."""
    return " · ".join(_title(cause) for cause in causes) or "Calculated again"


def _title(cause: Cause) -> str:
    facts = cause.facts
    plate = facts.get("plate_name")

    match cause.code:
        case CauseCode.FIRST_PLAN:
            return "First plan"
        case CauseCode.MODEL_ADDED:
            name = facts.get("project_name") or plate
            return f"Add {name}" if name else "Models added"
        case CauseCode.PINNED if plate and facts.get("place") is not None:
            return f"{plate} pinned to place {facts['place']}"
        case CauseCode.LEFT_OUT if plate:
            return f"{plate} left out"
        case CauseCode.PROJECT_FIRST if facts.get("project_name"):
            return f"{facts['project_name']} first"
        case CauseCode.PRINT_FAILED if plate:
            return f"After {plate} failed"
        case CauseCode.DID_NOT_FIT if plate:
            return f"{plate} didn't fit"
        case CauseCode.PRINT_AGAIN if plate:
            return f"{plate} again"
        case CauseCode.SPOOL_WEIGHED if facts.get("spool_label"):
            return f"New weight for {facts['spool_label']}"
        case CauseCode.SPOOL_ADDED if facts.get("spool_label"):
            return f"Add {facts['spool_label']}"
        case CauseCode.NEW_FIGURES if plate:
            return f"New estimate for {plate}"
        case CauseCode.NEW_REVISION if plate:
            return f"New version of {plate}"
        case CauseCode.DEADLINE if facts.get("project_name"):
            return f"Deadline for {facts['project_name']}"
        case CauseCode.PLATES_CHANGED:
            return f"{plate} changed" if plate else "Plates changed"
        case CauseCode.RULES:
            return str(facts.get("rule") or "New rules")
        case CauseCode.NIGHTS:
            return str(facts.get("rule") or "Other nights")
        case CauseCode.VISIT_MISSED:
            return "After a missed visit"
        case CauseCode.EARLIER_VERSION:
            number = facts.get("number")
            return f"The order of version {number}" if number else "An earlier order"
        case _:
            return "Calculated again"


# --- Headlines ------------------------------------------------------------------------------------


def end_headline(totals: PlanTotals, now: datetime) -> str:
    if totals.last_print_ends_at is None:
        return "The end of the plan is unknown"

    return f"The last print ends {day_and_time(totals.last_print_ends_at, now)}"


def compared_headline(before: PlanTotals, now: PlanTotals) -> str:
    """K10: "Off the bed 14 h earlier, one visit fewer"."""
    if before.off_bed_at is None or now.off_bed_at is None:
        return "The end of the plan is unknown"

    later_s = int((now.off_bed_at - before.off_bed_at).total_seconds())
    visits = None if before.visits is None or now.visits is None else now.visits - before.visits
    end = (
        f"{duration_text(abs(later_s))} {'later' if later_s > 0 else 'earlier'}"
        if abs(later_s) >= _MINUTE_S
        else "at the same time"
    )

    if end == "at the same time" and visits == 0:
        return "Same end, other spools"

    return f"Off the bed {end}{'' if not visits else f', {_visits_text(visits)}'}"


def _visits_text(difference: int) -> str:
    number = abs(difference)
    what = "one visit" if number == 1 else f"{number} visits"

    return f"{what} {'more' if difference > 0 else 'fewer'}"


def left_out_text(names: PlanNames, run: PlanRun, left_out: LeftOut) -> str:
    """The words of its row (K61), as a sentence about the plate."""
    plate = names.text(run)
    spool = None if left_out.spool_id is None else names.stock.get(left_out.spool_id)
    label = "A spool" if spool is None else spool.label

    match left_out.reason:
        case PlanLeftOutReason.TOO_LITTLE_FILAMENT if left_out.short_g is not None:
            least = "at least " if left_out.at_least else ""
            return f"{label} is {least}{grams_text(left_out.short_g)} short for {plate}"
        case PlanLeftOutReason.TOO_LITTLE_FILAMENT:
            return f"No spool has enough for {plate}"
        case PlanLeftOutReason.SPOOL_IN_USE:
            return f"{label} is in use, so {plate} isn't planned"
        case PlanLeftOutReason.SPOOL_NOT_WEIGHED:
            return f"{label} waits for a weight, so {plate} isn't planned"
        case PlanLeftOutReason.NO_SPOOL:
            colour = _colour_of(names, run, left_out)
            return f"No {colour}spool for {plate}"
        case PlanLeftOutReason.NO_ESTIMATE:
            return f"{plate} has no estimate"
        case PlanLeftOutReason.OLD_ESTIMATE:
            return f"{plate} has an old estimate"
        case PlanLeftOutReason.NEEDS_NEW_SLICE:
            return f"{plate} needs a new slice"
        case PlanLeftOutReason.NOT_CONFIRMED:
            return f"{plate} has an estimate you haven't confirmed"
        case PlanLeftOutReason.DEADLINE:
            return f"{plate} doesn't fit before the deadline"
        case PlanLeftOutReason.WAITS_FOR_PLATE:
            before = None
            if left_out.waits_for_run_id is not None:
                before = names.run(left_out.waits_for_run_id)
            return f"{plate} waits for {'another plate' if before is None else names.text(before)}"
        case PlanLeftOutReason.NOT_FOUND:
            return f"No place was found for {plate} in time"
        case _:
            return f"{plate} is left out by you"


def _colour_of(names: PlanNames, run: PlanRun, left_out: LeftOut) -> str:
    plate = names.plates.get(run.plate_id)
    colours = [
        one.colour_name
        for one in (() if plate is None else plate.channels)
        if one.channel == left_out.channel and one.colour_name
    ]

    return f"{colours[0].lower()} " if colours else ""


# --- Why plates move ------------------------------------------------------------------------------

# D5: pin, hours, failure, new estimate, spool, added project.
_ORDER_OF_CAUSES = (
    CauseCode.PINNED,
    CauseCode.RULES,
    CauseCode.NIGHTS,
    CauseCode.PRINT_FAILED,
    CauseCode.DID_NOT_FIT,
    CauseCode.NEW_FIGURES,
    CauseCode.NEW_REVISION,
    CauseCode.SPOOL_WEIGHED,
    CauseCode.SPOOL_ADDED,
    CauseCode.MODEL_ADDED,
)


def why_plates_move(names: PlanNames, before: StoredPlan, now: StoredPlan) -> list[str]:
    """One sentence per cause, then what the others do."""
    old = {run.run_id: run for run in before.runs if run.place is not None}
    new = [run for run in now.runs if run.place is not None and not run.had_started]
    sentences: list[str] = []

    for code in _ORDER_OF_CAUSES:
        for cause in now.causes:
            if cause.code is code:
                sentence = _why(names, cause, before, now)
                sentences += [sentence] if sentence else []

    kept = [run for run in new if run.run_id in old]
    shifts = [
        (run.starts_at - earlier.starts_at).total_seconds()
        for run in kept
        if run.starts_at is not None and (earlier := old[run.run_id]).starts_at is not None
    ]
    stays = [
        run
        for run in kept
        if (run.place, run.starts_at) == (old[run.run_id].place, old[run.run_id].starts_at)
    ]

    if any(shift < 0 for shift in shifts):
        sentences.append("The others move up around it.")
    elif any(shift > 0 for shift in shifts):
        sentences.append("The others move back.")

    if stays and len(stays) < len(kept):
        numbers = [names.plate(run).number or names.text(run) for run in stays]
        one = len(numbers) == 1
        what = "Plate" if one else "Plates"
        sentences.append(f"{what} {joined(numbers)} {'stays' if one else 'stay'}.")

    return sentences


def _why(names: PlanNames, cause: Cause, before: StoredPlan, now: StoredPlan) -> str | None:
    facts = cause.facts
    plate = facts.get("plate_name")

    match cause.code:
        case CauseCode.PINNED:
            return _why_pinned(names, cause, before, now)
        case CauseCode.RULES | CauseCode.NIGHTS:
            return "The plan follows your new rules."
        case CauseCode.PRINT_FAILED if plate:
            return f"{plate} failed and has to be printed again."
        case CauseCode.DID_NOT_FIT if plate:
            return f"{plate} didn't fit and has to be printed again."
        case CauseCode.NEW_FIGURES if plate:
            return f"{plate} has a new estimate."
        case CauseCode.NEW_REVISION if plate:
            return f"{plate} has a new version."
        case CauseCode.SPOOL_WEIGHED if facts.get("spool_label"):
            return f"{facts['spool_label']} has a new weight."
        case CauseCode.SPOOL_ADDED if facts.get("spool_label"):
            return f"{facts['spool_label']} was added."
        case CauseCode.MODEL_ADDED if facts.get("project_name"):
            return f"{facts['project_name']} was added."
        case _:
            return None


def _why_pinned(names: PlanNames, cause: Cause, before: StoredPlan, now: StoredPlan) -> str | None:
    """Which plate takes the slot, and where the one goes that had it."""
    pinned = next((run for run in now.runs if str(run.run_id) == cause.facts.get("run_id")), None)

    if pinned is None or pinned.place is None or pinned.starts_at is None:
        return None

    sentence = f"{names.text(pinned)} takes the {_part_of_day(pinned.starts_at)} slot."
    had_it = next((run for run in before.runs if run.place == pinned.place), None)
    moved = (
        None
        if had_it is None or had_it.run_id == pinned.run_id
        else next((run for run in now.runs if run.run_id == had_it.run_id), None)
    )

    if moved is None or moved.place is None:
        return sentence

    is_last = moved.place == max(run.place or 0 for run in now.runs)
    where = "last" if is_last else f"to place {moved.place}"

    return f"{sentence} {names.text(moved)} had it and now goes {where}."


# --- Nights ---------------------------------------------------------------------------------------


def nights_headline(fastest_off: datetime | None, quiet_off: datetime | None) -> str:
    """Compares the first column with the second by the moment off the bed."""
    if fastest_off is None or quiet_off is None:
        return "No finishes at night isn't possible" if quiet_off is None else "Nights compared"

    later = quiet_off - fastest_off

    if later < timedelta(minutes=1):
        return "No finishes at night costs nothing"

    return f"No finishes at night costs {duration_text(int(later.total_seconds()))}"
