"""The benchmark may only write to its disposable database."""

from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from sqlalchemy import make_url

_DATABASE = "filamentry_benchmark_0123456789ab"
_SERVER_URL = "postgresql+psycopg://localhost/test_server?dbname=existing&connect_timeout=2"


@pytest.mark.parametrize("connected_database", [_DATABASE, "existing"])
def test_benchmark_checks_its_target_before_migrating_or_seeding(
    connected_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    benchmark = import_module("benchmark_pages")
    root = tmp_path / "benchmark"
    root.mkdir()
    environment: dict[str, str] = {}
    admin = MagicMock()
    app = MagicMock()
    connection = app.connect.return_value.__enter__.return_value
    connection.scalar.return_value = connected_database
    migrate = MagicMock(side_effect=lambda *_args: connection.scalar.assert_called_once())
    seed = MagicMock()

    monkeypatch.setattr(benchmark, "os", SimpleNamespace(environ=environment))
    monkeypatch.setattr(benchmark, "uuid4", lambda: UUID("01234567-89ab-4cde-8123-456789abcdef"))
    monkeypatch.setattr(benchmark, "create_engine", MagicMock(return_value=admin))
    monkeypatch.setattr(benchmark, "get_engine", lambda: app)
    monkeypatch.setattr(benchmark.command, "upgrade", migrate)

    if connected_database == _DATABASE:
        with benchmark.test_database(_SERVER_URL, root):
            seed()

        migrate.assert_called_once()
        seed.assert_called_once()
    else:
        with (
            pytest.raises(RuntimeError, match="disposable benchmark database"),
            benchmark.test_database(_SERVER_URL, root),
        ):
            seed()

        migrate.assert_not_called()
        seed.assert_not_called()

    for key in ("ALEMBIC_DATABASE_URL", "FILAMENTRY_DATABASE_URL"):
        url = make_url(environment[key])
        assert url.database == _DATABASE
        assert "dbname" not in url.query
        assert url.query["connect_timeout"] == "2"

    connection.scalar.assert_called_once()
    assert str(connection.scalar.call_args.args[0]).lower() == "select current_database()"
    admin_sql = admin.connect.return_value.__enter__.return_value.exec_driver_sql
    assert [call.args[0] for call in admin_sql.call_args_list] == [
        f'CREATE DATABASE "{_DATABASE}"',
        f'DROP DATABASE "{_DATABASE}" WITH (FORCE)',
    ]
