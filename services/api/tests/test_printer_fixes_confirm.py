"""Confirming a print twice: the print and the ledger always say the same (A4-A8, A52, I265)."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.quantities import format_decimal
from filamentry.core.signals import Provenance
from filamentry.printer.estimates import SuggestedLine
from filamentry.printer.models import Attempt
from filamentry.spools.models import Spool
from filamentry.spools.settlement_result import describe_settlement
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_fixes_support import (
    ATTEMPTS,
    actions_of,
    add_model,
    black_b,
    confirm,
    left_on,
    line,
    log_print,
    plates,
    white,
)
from tests.test_printer_support import Others

pytestmark = pytest.mark.postgres
__all__ = ["black_b", "plates", "white"]

COMPARED = ("spool_id", "channel", "grams", "provenance", "after_weigh_in_g")


def _assert_print_and_ledger_agree(
    client: TestClient, factory: sessionmaker[Session], attempt: dict[str, Any]
) -> None:
    shown = client.get(f"{ATTEMPTS}/{attempt['id']}").json()

    with factory() as session:
        booked = describe_settlement(session, UUID(attempt["id"]), changed=False)

    assert shown["settlement_number"] == booked.number
    assert [[item[name] for name in COMPARED] for item in shown["usage_lines"]] == [
        [_as_json(getattr(item, name)) for name in COMPARED] for item in booked.lines
    ]


def _as_json(value: object) -> object:
    if isinstance(value, Decimal):
        return format_decimal(value)

    return str(value) if isinstance(value, UUID) else value


def test_a4_a6_confirming_the_same_again_leaves_no_trace(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    attempt = log_print(client, name="Hood")
    first = confirm(client, attempt, lines=[line(black_b, "44")]).json()
    history = actions_of(session_factory, attempt)

    again = confirm(client, first, lines=[line(black_b, "44.000")])

    assert again.status_code == 200
    assert again.json() == first
    # A4: one act of the owner, one event.
    assert history == ["attempt.logged", "ledger.consumed"]
    assert actions_of(session_factory, attempt) == history
    assert left_on(session_factory, black_b) == 114


@pytest.mark.parametrize(
    "change",
    [
        {"grams": "45"},
        {"provenance": "measured"},
        {"after_weigh_in_g": "44"},
        {"channel": 2},
        {"spool_id": None},
    ],
)
def test_a7_another_answer_needs_a_correction_and_changes_nothing_without(
    client: TestClient,
    session_factory: sessionmaker[Session],
    plates: Others,
    black_b: UUID,
    change: dict[str, Any],
) -> None:
    attempt = log_print(client, name="Hood")
    first = confirm(client, attempt, lines=[line(black_b, "44")]).json()
    changed = [{**line(black_b, "44"), **change}]

    # Everything in the refused request is refused, the note too.
    refused = confirm(client, first, lines=changed, notes="Never saved")

    assert (refused.status_code, refused.json()["code"]) == (409, "already_settled")
    assert client.get(f"{ATTEMPTS}/{attempt['id']}").json() == first
    assert left_on(session_factory, black_b) == 114

    corrected = confirm(client, first, lines=changed, corrects=1)

    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["settlement_number"] == 2
    _assert_print_and_ledger_agree(client, session_factory, attempt)


def test_a_split_over_two_spools_changes_only_as_a_correction(
    client: TestClient,
    session_factory: sessionmaker[Session],
    plates: Others,
    black_b: UUID,
    white: UUID,
) -> None:
    attempt = log_print(client, name="Hood")
    first = confirm(client, attempt, lines=[line(black_b, "44")]).json()
    split = [line(black_b, "30"), line(white, "14", channel=2)]

    assert confirm(client, first, lines=split).json()["code"] == "already_settled"
    assert (left_on(session_factory, black_b), left_on(session_factory, white)) == (114, 158)

    second = confirm(client, first, lines=split, corrects=1).json()
    # The same lines in another order are the same answer.
    repeated = confirm(client, second, lines=split[::-1]).json()

    assert repeated == second
    assert (left_on(session_factory, black_b), left_on(session_factory, white)) == (128, 144)
    _assert_print_and_ledger_agree(client, session_factory, attempt)


def test_a52_counts_change_without_touching_the_usage(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    _, revision = add_model(session_factory)
    attempt = log_print(client, plate_id=str(plates.add_plate((revision, 2), grams=("41.71",))))
    usage = [line(black_b, "41.71")]
    one_good = [{"revision_id": str(revision), "good": 1, "failed": 1}]
    two_good = [{"revision_id": str(revision), "good": 2, "failed": 0}]

    first = confirm(client, attempt, lines=usage, contents=one_good).json()
    repeated = confirm(client, first, lines=usage, contents=one_good).json()
    history = actions_of(session_factory, attempt)
    better = confirm(client, repeated, lines=usage, contents=two_good).json()

    assert repeated == first
    assert better["contents"][0]["good"] == 2
    assert left_on(session_factory, black_b) == Decimal("116.29")
    assert actions_of(session_factory, attempt) == [*history, "attempt.updated"]


def test_two_different_answers_at_the_same_time_cannot_both_count(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    attempt = log_print(client, name="Hood")
    answers = [line(black_b, "44"), line(black_b, "45", provenance="measured")]

    with ThreadPoolExecutor(max_workers=2) as pool:
        with unit_of_work(session_factory) as holder:
            holder.get(Attempt, UUID(attempt["id"]), with_for_update=True)
            pending = [pool.submit(confirm, client, attempt, lines=[item]) for item in answers]
            wait_until_blocked(session_factory)

        statuses = sorted(item.result(timeout=20).status_code for item in pending)

    assert statuses == [200, 409]
    assert left_on(session_factory, black_b) in (114, 113)
    _assert_print_and_ledger_agree(client, session_factory, attempt)


def test_the_origin_of_the_grams_must_be_one_the_owner_can_claim(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    _, revision = add_model(session_factory)
    sliced = plates.add_plate((revision, 1), grams=("44",))
    named_only = log_print(client, name="Hood")
    matched = log_print(client, plate_id=str(sliced))

    for provenance in ("simulated", "slicer", "observed"):
        refused = confirm(client, named_only, lines=[line(black_b, "44", provenance=provenance)])
        assert (refused.status_code, refused.json()["code"]) == (422, "origin_not_allowed")

    accepted = confirm(client, matched, lines=[line(black_b, "44", provenance="slicer")])

    assert accepted.status_code == 200
    assert left_on(session_factory, black_b) == 114


def test_an_empty_or_double_answer_is_refused(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    _, revision = add_model(session_factory)
    attempt = log_print(client, plate_id=str(plates.add_plate((revision, 4), grams=("44",))))
    counts = [{"revision_id": str(revision), "good": good, "failed": 0} for good in (1, 3)]
    copies = [{"revision_id": str(revision), "copies": number} for number in (1, 3)]
    edited = client.put(
        f"{ATTEMPTS}/{attempt['id']}/contents",
        json={"version": attempt["version"], "contents": copies},
    )

    # Nothing at all is 0 g, so an empty list says nothing.
    assert confirm(client, attempt, lines=[]).status_code == 422
    assert confirm(client, attempt, contents=counts).status_code == 422
    assert edited.status_code == 422


def test_accepting_all_estimates_waits_for_its_spools_without_holding_others(
    client: TestClient,
    session_factory: sessionmaker[Session],
    plates: Others,
    black_b: UUID,
    white: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prints settle in the order they ended, spools are locked in ID order: never a deadlock."""
    first_spool, second_spool = sorted((black_b, white))
    spool_of = {
        log_print(client, name="Ends first", ended_at="2026-01-16T11:00:00Z")["id"]: second_spool,
        log_print(client, name="Ends last")["id"]: first_spool,
    }

    def loaded(session: Session, attempt: Attempt) -> list[SuggestedLine]:
        grams = Decimal(10)

        return [SuggestedLine(1, spool_of[str(attempt.id)], grams, grams, Provenance.MANUAL, False)]

    monkeypatch.setattr("filamentry.printer.estimates.suggestion", loaded)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as other:
            other.scalars(select(Spool).where(Spool.id == first_spool).with_for_update()).one()
            pending = pool.submit(
                client.post,
                f"{ATTEMPTS}/accept-estimates",
                headers={"Idempotency-Key": str(uuid4())},
            )
            wait_until_blocked(session_factory)

            # The second spool must still be free, or the two would wait for each other.
            other.execute(text("SET LOCAL lock_timeout = '2s'"))
            other.scalars(select(Spool).where(Spool.id == second_spool).with_for_update()).one()

        result = pending.result(timeout=20).json()

    assert len(result["accepted"]) == 2
    assert (left_on(session_factory, black_b), left_on(session_factory, white)) == (148, 148)
