"""The ELEGOO Centauri Carbon 2, read-only. Off by default and never tested on a real printer.

It can only ask the questions in ``cc2_protocol.Cc2Request``. The observation loop runs in one
process at a time (database lock), so the printer sees one connection however many screens are
open; "Pause monitoring" closes it.
"""

import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from filamentry.core.clock import utc_now
from filamentry.core.settings import Settings
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.printer import cc2_camera, cc2_status
from filamentry.printer.cc2_identity import IdentifiedSnapshot
from filamentry.printer.cc2_link import Cc2Link, Refused, Target, is_host
from filamentry.printer.cc2_memory import StatusMemory
from filamentry.printer.cc2_protocol import (
    STATUS_PUSH,
    Answer,
    Cc2Request,
    is_serial,
    text,
)
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    ObservedChannel,
    PrinterObservation,
    ProviderDataError,
    ProviderDescription,
)

if TYPE_CHECKING:
    from filamentry.printer.registry import PrinterSpec

DESCRIPTION = ProviderDescription(
    provider="cc2",
    display_name="Centauri Carbon 2 (unverified)",
    verified_hardware=False,
    simulated=False,
    capabilities=dict.fromkeys(Capability, CapabilitySupport.UNVERIFIED)
    | {Capability.DEVICE_ALERTS: CapabilitySupport.UNSUPPORTED},
)

_MODEL = "centauri carbon 2"

# The printer's own error codes, from elegoo-link.
_TOKEN_REFUSED = 1000
_UNKNOWN_QUESTION = 1001


class Cc2Observer:
    """Asks for a full status now and then, and applies the changes the printer sends between."""

    def __init__(
        self,
        target: Target,
        settings: PrinterSettings,
        state: Mapping[str, object] | None = None,
    ) -> None:
        self._target = target
        self._settings = settings

        # Connection
        self._link: Cc2Link | None = None
        self._asked: dict[Cc2Request, int] = {}
        self._asked_status_at = 0.0
        self._refusal: PrinterObservation | None = None
        self._refusals = 0
        self._try_again_at = 0.0

        # What the printer said
        self._memory = StatusMemory(state)
        self._channels: tuple[ObservedChannel, ...] = ()
        self._channels_at: datetime | None = None
        self._channels_supported = True
        self._other_model = False

        # Camera
        self._frame: CameraFrame | None = None
        self._frame_due_at = 0.0

    def describe(self) -> ProviderDescription:
        return DESCRIPTION

    def observe(self) -> PrinterObservation:
        # After a refusal the loop sees no failure, so the growing wait is kept here.
        if self._refusal is not None and time.monotonic() < self._try_again_at:
            return self._refusal

        try:
            snapshot = self._look()
        except Exception as failure:
            # An end that arrived just before the failure is still true. The failure itself, when
            # it lasts, shows at the next look.
            outcome = self._memory.take_outcome()
            self._disconnect()

            if outcome is not None:
                snapshot = outcome
            elif isinstance(failure, Refused):
                return self._refuse(failure)
            else:
                raise

        self._refusal = None
        self._refusals = 0

        identity = snapshot.identity
        remarks = (identity.remark,) if identity.remark else ()

        return cc2_status.observation(
            snapshot,
            identity.job,
            self._channel_reading(),
            (*self._diagnostics(), *remarks),
            is_job_decided=identity.is_decided,
            print_number=snapshot.print_number,
            start_unseen=snapshot.start_unseen,
        )

    def fetch_frame(self) -> CameraFrame | None:
        """The newest picture. Between two fetches that is the same one, with its own time."""
        if time.monotonic() >= self._frame_due_at:
            self._frame = None
            self._frame = cc2_camera.fetch_picture(self._target, self._settings.max_frame_bytes)
            self._frame_due_at = time.monotonic() + self._settings.cc2_camera_interval_s

        return self._frame

    def resume_state(self) -> dict[str, str | int]:
        """Stored with each look, and given back when the app connects again."""
        return self._memory.resume_state()

    def close(self) -> None:
        self._disconnect()

    # Connection

    def _look(self) -> IdentifiedSnapshot:
        link = self._link or self._connect()
        link.read()

        if not self._memory.has_outcome and self._is_status_due():
            self._ask_status(link)

            # Its answer may come later or never: a missing CANVAS must not cost the status.
            if self._channels_supported:
                self._asked[Cc2Request.CHANNELS] = link.ask(Cc2Request.CHANNELS)

        return link.wait_for(self._next_look)

    def _next_look(self) -> IdentifiedSnapshot | None:
        """The end of a print goes first, or nobody would know how it ended."""
        outcome = self._memory.take_outcome()

        if outcome is not None:
            return outcome

        return None if Cc2Request.STATUS in self._asked else self._memory.latest

    def _is_status_due(self) -> bool:
        if Cc2Request.STATUS in self._asked:
            return False

        age_s = time.monotonic() - self._asked_status_at

        return self._memory.latest is None or age_s >= self._settings.cc2_refresh_s

    def _ask_status(self, link: Cc2Link) -> None:
        """Only the answer to this question counts from now on, not to an earlier one."""
        self._asked_status_at = time.monotonic()
        self._asked[Cc2Request.STATUS] = link.ask(Cc2Request.STATUS)

    def _connect(self) -> Cc2Link:
        link = Cc2Link(self._target, self._receive)
        link.open()
        self._link = link
        self._asked = {Cc2Request.ATTRIBUTES: link.ask(Cc2Request.ATTRIBUTES)}

        return link

    def _disconnect(self) -> None:
        if self._link is not None:
            self._link.close()

        self._link = None
        self._asked = {}
        # Now and not after reconnecting: changes already arrive while the app registers.
        self._memory.forget()

    def _refuse(self, refused: Refused) -> PrinterObservation:
        self._refusals += 1
        wait_s = self._settings.poll_s * 2 ** min(self._refusals, 10)
        self._try_again_at = time.monotonic() + min(wait_s, self._settings.max_retry_s)
        now = utc_now()
        self._refusal = cc2_status.without_status(
            f"cc2:refused:{now.isoformat()}", now, refused.state, refused.reason
        )

        return self._refusal

    # Answers

    def _receive(self, answer: Answer) -> None:
        if answer.method == STATUS_PUSH:
            self._apply_change(answer)
            return

        request = next((item for item in self._asked if item.value == answer.method), None)

        # Only the answer to our own latest question counts.
        if request is None or self._asked[request] != answer.message_id:
            return

        del self._asked[request]

        if request is Cc2Request.STATUS:
            self._apply_status(answer)
        elif request is Cc2Request.CHANNELS:
            self._apply_channels(answer)
        elif request is Cc2Request.ATTRIBUTES:
            model = text(answer.result.get("machine_model"))
            self._other_model = model is not None and _MODEL not in model.lower()

    def _apply_status(self, answer: Answer) -> None:
        if answer.error_code == _TOKEN_REFUSED:
            raise Refused(SignalState.PERMISSION_DENIED, "The printer refused the access code.")

        # A missing code is no proof of success.
        if answer.error_code != 0:
            raise ProviderDataError

        self._memory.replace(cc2_status.kept_fields(answer.result))

    def _apply_change(self, answer: Answer) -> None:
        if self._link is None or answer.error_code not in (0, None):
            return

        if not self._memory.change(cc2_status.kept_fields(answer.result)):
            # ASSUMPTION(cc2-full-status): a full status never mixes two prints.
            self._ask_status(self._link)

    def _apply_channels(self, answer: Answer) -> None:
        if answer.error_code == _UNKNOWN_QUESTION:
            self._channels_supported = False
            return

        if answer.error_code != 0:
            return

        try:
            self._channels = cc2_status.read_channels(answer.result)
        except ProviderDataError:
            # An unreadable CANVAS report costs the channels, not the whole status.
            self._channels_at = None
        else:
            self._channels_at = utc_now()

    def _diagnostics(self) -> tuple[str, ...]:
        messages = []

        if self._other_model:
            messages.append("This printer says it is another model than the Centauri Carbon 2.")

        if self._link is not None and self._link.has_skipped:
            messages.append("The printer sent a message the app cannot read. It was skipped.")

        return tuple(messages)

    def _channel_reading(self) -> Reading[tuple[ObservedChannel, ...]]:
        if not self._channels_supported:
            return Reading(state=SignalState.UNSUPPORTED)

        if self._channels_at is None or not self._channels:
            return Reading(state=SignalState.UNAVAILABLE)

        reading: Reading[tuple[ObservedChannel, ...]] = Reading(
            state=SignalState.FRESH,
            value=self._channels,
            observed_at=self._channels_at,
            provenance=Provenance.OBSERVED,
        )

        return reading.aged(utc_now(), self._settings.telemetry_stale_s)


class Cc2NotSetUp:
    """Switched on without a usable address or access code. It never opens a connection."""

    def __init__(self, reason: str) -> None:
        now = utc_now()
        self._observation = cc2_status.without_status(
            # Fixed, so that saying it again is no news. With the time, because the printer may
            # have worked since an earlier run said this.
            f"cc2:not-set-up:{now.isoformat()}",
            now,
            SignalState.UNAVAILABLE,
            f"Not set up: {reason}",
        )

    def describe(self) -> ProviderDescription:
        return DESCRIPTION

    def observe(self) -> PrinterObservation:
        return self._observation

    def fetch_frame(self) -> CameraFrame | None:
        return None

    def close(self) -> None:
        pass


class NotSetUp(Exception):
    """What is wrong with the installation settings, without repeating any value."""


def _target(settings: Settings, printer_settings: PrinterSettings) -> Target:
    host = settings.cc2_host
    access_code = settings.cc2_access_code
    serial = printer_settings.cc2_serial.get_secret_value() if printer_settings.cc2_serial else None

    if not host:
        raise NotSetUp("the printer's address is missing from the installation settings.")

    if not is_host(host):
        raise NotSetUp("the printer's address must be a plain IPv4 address or host name.")

    # The SDK falls back to a known default code here. This app never does.
    if access_code is None or not access_code.get_secret_value():
        raise NotSetUp("the printer's access code is missing from the installation settings.")

    if serial is not None and not is_serial(serial):
        raise NotSetUp("the printer's serial number in the installation settings is not valid.")

    return Target(
        host=host,
        access_code=access_code,
        serial=serial,
        mqtt_port=printer_settings.cc2_mqtt_port,
        camera_port=printer_settings.cc2_camera_port,
        timeout_s=printer_settings.http_timeout_s,
    )


def _connector(
    settings: Settings, printer_settings: PrinterSettings
) -> Callable[[dict[str, object]], Cc2Observer | Cc2NotSetUp]:
    try:
        target = _target(settings, printer_settings)
    except NotSetUp as problem:
        reason = str(problem)
        return lambda state: Cc2NotSetUp(reason)

    return lambda state: Cc2Observer(target, printer_settings, state)


def cc2_printers(settings: Settings, printer_settings: PrinterSettings) -> list[PrinterSpec]:
    # Imported here because the registry imports this module.
    from filamentry.printer.registry import PrinterSpec

    if not settings.cc2_enabled:
        return []

    return [PrinterSpec("cc2", DESCRIPTION, _connector(settings, printer_settings))]
