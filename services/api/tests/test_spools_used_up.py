"""Used up, in use again, deleting for good, labels and the limits of a spool."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, InvalidInputError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.spools import service as spools
from filamentry.spools.administration import (
    NewReading,
    NewSpool,
    SpoolDescription,
    UsedUpObstacle,
)
from filamentry.spools.contracts import AmountState
from tests.test_activity_sentences_support import the_entry
from tests.test_spools_shelf_support import (
    PRINTER,
    WEIGHED_AFTER,
    at,
    confirm,
    free,
    from_slot,
    load,
    over,
    planned,
    running,
    spool,
    tell,
    weigh_scale,
)
from tests.test_spools_support import (
    PRINT_TIMES,
    add_spool,
    count_events,
    reserve,
    settle,
    stock_of,
    used,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def black_a(session: Session) -> UUID:
    spool_id = spool(session, "Black A", 192)
    load(session, spool_id, 1, at("08:05"))

    return spool_id


def _obstacle(session: Session, spool_id: UUID) -> tuple[UsedUpObstacle, str | None] | None:
    found = spools.used_up_obstacles(session, [spool_id])

    return (found[0].obstacle, found[0].print_label) if found else None


def test_the_first_reason_that_applies_is_named(session: Session, black_a: UUID) -> None:
    """D4, "Mark as used up", and H15.12."""
    label = running(from_slot(1))
    tell(session, label)

    assert _obstacle(session, black_a) == (UsedUpObstacle.PRINT_RUNNING, "Two-tone label")

    done = over(label)
    tell(session, done)

    assert _obstacle(session, black_a) == (UsedUpObstacle.PRINT_NOT_CONFIRMED, "Two-tone label")

    confirm(session, done, used(black_a, None, 1))

    assert _obstacle(session, black_a) == (UsedUpObstacle.GRAMS_UNKNOWN, "Two-tone label")

    weigh_scale(session, black_a, 383, WEIGHED_AFTER)

    assert _obstacle(session, black_a) is None

    reserve(session, planned(black_a, "Plate", "27", "21.54"))

    assert _obstacle(session, black_a) == (UsedUpObstacle.OPEN_RESERVATIONS, None)


def test_several_are_used_up_together_or_not_at_all(session: Session, black_a: UUID) -> None:
    black_b = spool(session, "Black B", 158)
    reserve(session, planned(black_b, "Plate", "27", "21.54"))

    with pytest.raises(ConflictError) as refused:
        spools.retire_spools(session, OWNER, [black_a, black_b])

    assert refused.value.code == "open_reservations"
    assert [one["label"] for one in refused.value.context["spools"]] == ["Black B"]
    assert not stock_of(session, black_a).retired


def test_use_again_can_give_a_new_name(session: Session, black_a: UUID) -> None:
    """H18.21: its name was taken since."""
    spools.retire_spool(session, OWNER, black_a)
    spool(session, "Black A", 500)

    with pytest.raises(ConflictError) as taken, session.begin_nested():
        spools.restore_spool(session, OWNER, black_a)

    assert taken.value.code == "label_in_use"

    spools.restore_spool(session, OWNER, black_a, "Black E")

    assert (stock_of(session, black_a).label, stock_of(session, black_a).retired) == (
        "Black E",
        False,
    )


def test_c16_only_a_used_up_spool_that_no_print_used_can_be_deleted(session: Session) -> None:
    unused, was_used = spool(session, "Black A", 192), spool(session, "Black B", 158)
    settle(session, uuid4(), [used(was_used, 9)])

    with pytest.raises(ConflictError) as in_use:
        spools.delete_spool(session, OWNER, unused)

    spools.retire_spools(session, OWNER, [unused, was_used])

    with pytest.raises(ConflictError) as has_history:
        spools.delete_spool(session, OWNER, was_used)

    assert (in_use.value.code, has_history.value.code) == ("spool_in_use", "spool_was_used")

    spools.delete_spool(session, OWNER, unused)

    with pytest.raises(NotFoundError):
        spools.get_spool(session, unused)

    assert the_entry(session, "spool.deleted").summary == "Deleted Black A B-01\n192 g left."
    # The code is never given out again.
    assert stock_of(session, spool(session, "Black C", 100)).code == "B-03"


def test_a_printed_label_is_remembered(session: Session, black_a: UUID) -> None:
    assert spools.get_spool(session, black_a).label_printed_at is None

    spools.mark_labels_printed(session, [black_a])

    assert spools.get_spool(session, black_a).label_printed_at is not None


def test_slots_that_a_printer_no_longer_has_end(session: Session, black_a: UUID) -> None:
    black_b = spool(session, "Black B", 158)
    load(session, black_b, 4, at("08:05"))
    ended = spools.end_slots(session, PRINTER, keep=[1, 2], at=at("12:00"))

    assert [(one.spool_id, one.loaded_until) for one in ended] == [(black_b, at("12:00"))]
    assert spools.end_slots(session, PRINTER, keep=[1, 2], at=at("12:00")) == []
    assert [one.spool_id for one in spools.slots_at(session, PRINTER, at("13:00"))] == [black_a]


# --- The empty weight and old weighings -----------------------------------------------------------


def test_c24_a_copied_empty_weight_is_a_guess_until_it_is_confirmed(session: Session) -> None:
    black_e = spools.add_spool(
        session,
        OWNER,
        NewSpool(
            SpoolDescription("Black E", "PETG", colour_name="Black"),
            NewReading(gross_g=Decimal(499)),
            tare_g=Decimal(199),
            tare_copied_from="Black D",
        ),
    )
    details = spools.get_spool(session, black_e)

    assert (details.tare_is_guess, details.tare_copied_from) == (True, "Black D")
    assert details.stock.amount_state is AmountState.ROUGH

    spools.record_reading(session, OWNER, black_e, NewReading(gross_g=Decimal(490)))

    assert stock_of(session, black_e).amount_state is AmountState.ROUGH

    spools.correct_tare(session, OWNER, black_e, Decimal(199))
    spools.correct_tare(session, OWNER, black_e, Decimal(199))

    assert stock_of(session, black_e).amount_state is AmountState.MEASURED
    assert count_events(session, "spool.tare_corrected") == 1
    assert the_entry(session, "spool.tare_corrected").summary.startswith("Confirmed the empty")


def test_a_weighing_gets_old_after_the_days_of_the_settings(session: Session) -> None:
    ten_days_ago = utc_now() - timedelta(days=10)
    black_a = spools.add_spool(
        session,
        OWNER,
        NewSpool(
            SpoolDescription("Black A", "PETG"),
            NewReading(Decimal(392), tare_g=Decimal(200), measured_at=ten_days_ago),
        ),
    )

    assert stock_of(session, black_a).amount_state is AmountState.MEASURED

    read = spools.get_preferences(session)
    assert read.weight_old_after_days == 30
    spools.update_preferences(session, OWNER, replace(read, weight_old_after_days=9))

    assert stock_of(session, black_a).amount_state is AmountState.OLD_READING

    with pytest.raises(InvalidInputError):
        current = spools.get_preferences(session)
        spools.update_preferences(session, OWNER, replace(current, weight_old_after_days=366))


# --- Colour-change waste, and slicer against real use ---------------------------------------------


def test_a_print_with_a_plain_gcode_estimate_marks_its_spool_until_it_is_weighed(
    session: Session, black_a: UUID
) -> None:
    """D2, criterion 74."""

    def is_marked() -> bool:
        return stock_of(session, black_a).prints_miss_waste

    label = running(replace(from_slot(1, "21.54"), waste_missing=True))
    tell(session, label)

    assert is_marked()

    done = over(label)
    tell(session, done)
    estimate = replace(used(black_a, "21.54", 1, provenance=Provenance.SLICER), waste_missing=True)
    confirm(session, done, estimate)

    assert is_marked()

    confirm(session, done, used(black_a, 25, 1), corrects=1)

    assert not is_marked()

    confirm(session, done, estimate, corrects=2)
    weigh_scale(session, black_a, 365, WEIGHED_AFTER)

    assert not is_marked()


def test_a_planned_plate_alone_does_not_mark_the_spool(session: Session, black_a: UUID) -> None:
    line = replace(planned(black_a, "Two colours", "27", "21.54"), waste_missing=True)
    reserve(session, line)

    assert not stock_of(session, black_a).prints_miss_waste
    assert free(session, black_a).reserved_misses_waste


def test_s15_the_estimate_of_the_start_is_never_replaced(session: Session, black_a: UUID) -> None:
    attempt_id = uuid4()
    first = replace(used(black_a, 23), estimate_g=Decimal("21.54"), estimate_was_current=True)
    later = replace(used(black_a, 24), estimate_g=Decimal(30), estimate_was_current=False)
    settle(session, attempt_id, [first])
    settle(session, attempt_id, [later], corrects=1)
    [line] = spools.attempt_usage(session, attempt_id).lines

    assert (line.grams, line.estimate_g, line.estimate_was_current) == (
        Decimal(24),
        Decimal("21.54"),
        True,
    )


# --- Cost -----------------------------------------------------------------------------------------


def test_c15_the_last_print_of_a_spool_and_what_it_cost(session: Session) -> None:
    sleeve = add_spool(session, price="21.99", bought_net_g="1000")

    assert spools.last_print_cost(session, sleeve) is None

    settle(session, uuid4(), [used(sleeve, None)])
    print_id = uuid4()
    settle(session, print_id, [used(sleeve, "12.7")], times=PRINT_TIMES)
    last = spools.last_print_cost(session, sleeve)

    assert last is not None
    assert (last.attempt_id, last.cost, last.is_minimum) == (print_id, Decimal("0.279273"), False)


# --- Limits ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "is_allowed"),
    [
        ({"notes": "x" * 4000}, True),
        ({"notes": "x" * 4001}, False),
        ({"lot": "x" * 60, "brand": "x" * 60}, True),
        ({"lot": "x" * 61}, False),
        ({"label": "x" * 61}, False),
        ({"material": "x" * 21}, False),
        ({"price": "10000"}, False),
        ({"bought_net_g": "10001"}, False),
        ({"tare_g": "2001"}, False),
        ({"reading": {"gross_g": "10000", "tare_g": "200"}}, False),
        ({"reading": {"gross_g": "392.123", "tare_g": "200"}}, False),
    ],
)
def test_the_limits_of_what_can_be_typed(
    client: TestClient, change: dict[str, object], is_allowed: bool
) -> None:
    response = client.post(
        "/api/v1/spools", json={"label": "Black A", "material": "PETG", **change}
    )

    assert response.status_code == (201 if is_allowed else 422), response.text


def test_the_days_after_which_a_weight_is_old_are_not_saved_here(client: TestClient) -> None:
    """The settings of the planner are their only writer."""
    address = "/api/v1/spools/settings"

    with unit_of_work() as session:
        read = spools.get_preferences(session)
        spools.update_preferences(session, OWNER, replace(read, weight_old_after_days=14))

    outdated = {"low_stock_g": "50", "weight_old_after_days": 60, "version": read.version}
    assert client.put(address, json=outdated).status_code == 409

    saved = client.put(address, json={**outdated, "version": read.version + 1}).json()

    assert (saved["low_stock_g"], saved["weight_old_after_days"]) == ("50", 14)
