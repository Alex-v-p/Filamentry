"""The seven sample spools. Those of docs/handover/fixtures/spools.csv are as they are there."""

from decimal import Decimal
from uuid import UUID

from filamentry.demo.data import DemoSpoolData, fixed_id

SPOOLS = (
    DemoSpoolData(
        "B-04", "Black A", "PETG", "Black", "2026-01-13 19:50", Decimal(392), Decimal(200)
    ),
    DemoSpoolData(
        "B-05", "Black B", "PETG", "Black", "2026-01-13 19:55", Decimal(359), Decimal(201)
    ),
    DemoSpoolData(
        "B-06", "Black C", "PETG", "Black", "2026-01-13 20:00", Decimal(379), Decimal(203)
    ),
    DemoSpoolData(
        "B-07", "Black D", "PETG", "Black", "2026-01-13 20:05", Decimal(363), Decimal(199)
    ),
    DemoSpoolData("W-02", "White", "PETG", "White", "2026-01-13 20:10", Decimal(786), Decimal(202)),
    # Weighed 94 days before the recording, so its amount is an old reading.
    DemoSpoolData(
        "O-01", "Orange 1", "PLA", "Orange", "2025-10-13 20:00", Decimal(824), Decimal(212)
    ),
    DemoSpoolData("S-01", "Sage 1", "PLA", "Sage", "2025-10-07 20:00"),
)


def spool_id_of(spool: DemoSpoolData) -> UUID:
    """The same each time, also when the spool got another code or name than the one here."""
    return fixed_id(f"spool:{spool.code}")
