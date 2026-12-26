"""Settings of the alerts module, read from ``FILAMENTRY_ALERTS_*`` environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AlertSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FILAMENTRY_ALERTS_", extra="ignore", env_ignore_empty=True
    )

    # An outage that returns this soon after it closed is the same incident, not a new one.
    reopen_s: int = Field(default=600, ge=0)

    # A visit whose forecast moved less than this is still the same forecast.
    visit_moved_s: int = Field(default=600, gt=0)


@lru_cache
def get_alert_settings() -> AlertSettings:
    return AlertSettings()
