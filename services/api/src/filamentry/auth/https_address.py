"""The https address of this installation, for whoever opened the app over http."""

from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict


class _AddressSettings(BaseSettings):
    # ASSUMPTION(https-address): FILAMENTRY_HTTPS_ADDRESS, read here until it is one of the
    # installation settings in core/settings.py.
    model_config = SettingsConfigDict(
        env_prefix="FILAMENTRY_", extra="ignore", env_ignore_empty=True
    )

    https_address: str | None = None


def _origin(address: str) -> str | None:
    """Only the scheme, host and port: the button opens the app, whatever else was filled in."""
    try:
        parts = urlsplit(address.strip())
        port = parts.port
    except ValueError:
        return None

    if parts.scheme != "https" or not parts.hostname:
        return None

    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname

    return f"https://{host}:{port}" if port else f"https://{host}"


def known_https_address() -> str | None:
    """None when it isn't set. A setting that is no https address counts as not set."""
    configured = _AddressSettings().https_address

    return _origin(configured) if configured else None
