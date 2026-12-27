"""How the problem of an alert stands, for the words behind its row (D7, "Inbox order", C39).

Apart from what the owner did with it, which is its status. Only what was seen: without a status of
the printer, or without hours to compare with, nothing is claimed.
"""

from filamentry.alerts.contracts import PERIOD_CATEGORIES, AlertCategory, AlertCode, AlertRecord
from filamentry.inbox.schemas import InboxOutcome
from filamentry.printer.contracts import PrinterInAlert

_BY_ITSELF = "problem"

_REMINDER_ENDS = {
    "weighed": InboxOutcome.WEIGHED,
    "confirmed": InboxOutcome.CONFIRMED,
}

_ROOM_ENDS = {
    "planned": InboxOutcome.PLANNED,
    "kept_out": InboxOutcome.KEPT_OUT,
    "no_longer_fits": InboxOutcome.NO_LONGER_FITS,
}

_CONTACT_BACK = {
    AlertCategory.CAMERA_INTERRUPTED: InboxOutcome.CAMERA_BACK,
    AlertCategory.TELEMETRY_INTERRUPTED: InboxOutcome.STATUS_BACK,
}


def outcome_of(
    alert: AlertRecord, known: PrinterInAlert | None, *, is_result_known: bool
) -> InboxOutcome | None:
    """None: the status of the row says it all, or nobody knows."""
    # The owner closed it, or nobody watches any more: its status says so.
    if alert.is_closed and alert.closed_by != _BY_ITSELF:
        return None

    match alert.category:
        case AlertCategory.PRINTER_FAILURE:
            return None if is_result_known else InboxOutcome.RESULT_NOT_NOTED
        case AlertCategory.PRINT_CANCELLED:
            return InboxOutcome.CANCELLED
        case AlertCategory.LOW_STOCK:
            return _of_filament(alert)
        case AlertCategory.FINISH_SHIFTED | AlertCategory.VISIT_MOVED:
            return _of_finish(alert)
        case AlertCategory.TEMPERATURE if not alert.is_closed and not (known and known.is_fresh):
            return InboxOutcome.UNKNOWN_NOW
        case category if category in PERIOD_CATEGORIES:
            return _of_ended_period(alert) if alert.is_closed else _of_open_period(alert)
        case _:
            return None


def _of_open_period(alert: AlertRecord) -> InboxOutcome | None:
    # "Back, closes after 60 s without problems" is a status.
    if alert.is_back:
        return None

    if alert.category is AlertCategory.NEEDS_ATTENTION:
        return InboxOutcome.NEEDS_YOU

    if alert.category is AlertCategory.TEMPERATURE:
        return InboxOutcome.STILL_LOW

    return InboxOutcome.LOST_AGAIN if len(alert.stretches) > 1 else InboxOutcome.STILL_LOST


def _of_ended_period(alert: AlertRecord) -> InboxOutcome | None:
    if alert.category in _CONTACT_BACK:
        return _CONTACT_BACK[alert.category]

    if alert.category is AlertCategory.TEMPERATURE and alert.evidence.get("back_c") is not None:
        return InboxOutcome.NORMAL_AGAIN

    if alert.category is AlertCategory.NEEDS_ATTENTION and alert.evidence.get("went_on"):
        return InboxOutcome.WENT_ON

    # The print ended first, and nobody saw it become normal or go on.
    return InboxOutcome.PRINT_ENDED if alert.evidence.get("print_ended") else None


def _of_finish(alert: AlertRecord) -> InboxOutcome | None:
    if alert.is_closed:
        if "fits_at" in alert.evidence:
            return InboxOutcome.FITS_AGAIN

        return InboxOutcome.PRINT_ENDED if alert.evidence.get("print_ended") else None

    # Nobody compared it with the hours of the owner, so it isn't known whether it needs something.
    if alert.evidence.get("fits") is None:
        return None

    return (
        InboxOutcome.NO_ACTION_NEEDED if alert.evidence["fits"] else InboxOutcome.OUTSIDE_YOUR_HOURS
    )


def _of_filament(alert: AlertRecord) -> InboxOutcome | None:
    ended = alert.evidence.get("ended", "")

    match None if alert.facts is None else alert.facts.code:
        case AlertCode.SPOOL_SHORT:
            return InboxOutcome.FITS_AGAIN if alert.is_closed else InboxOutcome.DOES_NOT_FIT
        case AlertCode.WEIGH_SPOOL:
            return _REMINDER_ENDS.get(ended, InboxOutcome.YOUR_REMINDER)
        case AlertCode.ROOM_IN_PLAN:
            return _ROOM_ENDS.get(ended, InboxOutcome.NO_ACTION_NEEDED)
        case _:
            return None
