"""Every threshold and interval of printer observation, in one place.

Read from ``FILAMENTRY_PRINTER_*`` environment variables; the defaults are the agreed ones.
"""

from functools import lru_cache

from pydantic import Field, PositiveFloat, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class PrinterSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FILAMENTRY_PRINTER_", extra="ignore", env_ignore_empty=True
    )

    # Observation loop
    poll_s: float = Field(default=2, gt=0)
    http_timeout_s: float = Field(default=5, gt=0)
    # After a failure. A printer without a free connection is left alone much longer each time, so
    # that the slicer gets its turn.
    retry_s: float = Field(default=30, gt=0)
    full_retry_s: tuple[PositiveFloat, ...] = Field(default=(120, 300, 600, 900), min_length=1)

    # Replay: wall seconds per recorded step.
    replay_step_s: float = Field(default=15, ge=0)

    # Centauri Carbon 2. The switch, address and access code are in the core settings.
    # The serial number is part of the printer's topics; without it the app listens for it.
    cc2_serial: SecretStr | None = None
    cc2_mqtt_port: int = Field(default=1883, ge=1, le=65535)
    cc2_camera_port: int = Field(default=8080, ge=1, le=65535)
    # A full status this often; in between the printer sends only what changed.
    cc2_refresh_s: float = Field(default=10, gt=0)
    cc2_camera_interval_s: float = Field(default=5, gt=0)

    # Camera pictures. Somebody looks when a page asked for one this recently; then every round has
    # one. Else only while a print runs and shortly after it. A little under the 30 s of the
    # detector's looks, so that each of those finds a new one.
    viewer_s: int = Field(default=10, gt=0)
    unwatched_picture_s: int = Field(default=28, gt=0)
    picture_after_end_s: int = Field(default=600, ge=0)

    # Signal age, on the clock of the printer's provider.
    telemetry_stale_s: int = Field(default=30, gt=0)
    telemetry_unavailable_s: int = Field(default=120, gt=0)
    camera_stale_s: int = Field(default=10, gt=0)
    camera_unavailable_s: int = Field(default=60, gt=0)
    frozen_after_s: int = Field(default=30, gt=0)

    # An outage is over only after this much good data, so a flapping link stays one incident.
    recovery_s: int = Field(default=60, ge=0)

    # Example rules, not hardware alarm limits.
    # ASSUMPTION(cc2-nozzle-drop): a colour or material change does not cool the nozzle this much
    # within a minute. If it does on the real printer, this is the value to change.
    temperature_drop_c: float = Field(default=25, gt=0)
    finish_shift_s: int = Field(default=600, gt=0)

    # Bounds on what is kept. Statuses: everything of the last day, because the diagnostic file
    # covers that, and of a printer that says little at least this many.
    history_s: int = Field(default=24 * 3600, gt=0)
    history_limit: int = Field(default=5000, gt=0)
    evidence_frames: int = Field(default=8, ge=1)
    max_frame_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    # A photo of a print (D6, "Result form", field 9).
    max_photo_bytes: int = Field(default=25 * 1024 * 1024, gt=0)


@lru_cache
def get_printer_settings() -> PrinterSettings:
    return PrinterSettings()
