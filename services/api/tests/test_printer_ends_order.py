"""Two requests never wait for each other in a circle: prints, spools, models, each by ID.

Another session holds the first lock a request needs. While the request waits for it, everything
that comes later in the order must still be free.
"""

from concurrent.futures import Future, ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.signals import Provenance
from filamentry.library.models import Model
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.estimates import SuggestedLine
from filamentry.printer.models import Attempt
from filamentry.spools.models import Spool
from tests.test_library_parts import wait_until_blocked
from tests.test_printer_fixes_support import (
    ATTEMPTS,
    add_model,
    black_b,
    confirm,
    line,
    log_print,
    plates,
)
from tests.test_printer_support import Bench, Others, bench, look, printer_settings
from tests.test_spools_support import hold, reserve

pytestmark = pytest.mark.postgres
__all__ = ["bench", "black_b", "plates", "printer_settings"]

type Lockable = type[Attempt] | type[Model] | type[Spool]


def _lock(session: Session, table: Lockable, row_id: UUID) -> None:
    session.execute(text("SET LOCAL lock_timeout = '2s'"))
    session.execute(select(table.id).where(table.id == row_id).with_for_update()).one()


def _run_while_held(
    factory: sessionmaker[Session],
    held: tuple[Lockable, UUID],
    still_free: tuple[Lockable, UUID],
    request: Any,
) -> Any:
    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(factory) as other:
            _lock(other, *held)
            pending: Future[Any] = pool.submit(request)
            wait_until_blocked(factory)
            _lock(other, *still_free)

        return pending.result(timeout=20)


def _accept_all(client: TestClient) -> Any:
    return client.post(f"{ATTEMPTS}/accept-estimates", headers={"Idempotency-Key": str(uuid4())})


def test_a_verdict_waits_until_the_spools_are_locked(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others, black_b: UUID
) -> None:
    model_id, revision = add_model(session_factory)
    attempt = log_print(client, plate_id=str(plates.add_plate((revision, 1), grams=("10",))))
    counts = [{"revision_id": str(revision), "good": 1, "failed": 0, "fit": "fit_confirmed"}]

    saved = _run_while_held(
        session_factory,
        (Spool, black_b),
        (Model, model_id),
        lambda: confirm(client, attempt, lines=[line(black_b, "10")], contents=counts),
    )

    assert saved.status_code == 200, saved.text


def test_verdicts_on_two_models_lock_them_in_id_order(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    models = sorted(add_model(session_factory, name) for name in ("Rail", "Hook"))
    (first_model, first), (second_model, second) = models
    plate = plates.add_plate((first, 1), (second, 1), grams=("10",))
    attempt = log_print(client, plate_id=str(plate))
    # The form lists the parts the other way round.
    counts = [
        {"revision_id": str(revision), "good": 1, "failed": 0, "fit": "fit_confirmed"}
        for revision in (second, first)
    ]

    saved = _run_while_held(
        session_factory,
        (Model, first_model),
        (Model, second_model),
        lambda: confirm(client, attempt, contents=counts),
    )

    assert saved.status_code == 200, saved.text


def test_accepting_all_estimates_locks_every_model_before_the_first_print(
    client: TestClient,
    session_factory: sessionmaker[Session],
    plates: Others,
    black_b: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = sorted(add_model(session_factory, name) for name in ("Rail", "Hook"))
    (first_model, first), (second_model, second) = models
    grams = Decimal(10)
    monkeypatch.setattr(
        "filamentry.printer.estimates.suggestion",
        lambda session, attempt: [
            SuggestedLine(1, black_b, grams, grams, Provenance.MANUAL, False)
        ],
    )

    # The print of the second model ended first, so it is settled and reported first.
    for revision, ended_at in ((second, "2026-01-16T11:00:00Z"), (first, "2026-01-16T12:00:00Z")):
        plate = plates.add_plate((revision, 1), grams=("10",))
        log_print(client, plate_id=str(plate), ended_at=ended_at)

    result = _run_while_held(
        session_factory,
        (Model, first_model),
        (Model, second_model),
        lambda: _accept_all(client),
    ).json()

    assert (len(result["accepted"]), result["skipped"]) == (2, [])


def test_accepting_all_estimates_locks_the_prints_in_id_order(
    client: TestClient, session_factory: sessionmaker[Session], plates: Others
) -> None:
    ends = ("2026-01-16T12:00:00Z", "2026-01-16T11:00:00Z")
    first, second = sorted(
        UUID(log_print(client, name="Hood", ended_at=ended_at)["id"]) for ended_at in ends
    )

    accepted = _run_while_held(
        session_factory, (Attempt, first), (Attempt, second), lambda: _accept_all(client)
    )

    assert accepted.status_code == 200, accepted.text


def test_merging_locks_both_prints_in_id_order(
    client: TestClient, session_factory: sessionmaker[Session], bench: Bench, plates: Others
) -> None:
    bench.see(look(0))
    observed = client.get(ATTEMPTS).json()["items"][0]
    manual = log_print(
        client,
        name="Bracket",
        printer_id=observed["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(600).observed_at.isoformat(),
    )
    assert UUID(observed["id"]) < UUID(manual["id"])

    merged = _run_while_held(
        session_factory,
        (Attempt, UUID(observed["id"])),
        (Attempt, UUID(manual["id"])),
        lambda: client.post(
            f"{ATTEMPTS}/{manual['id']}/merge",
            json={"version": manual["version"], "other_attempt_id": observed["id"]},
        ),
    )

    assert merged.status_code == 200, merged.text


def test_merging_locks_the_spools_of_the_planned_run_before_the_models(
    client: TestClient,
    session_factory: sessionmaker[Session],
    bench: Bench,
    plates: Others,
    black_b: UUID,
) -> None:
    model_id, revision = add_model(session_factory)
    run_id = uuid4()

    with unit_of_work(session_factory) as session:
        reserve(session, hold(black_b, run_id, "10", "10"))

    bench.see(look(0))
    bench.see(look(600, PrinterStatus.FINISHED))
    observed = client.get(ATTEMPTS).json()["items"][0]
    manual = log_print(
        client,
        plate_id=str(plates.add_plate((revision, 1), grams=("10",))),
        planned_run_id=str(run_id),
        printer_id=observed["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(600).observed_at.isoformat(),
    )

    merged = _run_while_held(
        session_factory,
        (Spool, black_b),
        (Model, model_id),
        lambda: client.post(
            f"{ATTEMPTS}/{observed['id']}/merge",
            json={"version": observed["version"], "other_attempt_id": manual["id"]},
        ),
    )

    assert merged.status_code == 200, merged.text
    assert merged.json()["planned_run_id"] == str(run_id)
