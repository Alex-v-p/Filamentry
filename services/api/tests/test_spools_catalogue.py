"""Adding, finding, describing and retiring spools."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ChangedElsewhereError, ConflictError
from filamentry.spools import service as spools
from filamentry.spools.administration import SpoolFilter, SpoolPreferences
from tests.test_spools_support import (
    PRINT_TIMES,
    add_spool,
    count_events,
    hold,
    reserve,
    settle,
    stock_of,
    used,
)

pytestmark = pytest.mark.postgres


def _found(session: Session, spool_filter: SpoolFilter) -> list[str]:
    details, total = spools.find_spools(session, spool_filter, limit=50, offset=0)

    assert total == len(details)

    return [item.stock.label for item in details]


def test_codes_count_per_letter_and_u_stands_for_an_unknown_colour(session: Session) -> None:
    spool_ids = [
        add_spool(session, "One"),
        add_spool(session, "Two"),
        add_spool(session, "Three", colour="White"),
        add_spool(session, "Four", colour=None, material="PETG"),
        add_spool(session, "Five", colour="3D white"),
    ]

    assert [stock_of(session, spool_id).code for spool_id in spool_ids] == [
        "B-01",
        "B-02",
        "W-01",
        "U-01",
        "U-02",
    ]


def test_a_code_is_not_reused_after_retiring(session: Session) -> None:
    first = add_spool(session)
    spools.retire_spool(session, OWNER, first)

    # The label is free again; the code is not.
    assert stock_of(session, add_spool(session)).code == "B-02"


def test_a48_spools_added_at_once_get_different_codes(
    session_factory: sessionmaker[Session],
) -> None:
    def add(number: int) -> UUID:
        with unit_of_work(session_factory) as session:
            return add_spool(session, f"Black {number}")

    with ThreadPoolExecutor(6) as pool:
        spool_ids = list(pool.map(add, range(6)))

    with session_factory() as session:
        codes = {stock_of(session, spool_id).code for spool_id in spool_ids}

    assert codes == {f"B-0{number}" for number in range(1, 7)}


def test_two_spools_in_use_cannot_share_a_label(session: Session) -> None:
    first = add_spool(session, "Black B")

    with pytest.raises(ConflictError) as refused:
        add_spool(session, "black b")

    assert refused.value.code == "label_in_use"

    spools.retire_spool(session, OWNER, first)
    add_spool(session, "Black B")

    with pytest.raises(ConflictError) as restored:
        spools.restore_spool(session, OWNER, first)

    assert restored.value.code == "label_in_use"


def test_a_spool_with_open_reservations_cannot_be_retired(session: Session) -> None:
    black_b = add_spool(session)
    run_id = uuid4()
    reserve(session, hold(black_b, run_id))

    for _ in ("held", "awaiting settlement"):
        with pytest.raises(ConflictError) as refused:
            spools.retire_spool(session, OWNER, black_b)

        assert refused.value.code == "open_reservations"
        spools.await_settlement(session, run_id, PRINT_TIMES)

    settle(session, uuid4(), [used(black_b, 44)], run_id=run_id)
    spools.retire_spool(session, OWNER, black_b)
    spools.retire_spool(session, OWNER, black_b)

    assert spools.list_stock(session) == []
    assert stock_of(session, black_b).retired
    assert count_events(session, "spool.retired") == 1

    spools.restore_spool(session, OWNER, black_b)

    assert [stock.net_g for stock in spools.list_stock(session)] == [114]


def test_an_edit_from_an_outdated_screen_is_refused(session: Session) -> None:
    black_b = add_spool(session)
    read = spools.get_spool(session, black_b)
    renamed = replace(read.description, label="Shelf 2")
    spools.update_spool(session, OWNER, black_b, renamed, version_read=read.version)

    with pytest.raises(ChangedElsewhereError):
        spools.update_spool(session, OWNER, black_b, read.description, version_read=read.version)

    assert stock_of(session, black_b).label == "Shelf 2"
    assert stock_of(session, black_b).code == "B-01"


def test_a_settled_print_does_not_make_an_open_edit_form_fail(session: Session) -> None:
    black_b = add_spool(session)
    read = spools.get_spool(session, black_b)
    settle(session, uuid4(), [used(black_b, 44)])
    noted = replace(read.description, notes="Dried")
    spools.update_spool(session, OWNER, black_b, noted, version_read=read.version)

    assert spools.get_spool(session, black_b).description.notes == "Dried"


def test_a_plan_only_goes_stale_when_an_edit_matters_to_it(session: Session) -> None:
    black_b = add_spool(session)
    revision = stock_of(session, black_b).stock_revision
    read = spools.get_spool(session, black_b)
    noted = replace(read.description, notes="Dried")
    spools.update_spool(session, OWNER, black_b, noted, version_read=read.version)

    assert stock_of(session, black_b).stock_revision == revision

    read = spools.get_spool(session, black_b)
    other_material = replace(read.description, material="PLA")
    spools.update_spool(session, OWNER, black_b, other_material, version_read=read.version)

    assert stock_of(session, black_b).stock_revision > revision


def test_spools_are_found_by_text_material_and_low_stock(session: Session) -> None:
    add_spool(session, "Black B", 158)
    add_spool(session, "Nearly empty", 40, colour="White")
    add_spool(session, "Mystery", None, colour="Red", material="PLA")

    assert _found(session, SpoolFilter(text="b-0")) == ["Black B"]
    assert _found(session, SpoolFilter(text="100%")) == []
    assert _found(session, SpoolFilter(material="pla")) == ["Mystery"]

    # An unknown amount is not low: nobody knows.
    assert _found(session, SpoolFilter(low_stock_only=True)) == ["Nearly empty"]


def test_the_low_stock_limit_can_be_changed_and_turned_off(session: Session) -> None:
    add_spool(session, "Black B", 158)
    read = spools.get_preferences(session)

    assert spools.low_stock(session) == []

    spools.update_preferences(session, OWNER, SpoolPreferences(Decimal(158), read.version))

    assert [stock.label for stock in spools.low_stock(session)] == ["Black B"]

    with pytest.raises(ChangedElsewhereError):
        spools.update_preferences(session, OWNER, SpoolPreferences(None, read.version))

    current = spools.get_preferences(session)
    spools.update_preferences(session, OWNER, SpoolPreferences(None, current.version))

    assert spools.low_stock(session) == []
