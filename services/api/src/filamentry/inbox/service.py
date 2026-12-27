"""The inbox: alerts with the present names of what they are about, in the order of the page.

Reads only. Rules about alerts are in ``alerts``; here is what one row, or one alert that is opened,
shows (docs/design/D7.md, "Inbox order" and "Review").
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import (
    PERIOD_CATEGORIES,
    AlertCategory,
    AlertCode,
    AlertKind,
    AlertRecord,
    AlertSearch,
    CameraProblem,
    KeptPicture,
)
from filamentry.core.clock import local_timezone
from filamentry.core.errors import InvalidInputError
from filamentry.inbox.names import Things, alerts_with_words, things_of
from filamentry.inbox.outcomes import outcome_of
from filamentry.inbox.schemas import (
    InboxAction,
    InboxAnswer,
    InboxDetail,
    InboxGap,
    InboxGroup,
    InboxKindCount,
    InboxPage,
    InboxPeriod,
    InboxPicture,
    InboxRow,
    InboxStatus,
    InboxSubject,
    InboxWhen,
    PrinterKnows,
    PrintOfAlert,
    RelatedAlert,
)
from filamentry.printer import service as printer
from filamentry.printer.contracts import OwnerResult, PrinterInAlert, PrintInAlert

_LAST_DAYS = {InboxWhen.DAYS_7: 7, InboxWhen.DAYS_30: 30}

# The owner said how the print went, or can.
_PRINT_ENDS = {
    AlertCategory.PRINTER_FAILURE: InboxAction.NOTE_RESULT,
    AlertCategory.PRINT_FINISHED: InboxAction.CONFIRM_PRINT,
    AlertCategory.PRINT_ENDED_UNKNOWN: InboxAction.SAY_HOW_IT_WENT,
    AlertCategory.PRINT_CANCELLED: InboxAction.ENTER_FILAMENT,
}

_ACTIONS = {
    AlertCategory.VISUAL_FAILURE: InboxAction.REVIEW,
    AlertCategory.NEEDS_ATTENTION: InboxAction.OPEN_PRINTER,
    AlertCategory.TEMPERATURE: InboxAction.OPEN_PRINTER,
    AlertCategory.CAMERA_INTERRUPTED: InboxAction.CONNECTION_DETAILS,
    AlertCategory.TELEMETRY_INTERRUPTED: InboxAction.CONNECTION_DETAILS,
    AlertCategory.FINISH_SHIFTED: InboxAction.OPEN_PLAN,
    AlertCategory.VISIT_MOVED: InboxAction.OPEN_PLAN,
}

_ACTIONS_ABOUT_FILAMENT = {
    AlertCode.SPOOL_SHORT: InboxAction.SEE_FIXES,
    AlertCode.WEIGH_SPOOL: InboxAction.WEIGH_SPOOL,
    AlertCode.ROOM_IN_PLAN: InboxAction.SEE_NEW_PLAN,
}

# How the rest closed: by itself, or because nobody watches any more.
_CLOSED = {
    "monitoring_paused": InboxStatus.PAUSED_WATCHING,
    "no_longer_watched": InboxStatus.NO_LONGER_WATCHED,
}

_CAMERA_PROBLEMS = frozenset(problem.value for problem in CameraProblem)

# At most this many parts of a print are linked, as many as its name mentions.
_NAMED_PARTS = 3


def page(
    session: Session,
    *,
    kinds: tuple[AlertKind, ...],
    when: InboxWhen,
    first_day: date | None,
    last_day: date | None,
    to_look_at: bool,
    text: str,
    limit: int,
    offset: int,
) -> InboxPage:
    if first_day is not None and last_day is not None and last_day < first_day:
        raise InvalidInputError("The last day is before the first one.", code="days_reversed")

    has_own_days = first_day is not None or last_day is not None
    matching = alerts_with_words(session, text)
    is_today = when is InboxWhen.TODAY and not has_own_days
    is_grouped = is_today and not kinds and matching is None
    found = alerts.find(
        session,
        AlertSearch(
            kinds=kinds,
            today=is_today,
            last_days=None if has_own_days else _LAST_DAYS.get(when),
            first_day=first_day,
            last_day=last_day,
            to_look_at=to_look_at,
            matching=matching,
            is_grouped=is_grouped,
            limit=limit,
            offset=offset,
        ),
    )
    things = things_of(session, found.alerts)
    printers = _Printers(session)

    return InboxPage(
        items=[_row(alert, things, printers) for alert in found.alerts],
        total=found.total,
        limit=limit,
        offset=offset,
        has_groups=is_grouped,
        kind_counts=[
            InboxKindCount(kind=kind, count=count, is_muted=kind in found.muted_kinds)
            for kind, count in found.kind_counts.items()
        ],
        to_look_at_count=found.to_look_at_count,
        all_count=found.all_count,
        new_count=found.new_count,
        failures_while_muted=found.failures_while_muted,
        period_total=found.period_total,
        has_any=found.has_any,
        as_of=found.as_of,
    )


class _Printers:
    """What each printer last said, asked once per page."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._known: dict[UUID, PrinterInAlert | None] = {}

    def of(self, alert: AlertRecord) -> PrinterInAlert | None:
        if alert.printer_id is None:
            return None

        if alert.printer_id not in self._known:
            self._known[alert.printer_id] = printer.printer_in_alert(
                self._session, alert.printer_id
            )

        return self._known[alert.printer_id]


# --- One row --------------------------------------------------------------------------------------


def _row(alert: AlertRecord, things: Things, printers: _Printers) -> InboxRow:
    title, text = _words(alert, things)
    subjects = _subjects(alert, things)
    is_result_known = _result_of(alert, things) is not None
    action = _action(alert, is_result_known=is_result_known)
    newest = _newest_picture(alert)

    return InboxRow(
        id=alert.id,
        kind=alert.kind,
        category=alert.category,
        problem=_problem(alert),
        title=title,
        text=_as_of_last_status(alert, text, things, printers),
        group=InboxGroup(alert.group),
        status=_status(alert),
        outcome=outcome_of(
            alert,
            printers.of(alert),
            is_result_known=is_result_known or alert.is_result_noted,
        ),
        action=action,
        action_subject=_action_subject(action, subjects),
        started_at=alert.started_at,
        is_today=alert.is_today,
        is_new=alert.is_new,
        is_to_look_at=alert.is_to_look_at,
        is_demo=alert.simulated,
        periods=alert.periods,
        attempt_id=alert.attempt_id,
        subjects=subjects,
        picture=None if newest is None else _picture(newest),
    )


def _words(alert: AlertRecord, things: Things) -> tuple[str, str]:
    if alert.facts is None:
        return alert.title, alert.text

    return alerts.words_of(alert.facts, things.names_of(alert))


def _as_of_last_status(alert: AlertRecord, text: str, things: Things, printers: _Printers) -> str:
    """While a print runs, a text about the printer never says more than its last status (C40)."""
    known = printers.of(alert)
    a_print = _print_of(alert, things)

    if known is None or known.reported_at is None or a_print is None or not a_print.is_running:
        return text

    at = _clock_time(known.reported_at)

    if alert.category is AlertCategory.VISUAL_FAILURE and alert.answer is None:
        return f"{text} {_printer_reports(known, at)}".rstrip()

    if alert.is_closed or known.is_fresh:
        return text

    if alert.category is AlertCategory.TEMPERATURE and known.nozzle_c is not None:
        return f"{known.nozzle_c:.0f} °C in the last status, {at}. Unknown since then."

    if alert.category is AlertCategory.FINISH_SHIFTED:
        return f"Last known at {at}. {text}"

    return text


def _printer_reports(known: PrinterInAlert, at: str) -> str:
    if known.status is None:
        return ""

    if not known.is_fresh:
        progress = "" if known.progress_pct is None else f", {known.progress_pct:.0f} %"

        return f"At {at} the printer reported {known.status}{progress}."

    if known.status == "printing":
        return "The printer still reports that it's printing."

    return f"The printer reports: {known.status}."


def _clock_time(at: datetime) -> str:
    return f"{at.astimezone(local_timezone()):%H:%M}"


def _problem(alert: AlertRecord) -> CameraProblem | None:
    code = None if alert.facts is None else alert.facts.code.value

    return CameraProblem(code) if code in _CAMERA_PROBLEMS else None


def _status(alert: AlertRecord) -> InboxStatus:
    if alert.is_muted:
        return InboxStatus.MUTED

    if alert.answer is not None:
        return InboxStatus.SAW_IT_TOO if alert.answer == "confirmed" else InboxStatus.LOOKS_FINE

    if alert.is_result_noted:
        return InboxStatus.RESULT_NOTED

    if alert.is_closed:
        return _CLOSED.get(alert.closed_by or "", InboxStatus.CLOSED_BY_ITSELF)

    if alert.is_back:
        return InboxStatus.BACK

    if alert.is_to_look_at:
        return InboxStatus.TO_LOOK_AT

    if alert.category is AlertCategory.VISUAL_FAILURE:
        return InboxStatus.NOT_REVIEWED

    if alert.category in (AlertCategory.PRINT_FINISHED, AlertCategory.PRINT_ENDED_UNKNOWN):
        return InboxStatus.TO_CONFIRM

    return InboxStatus.OPEN


def _print_of(alert: AlertRecord, things: Things) -> PrintInAlert | None:
    return things.prints.get(alert.attempt_id) if alert.attempt_id else None


def _result_of(alert: AlertRecord, things: Things) -> str | None:
    """What the owner noted about its print, whatever the alert is about. "Don't know yet" is no
    result."""
    a_print = _print_of(alert, things)

    if a_print is None or a_print.result == OwnerResult.UNKNOWN:
        return None

    return a_print.result


def _action(alert: AlertRecord, *, is_result_known: bool) -> InboxAction | None:
    if alert.category in _PRINT_ENDS:
        if alert.attempt_id is None:
            return None

        is_done = is_result_known or alert.is_result_noted

        return InboxAction.SHOW_PRINT if is_done else _PRINT_ENDS[alert.category]

    if alert.category is AlertCategory.LOW_STOCK:
        return None if alert.facts is None else _ACTIONS_ABOUT_FILAMENT.get(alert.facts.code)

    return _ACTIONS.get(alert.category)


def _action_subject(
    action: InboxAction | None, subjects: list[InboxSubject]
) -> InboxSubject | None:
    if action is None:
        return None

    is_about_spool = action in (InboxAction.WEIGH_SPOOL, InboxAction.SEE_FIXES)
    wanted = "spool" if is_about_spool else "attempt"

    return next((subject for subject in subjects if subject.kind == wanted), None)


def _subjects(alert: AlertRecord, things: Things) -> list[InboxSubject]:
    names = things.names_of(alert)
    found = []

    if alert.attempt_id is not None and names.print is not None:
        found.append(InboxSubject(kind="attempt", id=alert.attempt_id, name=names.print, code=None))

    a_print = _print_of(alert, things)

    if a_print is not None:
        for item in (*a_print.models, *a_print.parts[:_NAMED_PARTS]):
            if item.name:
                found.append(InboxSubject(kind=item.kind, id=item.id, name=item.name, code=None))

    spool = things.spools.get(alert.spool_id) if alert.spool_id else None

    if spool is not None:
        found.append(
            InboxSubject(kind="spool", id=spool.spool_id, name=spool.label, code=spool.code)
        )

    return found


def _newest_picture(alert: AlertRecord) -> KeptPicture | None:
    """Of the problem itself, not the one after it."""
    kept = [one for one in alert.pictures if one.gone_at is None and one.seen_by_finding]

    return kept[-1] if kept else None


def _picture(kept: KeptPicture) -> InboxPicture:
    return InboxPicture(
        id=kept.id,
        taken_at=kept.taken_at,
        score=kept.score,
        origin=kept.origin,
        is_after_alert=not kept.seen_by_finding,
        gone_at=kept.gone_at,
        gone_why=kept.gone_why,
    )


# --- One alert, opened ----------------------------------------------------------------------------


def detail(session: Session, alert_id: UUID) -> InboxDetail:
    found = alerts.details(session, alert_id)
    alert = found.alert
    related = [alert] if found.earlier is None else [alert, found.earlier]
    things = things_of(session, related)
    printers = _Printers(session)
    a_print = _print_of(alert, things)
    # What the printer says now is about the print that runs now, perhaps another one.
    is_about_now = alert.attempt_id is None or (a_print is not None and a_print.is_running)

    return InboxDetail(
        **_row(alert, things, printers).model_dump(),
        answer=None if alert.answer is None else InboxAnswer(alert.answer),
        shown_periods=_periods(alert),
        not_watched_from=alert.not_watched_from,
        facts=alert.evidence,
        pictures=[_picture(one) for one in alert.pictures],
        seen_in=alert.seen_in,
        pictures_kept_until=found.pictures_kept_until,
        pictures_in_trial=found.pictures_in_trial,
        found_by=_found_by(alert),
        printer=_printer_knows(printers.of(alert)) if is_about_now else None,
        print_of_alert=None
        if a_print is None
        else PrintOfAlert(
            state=a_print.state, ended_after=a_print.ended_after, ended_by=a_print.ended_by
        ),
        has_coverage=a_print is not None and alert.printer_id is not None,
        result_noted=_result_of(alert, things),
        earlier_alert=None
        if found.earlier is None
        else RelatedAlert(
            id=found.earlier.id,
            title=_words(found.earlier, things)[0],
            started_at=found.earlier.started_at,
        ),
    )


def _periods(alert: AlertRecord) -> list[InboxPeriod]:
    """Only four kinds come and go. For the others a new period just means that it became news."""
    if alert.category not in PERIOD_CATEGORIES:
        first, last = alert.stretches[0], alert.stretches[-1]

        return [InboxPeriod(started_at=first.began_at, ended_at=last.ended_at, unwatched=[])]

    return [
        InboxPeriod(
            started_at=stretch.began_at,
            ended_at=stretch.ended_at,
            unwatched=[
                InboxGap(began_at=began, ended_at=ended) for began, ended in stretch.unwatched
            ],
        )
        for stretch in alert.stretches
    ]


def _found_by(alert: AlertRecord) -> str | None:
    if alert.category is not AlertCategory.VISUAL_FAILURE:
        return None

    if alert.is_scripted:
        return "recording"

    if alert.evidence.get("sample_output"):
        return "sample"

    model = alert.evidence.get("model")

    return None if model is None else str(model)


def _printer_knows(known: PrinterInAlert | None) -> PrinterKnows | None:
    if known is None:
        return None

    return PrinterKnows(
        state=known.status,
        percent=None if known.progress_pct is None else round(known.progress_pct),
        reported_at=known.reported_at,
        is_fresh=known.is_fresh,
    )
