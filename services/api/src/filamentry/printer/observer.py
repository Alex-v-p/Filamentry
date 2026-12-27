"""The worker's observation loop. It only ever asks; nothing here sends a printer anything."""

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import httpx
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.demo_port import hold_recording
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.printer import alerting, ingest, picture_rhythm, registry, signals, tracking
from filamentry.printer.bounded_http import AnswerTooLarge
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptState,
    ConnectionProblem,
    PrinterObserver,
    PrinterStatus,
    ProviderDataError,
)
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.picture_rhythm import CameraRest

logger = logging.getLogger(__name__)

_ENDED = (PrinterStatus.FINISHED, PrinterStatus.FAILED, PrinterStatus.CANCELLED)

# How often storing the end of a print is tried. A look that can never be stored must not stop
# the watching for good.
_END_STORE_TRIES = 5


@dataclass(frozen=True)
class _UnstoredEnd:
    """A look with the end of a print that could not be stored. The printer may not repeat it."""

    look: ingest.Look
    failures: int


def sync_printers(session: Session, specs: list[registry.PrinterSpec]) -> None:
    """Creates and updates the printers from the settings. Safe to run every round."""
    for spec in specs:
        description = spec.description
        values = {
            "provider": description.provider,
            "display_name": description.display_name,
            "simulated": description.simulated,
            "has_recording_clock": description.has_recording_clock,
            "verified_hardware": description.verified_hardware,
            "capabilities": description.model_dump(mode="json")["capabilities"],
            "configured": True,
        }
        now = utc_now()
        session.execute(
            insert(Printer)
            .values(
                id=new_id(),
                key=spec.key,
                paused=False,
                camera_failures=0,
                provider_state={},
                signals={},
                diagnostics=[],
                consecutive_failures=0,
                reconnect_count=0,
                full_tries=0,
                camera_missing=False,
                telemetry_outage_open=False,
                camera_outage_open=False,
                created_at=now,
                updated_at=now,
                **values,
            )
            .on_conflict_do_update(index_elements=[Printer.key], set_=values)
        )

    _let_go_of_removed(session, [spec.key for spec in specs])


def _still_in_use(
    session: Session, specs: list[registry.PrinterSpec]
) -> list[registry.PrinterSpec]:
    """The recorded demo only while it is the source: not beside the owner's own printer, and not
    without the demo data.

    Under a lock that the removal waits for: a round that began before it could otherwise bring the
    demo printer back afterwards.
    """
    hold_recording(session)

    if alerts.printer_source(session) is PrinterSource.DEMO:
        return specs

    return [spec for spec in specs if not spec.description.simulated]


def _let_go_of_removed(session: Session, configured_keys: list[str]) -> None:
    """Also the printers removed before this was done, which still have something open."""
    running = select(Attempt.printer_id).where(
        Attempt.observed_job_id.is_not(None),
        Attempt.state == AttemptState.RUNNING,
        Attempt.merged_into_id.is_(None),
    )
    removed = select(Printer).where(
        Printer.key.not_in(configured_keys),
        or_(
            Printer.configured,
            Printer.telemetry_outage_open,
            Printer.camera_outage_open,
            Printer.id.in_(running),
        ),
    )

    for printer in session.scalars(removed.with_for_update()):
        _stop_watching(session, printer)


def _stop_watching(session: Session, printer: Printer) -> None:
    """A printer that left the settings: nobody will see how its outage or its print ends."""
    printer.configured = False
    at = signals.printer_now(printer)
    # Alerts of the recorded demo stay demo alerts (D9): only an own printer gets the reason
    # "no longer watched".
    alerting.close_outages(session, printer, at, printer_removed=not printer.simulated)
    tracking.end_unwatched(session, printer, at)


def _safe_message(error: Exception) -> str:
    """Never the exception's own text: it can hold the printer's address or access code."""
    if isinstance(error, httpx.TimeoutException):
        return "The printer did not answer in time."

    if isinstance(error, httpx.HTTPError):
        return "The printer could not be reached."

    if isinstance(error, AnswerTooLarge):
        return "The printer sent more data than the app accepts."

    if isinstance(error, ValueError | ProviderDataError):
        return "The printer answered in a format the app does not understand."

    return "Observing the printer failed."


def _status_problem(error: Exception) -> ConnectionProblem:
    if isinstance(error, httpx.HTTPStatusError):
        return ConnectionProblem.REFUSED

    return ConnectionProblem.UNREADABLE_STATUS if _is_answer(error) else ConnectionProblem.NO_ANSWER


def _camera_problem(error: Exception) -> ConnectionProblem:
    if isinstance(error, httpx.HTTPStatusError):
        return ConnectionProblem.REFUSED

    return ConnectionProblem.DAMAGED_PICTURES if _is_answer(error) else ConnectionProblem.NO_ANSWER


def _is_answer(error: Exception) -> bool:
    """The printer said something: an error status, or something the app cannot read."""
    return isinstance(error, ValueError | ProviderDataError | httpx.HTTPStatusError)


def _look(
    connection: PrinterObserver, *, telemetry: bool, camera: bool, rest: CameraRest | None = None
) -> ingest.Look:
    """Status and camera are asked separately: losing one must not lose the other."""
    observation = None
    frame = None
    findings = ()
    error = None
    problem = None
    camera_error = None
    camera_problem = None
    # Read but not stored. It is asked again, so the provider's position must not move on.
    is_dropped = False

    if telemetry:
        try:
            observation = connection.observe()
        except Exception as failure:
            error = _safe_message(failure)
            problem = _status_problem(failure)

    if camera:
        try:
            frame = connection.fetch_frame()
        except Exception as failure:
            camera_error = f"{ingest.CAMERA_PREFIX}{_safe_message(failure)}"
            camera_problem = _camera_problem(failure)

    raised = getattr(connection, "raised_findings", None)

    if raised is not None and observation is not None:
        try:
            findings = raised()
        except Exception as failure:
            error = _safe_message(failure)
            # The status itself did arrive.
            problem = ConnectionProblem.UNREADABLE_STATUS
            observation = None
            is_dropped = True

    resume = getattr(connection, "resume_state", None)

    return ingest.Look(
        observation=observation,
        frame=frame,
        findings=findings,
        error=error,
        problem=problem,
        camera_error=camera_error,
        camera_problem=camera_problem,
        asked_telemetry=telemetry,
        asked_camera=camera,
        camera_rest=rest,
        resume_state=resume() if resume is not None and telemetry and not is_dropped else {},
    )


def _says_a_print_ended(look: ingest.Look) -> bool:
    return look.observation is not None and look.observation.status.value in _ENDED


def _record_failure(factory: sessionmaker[Session], printer_id: UUID) -> None:
    """In its own transaction: the one that failed was rolled back."""
    message = "Storing what the printer reported failed."

    with unit_of_work(factory) as session:
        printer = session.get_one(Printer, printer_id, with_for_update=True)
        printer.last_error = message
        printer.look_now_at = None
        printer.last_error_at = signals.printer_now(printer)
        printer.diagnostics = [message]


def _is_due(planned_at: datetime | None, now: datetime) -> bool:
    return planned_at is None or planned_at <= now


class Observation:
    """Keeps one connection per printer between rounds. One worker runs it (advisory lock)."""

    def __init__(self) -> None:
        self._connections: dict[str, PrinterObserver] = {}
        self._unstored_ends: dict[str, _UnstoredEnd] = {}

    def run(self, factory: sessionmaker[Session]) -> None:
        specs = registry.configured_printers(get_settings(), get_printer_settings())

        with unit_of_work(factory) as session:
            specs = _still_in_use(session, specs)
            sync_printers(session, specs)

        keys = {spec.key for spec in specs}

        for key in set(self._connections) - keys:
            self._disconnect(key)

        for key in set(self._unstored_ends) - keys:
            del self._unstored_ends[key]

        for spec in specs:
            # One printer's trouble must not stop the others from being watched.
            try:
                self._observe(factory, spec)
            except Exception as failure:
                # Only the type: the text of an error can hold an address or a code.
                logger.error("Printer %s: observing failed (%s)", spec.key, type(failure).__name__)

    def close(self) -> None:
        """Hangs up on every printer. One that fails must not keep the others connected."""
        for key in list(self._connections):
            try:
                self._disconnect(key)
            except Exception as failure:
                logger.error("Printer %s: hanging up failed (%s)", key, type(failure).__name__)

    def _disconnect(self, key: str) -> None:
        connection = self._connections.pop(key, None)

        if connection is not None:
            connection.close()

    def _ask(
        self,
        spec: registry.PrinterSpec,
        state: dict[str, object],
        *,
        telemetry: bool,
        camera: bool,
        rest: CameraRest | None,
    ) -> ingest.Look:
        connection = self._connections.get(spec.key)

        if connection is None:
            try:
                connection = spec.connect(state)
            except Exception as failure:
                # Its text can name the address, so it must not reach the worker's log.
                message = _safe_message(failure)

                return ingest.Look(
                    observation=None,
                    error=message if telemetry else None,
                    problem=_status_problem(failure) if telemetry else None,
                    camera_error=f"{ingest.CAMERA_PREFIX}{message}" if camera else None,
                    camera_problem=_camera_problem(failure) if camera else None,
                    asked_telemetry=telemetry,
                    asked_camera=camera,
                    camera_rest=rest,
                )

            self._connections[spec.key] = connection

        return _look(connection, telemetry=telemetry, camera=camera, rest=rest)

    def _observe(self, factory: sessionmaker[Session], spec: registry.PrinterSpec) -> None:
        with unit_of_work(factory) as session:
            printer = session.scalars(select(Printer).where(Printer.key == spec.key)).one()
            printer_id: UUID = printer.id
            paused = printer.paused
            now = utc_now()
            # "Try now" asks both once, whenever their next try is planned.
            is_asked_for = printer.look_now_at is not None
            telemetry = is_asked_for or _is_due(printer.retry_after, now)
            rest = None
            camera = ingest.has_camera(printer) and (
                is_asked_for or _is_due(printer.camera_retry_after, now)
            )

            if camera and not is_asked_for:
                rest = picture_rhythm.rest_of(session, printer, get_printer_settings())
                camera = rest is None

            state = dict(printer.provider_state)
            failures = printer.consecutive_failures

        unstored = self._unstored_ends.pop(spec.key, None)

        if paused:
            # Frees the printer's connection slot for the slicer.
            self._disconnect(spec.key)
            return

        if unstored is None and not telemetry and not camera:
            with unit_of_work(factory) as session:
                waiting = session.get_one(Printer, printer_id, with_for_update=True)
                alerting.note_quiet_round(session, waiting, get_printer_settings())

            return

        look = None

        try:
            # A known end is stored before the printer is asked anything new.
            if unstored is not None:
                look = unstored.look
            else:
                look = self._ask(spec, state, telemetry=telemetry, camera=camera, rest=rest)

            with unit_of_work(factory) as session:
                locked = session.get_one(Printer, printer_id, with_for_update=True)
                was_paused_meanwhile = locked.paused

                if not was_paused_meanwhile:
                    ingest.apply(session, locked, look, get_printer_settings())
        except Exception:
            # The stored position did not move: reconnect from it next round.
            self._disconnect(spec.key)

            if look is not None and _says_a_print_ended(look):
                self._keep_for_later(spec.key, look, unstored)

            _record_failure(factory, printer_id)
            raise

        if was_paused_meanwhile:
            # The owner paused during this look: the slot is free at once, not a round later.
            self._disconnect(spec.key)
            return

        failed = look.error is not None or look.camera_error is not None

        # Reconnect only when nothing answered: closing would also cut a stream that works.
        if failed and look.observation is None and look.frame is None:
            self._disconnect(spec.key)

        if look.error is not None and not failures:
            logger.warning("Printer %s: %s", spec.key, look.error)

    def _keep_for_later(self, key: str, look: ingest.Look, before: _UnstoredEnd | None) -> None:
        failures = 1 if before is None else before.failures + 1

        if failures < _END_STORE_TRIES:
            self._unstored_ends[key] = _UnstoredEnd(look, failures)
        else:
            logger.error("Printer %s: the end of a print could not be stored", key)
