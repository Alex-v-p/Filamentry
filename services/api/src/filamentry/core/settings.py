"""Deployment settings, read once from FILAMENTRY_* environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FILAMENTRY_",
        extra="ignore",
        # Compose passes an unset value as "": that means "not set", never an empty secret.
        env_ignore_empty=True,
    )

    # Runtime
    environment: Literal["development", "production", "test"] = "production"
    demo: bool = Field(
        default=False, description="Marks the installation as demo data in the API and the UI."
    )
    database_url: SecretStr = SecretStr("postgresql+psycopg://localhost/filamentry")
    log_level: str = "INFO"
    timezone: str = Field(default="Europe/Brussels", description="Local days and schedules.")

    # Storage. Originals are irreplaceable; derived files and the cache can be rebuilt.
    originals_dir: Path = Path("/data/originals")
    derived_dir: Path = Path("/data/derived")
    cache_dir: Path = Path("/data/cache")
    watched_dir: Path = Path("/data/watched")
    # Pictures that the app keeps itself, such as the last camera picture of each print. They can't
    # be made again, so they are no cache.
    pictures_dir: Path = Path("/data/pictures")
    # Made by the backup script on the host. The API only reads them.
    backups_dir: Path = Path("/data/backups")
    max_upload_bytes: int = Field(default=1024 * 1024 * 1024, gt=0)

    # Sign-in
    auth_enabled: bool = True
    auth_setup_token: SecretStr | None = Field(
        default=None,
        description="Fixes the one-time setup code. Without it, a new code is printed in the log.",
    )
    https_address: str | None = Field(
        default=None,
        description="Where the app can be opened over https, told to whoever opened it over http.",
    )
    session_cookie_secure: bool = True
    session_lifetime_s: int = Field(default=30 * 24 * 3600, gt=0)

    # Printer observation. Read-only; there is no setting that enables control.
    replay_url: str | None = Field(default=None, description="The synthetic replay (demo only).")
    cc2_enabled: bool = Field(default=False, description="Unverified CC2 provider.")
    cc2_host: str | None = None
    cc2_access_code: SecretStr | None = None

    # AI. "off" and "fake" never open a connection.
    ai_provider: Literal["off", "fake", "openai_compatible"] = "off"
    ai_base_url: str | None = None
    ai_api_key: SecretStr | None = None
    ai_text_model: str | None = None
    ai_vision_model: str | None = None
    ai_embedding_model: str | None = Field(
        default=None, description="For search by meaning. Empty: not set up."
    )
    ai_display_name: str = "Local AI"


@lru_cache
def get_settings() -> Settings:
    return Settings()
