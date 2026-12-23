"""Providers fed by the synthetic handover replay. Everything from them is simulated.

The bench replays a recording step by step with its own cursor: it only ever asks for the current
step, so a later result cannot show early. Observation times come from the recording. The basic
profile is a telemetry-only printer that answers "idle" whenever asked.
"""

import hashlib
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx

from filamentry.core.clock import utc_now
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    ObservedChannel,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    ProviderDescription,
    RaisedFinding,
)

LAST_STEP = 12
BENCH_RECORDING = "bench"

# httpx logs every request URL at INFO; a printer address does not belong in a log.
logging.getLogger("httpx").setLevel(logging.WARNING)

_BENCH_CAPABILITIES = {
    Capability.DEVICE_ALERTS: CapabilitySupport.UNSUPPORTED,
}

_BASIC_SUPPORTED = (Capability.TELEMETRY, Capability.TEMPERATURES)


class ProviderDataError(Exception):
    """The answer did not have the expected shape."""


def _client(base_url: str, settings: PrinterSettings) -> httpx.Client:
    # No proxy from the environment and no redirects: the address is the configured one only.
    return httpx.Client(
        base_url=base_url,
        timeout=settings.http_timeout_s,
        trust_env=False,
        follow_redirects=False,
    )


def _get(client: httpx.Client, path: str, step: int | None = None) -> httpx.Response:
    return client.get(path, params=None if step is None else {"step": str(step)})


def _get_json(client: httpx.Client, path: str, step: int | None = None) -> Any:
    response = _get(client, path, step)
    response.raise_for_status()

    return response.json()


def _reading[T](value: T | None, at: datetime, state: SignalState) -> Reading[T]:
    return Reading(
        state=state,
        value=value if state is SignalState.FRESH else None,
        observed_at=at,
        provenance=Provenance.SIMULATED,
    )


def _status(raw: str) -> tuple[PrinterStatus, tuple[str, ...]]:
    try:
        return PrinterStatus(raw), ()
    except ValueError:
        # Never read an unknown code as idle.
        return PrinterStatus.UNKNOWN, ("The printer reported a state the app does not know.",)


class ReplayBench:
    """The recorded CC2-style printer with channels and a camera."""

    def __init__(self, client: httpx.Client, settings: PrinterSettings, state: dict[str, Any]):
        self._client = client
        self._settings = settings
        self._step: int | None = state.get("step")
        self._entered_at = (
            datetime.fromisoformat(state["entered_at"]) if "entered_at" in state else None
        )

    def describe(self) -> ProviderDescription:
        capabilities = dict.fromkeys(Capability, CapabilitySupport.SUPPORTED)

        return ProviderDescription(
            provider="replay",
            display_name="Demo printer (replay)",
            verified_hardware=False,
            simulated=True,
            capabilities=capabilities | _BENCH_CAPABILITIES,
        )

    def resume_state(self) -> dict[str, str | int]:
        if self._step is None or self._entered_at is None:
            return {}

        return {"step": self._step, "entered_at": self._entered_at.isoformat()}

    def _advance(self) -> int:
        """One step at a time, never skipping and never past the end."""
        now = utc_now()

        if self._step is None or self._entered_at is None:
            self._step = 0
            self._entered_at = now
        elif self._step < LAST_STEP and now - self._entered_at >= timedelta(
            seconds=self._settings.replay_step_s
        ):
            self._step += 1
            self._entered_at = now

        return self._step

    def observe(self) -> PrinterObservation:
        step = self._advance()
        snapshot = _get_json(self._client, "/v1/bench", step)

        try:
            return self._observation(step, snapshot)
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderDataError from error

    def _observation(self, step: int, snapshot: dict[str, Any]) -> PrinterObservation:
        at = datetime.fromisoformat(snapshot["recorded_at"])
        available = snapshot["telemetry_available"]
        state = SignalState.FRESH if available else SignalState.UNAVAILABLE
        status, diagnostics = _status(snapshot["status"])
        job = snapshot["job"]
        temperatures = snapshot["temperatures"]
        channels = snapshot["channels"]

        return PrinterObservation(
            observation_key=f"{BENCH_RECORDING}:{step}",
            observed_at=at,
            status=_reading(status, at, state),
            raw_status=snapshot["status"] if available else None,
            job=None
            if job is None
            else ObservedJob(
                external_id=job["id"],
                label=job["label"],
                channels=tuple(job["material_channels"]),
                nominal_duration_s=job["nominal_duration_s"],
            ),
            progress_pct=_reading(snapshot["progress_pct"], at, state),
            remaining_s=_reading(snapshot["remaining_s"], at, state),
            nozzle_c=_reading(temperatures["nozzle_c"], at, state),
            bed_c=_reading(temperatures["bed_c"], at, state),
            channels=_reading(
                None
                if channels is None
                else tuple(
                    ObservedChannel(
                        channel=item["channel"],
                        condition=item["condition"],
                        label=item["label"],
                        colour_name=item["colour"],
                        active=item["active"],
                    )
                    for item in channels
                ),
                at,
                state,
            ),
            diagnostics=diagnostics,
        )

    def fetch_frame(self) -> CameraFrame | None:
        if self._step is None:
            return None

        snapshot = _get_json(self._client, "/v1/bench", self._step)
        response = _get(self._client, "/v1/bench/camera.svg", self._step)

        if response.status_code == httpx.codes.SERVICE_UNAVAILABLE:
            return None

        response.raise_for_status()
        data = response.content

        return CameraFrame(
            received_at=datetime.fromisoformat(snapshot["recorded_at"]),
            device_time=None,
            media_type=response.headers.get("content-type", "").partition(";")[0],
            data=data,
            frame_key=hashlib.sha256(data).hexdigest(),
            simulated=True,
        )

    def raised_findings(self) -> tuple[RaisedFinding, ...]:
        if self._step is None:
            return ()

        events = _get_json(self._client, "/v1/bench/alerts", self._step)

        # Only the scripted camera examples; the app derives every other alert itself.
        return tuple(
            RaisedFinding(
                event_key=event["id"],
                incident_name=event["incident_id"],
                job_external_id=event["job_id"],
                observed_at=datetime.fromisoformat(event["observed_at"]),
                detail=event["message"],
                score=event.get("score"),
            )
            for event in events
            if event["source"] == "camera_fixture"
        )

    def close(self) -> None:
        self._client.close()


class ReplayBasic:
    """A generic telemetry-only printer: no progress, channels or camera."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def describe(self) -> ProviderDescription:
        capabilities = dict.fromkeys(Capability, CapabilitySupport.UNSUPPORTED)

        return ProviderDescription(
            provider="replay-basic",
            display_name="Demo basic printer (replay)",
            verified_hardware=False,
            simulated=True,
            capabilities=capabilities
            | dict.fromkeys(_BASIC_SUPPORTED, CapabilitySupport.SUPPORTED),
        )

    def observe(self) -> PrinterObservation:
        answer = _get_json(self._client, "/v1/basic")

        # This profile has no recording clock: each answer is as old as its arrival.
        at = utc_now()

        try:
            status, diagnostics = _status(answer["status"])
            temperatures = answer["temperatures"]

            return PrinterObservation(
                observation_key=f"basic:{at.isoformat()}",
                observed_at=at,
                status=_reading(status, at, SignalState.FRESH),
                raw_status=answer["status"],
                job=None,
                progress_pct=_reading(None, at, SignalState.UNSUPPORTED),
                remaining_s=_reading(None, at, SignalState.UNSUPPORTED),
                nozzle_c=_reading(temperatures["nozzle_c"], at, SignalState.FRESH),
                bed_c=_reading(temperatures["bed_c"], at, SignalState.FRESH),
                channels=_reading(None, at, SignalState.UNSUPPORTED),
                diagnostics=diagnostics,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderDataError from error

    def fetch_frame(self) -> CameraFrame | None:
        return None

    def close(self) -> None:
        self._client.close()
