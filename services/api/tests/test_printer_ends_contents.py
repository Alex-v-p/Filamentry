"""One event per act, and what stays unknown about a plate and its filaments (N3, N6, N9)."""

from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.library.standings import load_standings
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_fixes_support import (
    ATTEMPTS,
    actions_of,
    add_model,
    black_b,
    confirm,
    line,
    log_print,
    plates,
)
from tests.test_printer_support import Bench, Others, bench, look, others, printer_settings

pytestmark = pytest.mark.postgres
__all__ = ["bench", "black_b", "others", "plates", "printer_settings"]


def _set_contents(
    client: TestClient, attempt: dict[str, Any], copies: dict[UUID, int], **more: Any
) -> dict[str, Any]:
    response = client.put(
        f"{ATTEMPTS}/{attempt['id']}/contents",
        json={
            "version": attempt["version"],
            "contents": [{"revision_id": str(key), "copies": n} for key, n in copies.items()],
            **more,
        },
    )
    assert response.status_code == 200, response.text
    saved: dict[str, Any] = response.json()

    return saved


def _partly_unknown_print(client: TestClient, plates: Others, revision: UUID) -> dict[str, Any]:
    plate_id = plates.add_plate((revision, 1), grams=("10",))
    plates.plates[plate_id] = replace(plates.plates[plate_id], unassigned_objects=("Object_7",))

    return log_print(client, plate_id=str(plate_id))


def test_a4_grams_counts_and_a_verdict_in_one_form_are_one_event(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    _, revision = add_model(session_factory)
    attempt = log_print(client, plate_id=str(plates.add_plate((revision, 2), grams=("10",))))
    logged = actions_of(session_factory, attempt)
    counts = [{"revision_id": str(revision), "good": 2, "failed": 0, "fit": "fit_confirmed"}]

    confirm(client, attempt, lines=[line(black_b, "10")], contents=counts, notes="Fine")

    assert actions_of(session_factory, attempt) == [*logged, "ledger.consumed"]


def test_changing_one_count_leaves_the_rest_of_the_plate_unknown(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    _, revision = add_model(session_factory)
    attempt = _partly_unknown_print(client, plates, revision)

    changed = _set_contents(client, attempt, {revision: 2})
    assert (changed["contents"][0]["copies"], changed["contents_known"]) == (2, False)

    # Also when the plate's objects were linked since: this print was not looked at again.
    plate = UUID(attempt["plate_id"])
    plates.plates[plate] = replace(plates.plates[plate], unassigned_objects=())
    assert not _set_contents(client, changed, {revision: 3})["contents_known"]


def test_the_owner_can_say_that_nothing_else_was_on_the_plate(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    _, revision = add_model(session_factory)
    attempt = _partly_unknown_print(client, plates, revision)

    answered = _set_contents(client, attempt, {revision: 1}, is_everything=True)
    changed = _set_contents(client, answered, {revision: 2})

    assert answered["contents_known"] and changed["contents_known"]


def test_an_empty_form_for_a_print_outside_the_library_changes_nothing(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    attempt = log_print(client, name="Clip for a friend")
    outside = client.put(
        f"{ATTEMPTS}/{attempt['id']}/match",
        json={"version": attempt["version"], "not_in_library": True},
    ).json()
    history = actions_of(session_factory, attempt)

    assert _set_contents(client, outside, {}) == outside
    assert actions_of(session_factory, attempt) == history


def test_unlinked_objects_are_reported_to_every_model_with_a_known_part(
    client: TestClient, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    own_model, guest_model = uuid4(), uuid4()
    own, guest = uuid4(), uuid4()
    refs = {
        revision: RevisionRef(model_id, "Model", uuid4(), None, revision, "a", "untested")  # type: ignore[arg-type]
        for revision, model_id in ((own, own_model), (guest, guest_model))
    }
    monkeypatch.setattr(library, "revision_refs", lambda session, ids: {i: refs[i] for i in ids})
    plate_id = others.add_plate((own, 1), (guest, 1), grams=("30",))
    others.plates[plate_id] = replace(
        others.plates[plate_id], model_id=own_model, unassigned_objects=("Object_7",)
    )

    attempt = log_print(client, plate_id=str(plate_id))
    confirm(client, attempt)

    reported = others.unknown_contents[UUID(attempt["id"])]
    assert [item.model_id for item in reported] == [own_model, guest_model]


def test_unlinked_objects_beside_another_models_part_can_be_stored(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    """The library keeps the plate's own model until its index has room for every model."""
    model_id, own = add_model(session_factory)
    _, guest = add_model(session_factory, "Desk hook")
    plate_id = plates.add_plate((own, 1), (guest, 1), grams=("30",))
    plates.plates[plate_id] = replace(
        plates.plates[plate_id], model_id=model_id, unassigned_objects=("Object_7",)
    )

    saved = confirm(client, log_print(client, plate_id=str(plate_id)))

    assert saved.status_code == 200, saved.text

    with session_factory() as session:
        assert len(library.model_context(session, model_id).prints_with_unknown_contents) == 1


@pytest.mark.xfail(
    strict=True,
    reason="uq_library_prints_unknown_contents has room for one model per print",
)
def test_unlinked_objects_make_the_counts_of_every_model_on_the_plate_unknown(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    own_model, own = add_model(session_factory)
    guest_model, guest = add_model(session_factory, "Desk hook")
    plate_id = plates.add_plate((own, 1), (guest, 1), grams=("30",))
    plates.plates[plate_id] = replace(
        plates.plates[plate_id], model_id=own_model, unassigned_objects=("Object_7",)
    )
    counts = [{"revision_id": str(item), "good": 1, "failed": 0} for item in (own, guest)]

    saved = confirm(client, log_print(client, plate_id=str(plate_id)), contents=counts)
    assert saved.status_code == 200, saved.text

    with session_factory() as session:
        contexts = [library.model_context(session, item) for item in (own_model, guest_model)]
        standings = load_standings(session, [own_model, guest_model])

    assert [len(context.prints_with_unknown_contents) for context in contexts] == [1, 1]
    good = [standings[item][0].revisions[0].copies.good for item in (own_model, guest_model)]
    assert good == [None, None]


def test_a_listed_but_unused_filament_stops_neither_the_estimate_nor_the_material(
    client: TestClient, bench: Bench, others: Others
) -> None:
    plate_id = others.add_plate((uuid4(), 1), grams=("41.71", "0"))
    # Nobody knows what is in the slot that the plate doesn't use.
    others.slots = {1: uuid4()}
    bench.see(look(0))
    bench.see(look(4, PrinterStatus.FINISHED))
    attempt = client.get(ATTEMPTS).json()["items"][0]
    client.put(
        f"{ATTEMPTS}/{attempt['id']}/match",
        json={"version": attempt["version"], "plate_id": str(plate_id)},
    )

    result = client.post(
        f"{ATTEMPTS}/accept-estimates", headers={"Idempotency-Key": str(uuid4())}
    ).json()

    assert result == {"accepted": [attempt["id"]], "skipped": []}
    [settlement] = others.settlements
    assert [item.grams for item in settlement.lines] == [Decimal("41.71")]
    [fact] = others.facts[UUID(attempt["id"])]
    assert fact.material == "PLA"


def test_a_filament_with_unknown_grams_still_asks_the_owner(
    client: TestClient, bench: Bench, others: Others
) -> None:
    plate_id = others.add_plate((uuid4(), 1), grams=("41.71", None))
    others.slots = {1: uuid4(), 2: uuid4()}
    bench.see(look(0))
    bench.see(look(4, PrinterStatus.FINISHED))
    attempt = client.get(ATTEMPTS).json()["items"][0]
    client.put(
        f"{ATTEMPTS}/{attempt['id']}/match",
        json={"version": attempt["version"], "plate_id": str(plate_id)},
    )

    result = client.post(
        f"{ATTEMPTS}/accept-estimates", headers={"Idempotency-Key": str(uuid4())}
    ).json()

    assert [item["reason"] for item in result["skipped"]] == ["estimate_incomplete"]
