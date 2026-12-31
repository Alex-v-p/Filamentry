import pytest
from alembic import command
from alembic.config import Config

from tests.conftest import API_ROOT

pytestmark = pytest.mark.postgres


def test_migrations_match_the_models(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", migrated_database_url)

    command.check(Config(str(API_ROOT / "alembic.ini")))
