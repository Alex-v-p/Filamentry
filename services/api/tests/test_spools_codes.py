"""Finding a spool by its whole code, and what the owner said is in each place of a printer."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotContent, SlotKind, SlotState
from filamentry.spools.slots import NO_PRINTER
from tests.test_spools_support import add_spool

pytestmark = pytest.mark.postgres

LOADED_AT = datetime(2026, 1, 15, 8, tzinfo=UTC)


# --- Codes ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "is_found"),
    [
        ("B-02", True),
        ("b02", True),
        (" b-02 ", True),
        # C32: part of a code gives nothing.
        ("B-0", False),
        ("B-", False),
        ("02", False),
        ("B-2", False),
        ("B-023", False),
        ("black", False),
        ("", False),
        ("%-02", False),
    ],
)
def test_c32_only_a_whole_code_finds_its_spool(
    session: Session, typed: str, is_found: bool
) -> None:
    add_spool(session, "Black A")
    second = add_spool(session, "Black B")

    found = spools.find_by_code(session, typed)

    assert (found.spool_id if found else None) == (second if is_found else None)


def test_a_used_up_spool_is_found_too(session: Session) -> None:
    spool_id = add_spool(session, "Black A")
    spools.retire_spool(session, OWNER, spool_id)

    found = spools.find_by_code(session, "b-01")

    assert found is not None
    assert found.retired


# --- What is in the printer -----------------------------------------------------------------------


def load(
    session: Session,
    printer_id: UUID,
    spool_id: UUID | None,
    channel: int | None = None,
    kind: SlotKind = SlotKind.FEEDER,
) -> None:
    spools.assign_slot(session, OWNER, SlotChange(printer_id, kind, channel, spool_id, LOADED_AT))


def test_an_unknown_slot_is_never_the_same_as_an_empty_one(session: Session) -> None:
    printer_id = uuid4()
    spool_id = add_spool(session)
    load(session, printer_id, spool_id, 2)
    load(session, printer_id, None, 3)

    states = spools.slot_states(session, printer_id, channels=[3, 1, 2])

    assert states.slots == (
        SlotState(SlotKind.FEEDER, 1, SlotContent.UNKNOWN),
        SlotState(SlotKind.FEEDER, 2, SlotContent.SPOOL, spool_id, LOADED_AT),
        SlotState(SlotKind.FEEDER, 3, SlotContent.EMPTY, None, LOADED_AT),
    )
    assert states.holder == SlotState(SlotKind.EXTERNAL, None, SlotContent.UNKNOWN)


def test_a_spool_in_an_unknown_place_is_in_the_printer(session: Session) -> None:
    printer_id = uuid4()
    spool_id = add_spool(session)
    load(session, printer_id, spool_id, kind=SlotKind.UNKNOWN)

    states = spools.slot_states(session, printer_id, channels=[1])

    assert states.slots[-1] == SlotState(
        SlotKind.UNKNOWN, None, SlotContent.SPOOL, spool_id, LOADED_AT
    )


def test_the_holder_is_there_without_a_printer(session: Session) -> None:
    spool_id = add_spool(session)
    load(session, NO_PRINTER, spool_id, kind=SlotKind.EXTERNAL)

    states = spools.slot_states(session, None)

    assert states.slots == ()
    assert states.holder == SlotState(
        SlotKind.EXTERNAL, None, SlotContent.SPOOL, spool_id, LOADED_AT
    )
