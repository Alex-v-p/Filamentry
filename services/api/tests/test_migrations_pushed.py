"""A migration that was pushed never changes again (docs/architecture/README.md, "Migrations").

A database that has it counts it as done, so a line that is added later never gets there. Tests make
their database anew each time and can't see that.
"""

from hashlib import sha256

from tests.conftest import API_ROOT

VERSIONS = API_ROOT / "migrations" / "versions"

# The start of the hash of each file. Add a row once a migration is pushed. If this test fails, put
# the old file back and write a new migration.
PUSHED = {
    "0001_core": "98d77feaaade1038",
    "0002_auth": "336071bc24b5071b",
    "0003_library": "c57ca18d73e247ca",
    "0004_imports": "db4b1b111609b093",
    "0005_spools": "fe1632016917ce3d",
    "0006_planner": "08c62c69c1337886",
    "0007_printer": "3ce4def1ddef2e07",
    "0008_alerts": "494d6194e956af12",
    "0009_ai": "cba47049f9fbf99f",
    "0010_demo": "0dcf26a2c127b6ef",
    "0011_storage": "243dfec7c7dc9a00",
    "0012_own_slots": "f6f8b1ed6a0b9020",
    "0013_trial_uploads": "60f586bb47c33334",
}


def test_no_pushed_migration_has_changed() -> None:
    present = {
        name: sha256((VERSIONS / f"{name}.py").read_bytes()).hexdigest()[:16] for name in PUSHED
    }

    assert present == PUSHED
