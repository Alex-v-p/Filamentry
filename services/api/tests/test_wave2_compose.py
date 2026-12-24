"""Which containers get the printer's secrets (I425, m4).

The API image holds no compose file, so this runs only where the whole repository is there.
"""

from pathlib import Path
from typing import Any

import pytest

COMPOSE_FILE = Path(__file__).resolve().parents[1].parents[1] / "compose.yaml"

SECRETS = {
    "FILAMENTRY_CC2_HOST",
    "FILAMENTRY_CC2_ACCESS_CODE",
    "FILAMENTRY_PRINTER_CC2_SERIAL",
}

PORTS = {"FILAMENTRY_PRINTER_CC2_MQTT_PORT", "FILAMENTRY_PRINTER_CC2_CAMERA_PORT"}

pytestmark = pytest.mark.skipif(not COMPOSE_FILE.exists(), reason="compose.yaml is not here")


def _environments() -> dict[str, set[str]]:
    yaml: Any = pytest.importorskip("yaml")
    services = yaml.safe_load(COMPOSE_FILE.read_text())["services"]

    return {name: set(service.get("environment", {})) for name, service in services.items()}


def test_only_the_worker_gets_the_printers_secrets_and_ports() -> None:
    environments = _environments()

    assert environments.pop("worker") >= SECRETS | PORTS

    for name, variables in environments.items():
        assert not SECRETS & variables, name


def test_the_api_still_knows_whether_the_printer_is_on() -> None:
    assert "FILAMENTRY_CC2_ENABLED" in _environments()["api"]
