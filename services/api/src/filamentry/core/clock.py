"""Time. Instants are timezone-aware UTC; local days use the configured timezone."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from filamentry.core.settings import get_settings


def utc_now() -> datetime:
    return datetime.now(UTC)


def local_timezone() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)
