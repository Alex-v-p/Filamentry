"""Is something wrong with this print? Gathers the facts; ``print_check_rules`` picks the title.

No model is asked about the print itself and none writes about it: the numbers are those of the
coverage, the alerts and the printer's status. Everything here only reads.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.ai import detection_page, detection_print, detection_status, print_check_rules
from filamentry.ai.contracts import DetectionSource, MissReason
from filamentry.ai.detection_status import CheckedCoverage
from filamentry.ai.print_check_rules import (
    CameraFacts,
    Handling,
    PossibleProblem,
    PrintCheckFacts,
    PrinterSays,
)
from filamentry.ai.schemas_ask import AnswerLink, CheckedProblem, PrintCheckOut, PrinterReport
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertRecord
from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.printer import attempts, header_status
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, PrinterStatus
from filamentry.printer.schemas import HeaderState, HeaderStatus

_ANSWERS = {"confirmed": Handling.SAW_IT_TOO, "dismissed": Handling.LOOKS_FINE}


@dataclass(frozen=True)
class _Problem:
    alert_id: UUID
    found: PossibleProblem


def check_print(session: Session, attempt_id: UUID | None) -> PrintCheckOut:
    """``attempt_id`` None: the print that runs, else the last one."""
    status = header_status.current(session)
    followed = _followed_print(session)
    asked = attempt_id or followed
    found = None if asked is None else detection_status.print_coverage(session, asked)
    facts = None if found is None else found.facts
    is_about_ended = attempt_id is not None and facts is not None and facts.has_ended

    # An older print has its own page, and nothing that the printer does now says something of it.
    if attempt_id is not None and attempt_id != followed and facts is not None:
        is_about_ended = True

    now = _now(status, found)
    problems = _problems(session, found)
    newest_picture_at = _newest_picture_at(session, found, is_over=is_about_ended)
    camera = CameraFacts(
        newest_picture_at=newest_picture_at,
        is_frozen=_is_frozen(found),
        checked=0 if found is None else found.coverage.checked,
        last_checked_at=None if found is None else found.coverage.last_checked_at,
        reached_without_alert=0 if found is None else found.coverage.reached_without_alert,
    )
    says = _printer_says(session, status)
    result = print_check_rules.print_check(
        PrintCheckFacts(
            now=now,
            is_printer_connected=status is not None,
            printer_says=says,
            last_status_at=None if status is None else status.last_status_at,
            camera=camera,
            problems=tuple(one.found for one in problems),
            is_about_ended_print=is_about_ended,
            ended_print_failed=is_about_ended and _has_failed(session, asked),
        )
    )
    alert_ids = {id(one.found): one.alert_id for one in problems}

    def shown(found_ones: tuple[PossibleProblem, ...]) -> list[CheckedProblem]:
        return [
            CheckedProblem(
                kind=one.kind,
                alert_id=alert_ids[id(one)],
                last_seen_at=one.last_seen_at,
                handling=one.handling,
                is_in_newest_check=one.is_in_newest_check,
            )
            for one in found_ones
        ]

    return PrintCheckOut(
        title=result.title,
        about=_about(found),
        picture_taken_at=newest_picture_at,
        has_picture=newest_picture_at is not None and _has_picture(session, found),
        printer=PrinterReport(
            says=says,
            last_status_at=None if status is None else status.last_status_at,
            is_fresh=result.is_status_fresh,
            percent=_percent(session, status),
            ended_at=None if facts is None else facts.ended_at,
        ),
        coverage=(
            None if found is None else detection_page.coverage_of(session, found.facts.attempt_id)
        ),
        open_problems=shown(result.open_problems),
        earlier_problems=shown(result.earlier_problems),
        may_say_nothing_unusual=result.may_say_nothing_unusual,
        nothing_new_since=result.nothing_new_since,
        not_checked_since=result.not_checked_since,
    )


def is_sample_print(session: Session, attempt_id: UUID | None) -> bool:
    """Whether the question is about the recording, which is all that the sample AI knows."""
    asked = attempt_id or _followed_print(session)

    if asked is None:
        return True

    answers = printer.print_answers(session, [asked]).get(asked)

    return answers is not None and answers.simulated


def _followed_print(session: Session) -> UUID | None:
    """Of the source that is on. An own print never answers a question about the recording."""
    source = printer.source_state(session)

    if source.printer_id is None:
        return None

    for attempt in printer.active_attempts(session):
        if attempt.printer_id == source.printer_id:
            return attempt.attempt_id

    is_demo = printer.get_printer(session, source.printer_id).simulated
    ended = detection_print.ended_prints(session, is_demo=is_demo, limit=1)

    return ended[0] if ended else None


def _now(status: HeaderStatus | None, found: CheckedCoverage | None) -> datetime:
    """On the clock of the printer. The status counts first: its age decides the title."""
    if status is not None:
        return status.now

    return utc_now() if found is None else found.facts.now


# ── The printer ─────────────────────────────────────────────────────────────────────────────────
def _printer_says(session: Session, status: HeaderStatus | None) -> PrinterSays:
    if status is None:
        return PrinterSays.UNKNOWN

    if status.watching_paused:
        return PrinterSays.NOT_WATCHING

    if status.printer_id is None or status.last_status_at is None:
        return PrinterSays.CONNECTING

    # The header calls a failed print "idle": its failure is a line of its own there.
    if _signal(session, status.printer_id, "status") == PrinterStatus.FAILED:
        return PrinterSays.FAILED

    return {
        HeaderState.PRINTING: PrinterSays.PRINTING,
        HeaderState.PREPARING: PrinterSays.PRINTING,
        HeaderState.PAUSED: PrinterSays.PAUSED,
        HeaderState.IDLE: PrinterSays.IDLE,
        HeaderState.UNRECOGNISED: PrinterSays.UNKNOWN,
    }[status.state]


def _percent(session: Session, status: HeaderStatus | None) -> int | None:
    """The last one it reported, also when that is old: it stands beside the time of the status."""
    if status is None or status.printer_id is None:
        return None

    value = _signal(session, status.printer_id, "progress")

    return None if value is None else int(float(str(value)))


def _signal(session: Session, printer_id: UUID, name: str) -> object:
    row = printer.get_printer(session, printer_id)

    return (row.signals.get(name) or {}).get("value")


def _has_failed(session: Session, attempt_id: UUID | None) -> bool:
    if attempt_id is None:
        return False

    return attempts.get_attempt(session, attempt_id).state == AttemptState.FAILED


# ── The camera ──────────────────────────────────────────────────────────────────────────────────
def _newest_picture_at(
    session: Session, found: CheckedCoverage | None, *, is_over: bool
) -> datetime | None:
    """Of this print only. A picture from before it, or from after its end, says nothing of it."""
    if found is None:
        return None

    facts = found.facts
    frame = printer.latest_frame(session, facts.printer_id)
    began_at = facts.started_at or facts.first_status_at
    last_checked = found.coverage.last_checked_at

    if frame is None or frame.received_at < began_at:
        return last_checked

    if (is_over or facts.has_ended) and frame.received_at > (
        facts.ended_at or facts.last_status_at
    ):
        return last_checked

    return frame.received_at


def _has_picture(session: Session, found: CheckedCoverage | None) -> bool:
    if found is None:
        return False

    frame = printer.latest_frame(session, found.facts.printer_id)

    return frame is not None and frame.received_at == _newest_picture_at(
        session, found, is_over=found.facts.has_ended
    )


def _is_frozen(found: CheckedCoverage | None) -> bool:
    if found is None or not found.looks:
        return False

    newest = max(found.looks, key=lambda look: look.due_at)

    return newest.reason is MissReason.FROZEN_FRAME


def _problems(session: Session, found: CheckedCoverage | None) -> list[_Problem]:
    if found is None:
        return []

    last_checked = found.coverage.last_checked_at
    problems = []

    for one in found.problems:
        try:
            alert = alerts.details(session, one.alert_id).alert
        except NotFoundError:
            continue

        seen_at = alert.started_at if alert.facts is None else alert.facts.last_seen_at
        problems.append(
            _Problem(
                one.alert_id,
                PossibleProblem(
                    kind=str(one.kind or "unknown"),
                    last_seen_at=seen_at,
                    handling=_handling(alert),
                    is_in_newest_check=last_checked is not None and seen_at >= last_checked,
                ),
            )
        )

    return problems


def _handling(alert: AlertRecord) -> Handling:
    if alert.answer is not None:
        return _ANSWERS.get(alert.answer, Handling.MARKED_AS_SEEN)

    return Handling.OPEN if alert.is_new else Handling.MARKED_AS_SEEN


def _about(found: CheckedCoverage | None) -> AnswerLink | None:
    if found is None:
        return None

    facts = found.facts

    return AnswerLink(
        kind="print",
        id=facts.attempt_id,
        name=facts.name or "The print",
        code=None,
        is_demo=facts.source is DetectionSource.DEMO,
    )
