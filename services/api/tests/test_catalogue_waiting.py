"""A print that ended and waits for the owner is "Don't know yet" in the filters (D1)."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.core.clock import utc_now
from filamentry.library.contracts import NOT_PRINTED, PrintedWithin, PrintOutcome, ResultChoice
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, UnsettledPrint
from tests.test_catalogue_support import BLACK, PRINTED_AT, MadeLibrary, made_library

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres

ENDED = utc_now() - timedelta(hours=1)


def waiting(revision_id: UUID, *, is_demo: bool = False) -> UnsettledPrint:
    return UnsettledPrint(
        attempt_id=uuid4(),
        name="Box",
        end=PrintEnd.ENDED,
        is_demo=is_demo,
        planned_run_id=None,
        plate_id=None,
        revision_ids=(revision_id,),
        started_at=ENDED - timedelta(hours=1),
        seen_running_until=ENDED,
        ended_by=ENDED,
        usage_confirmed=False,
        filaments=(),
    )


def set_waiting(monkeypatch: pytest.MonkeyPatch, *prints: UnsettledPrint) -> None:
    monkeypatch.setattr(printer, "unsettled_prints", lambda session: list(prints))


def shown(session: Session, **filters: object) -> list[str]:
    found = catalogue.list_models(session, CataloguePage.model_validate(filters))

    return [model.name for model in found.items]


@pytest.mark.parametrize("has_older_print", [False, True], ids=["first", "after a good one"])
def test_a_print_that_waits_counts_as_printed_with_an_unknown_result(
    made_library: MadeLibrary,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    has_older_print: bool,
) -> None:
    box = made_library.add("Names box", BLACK)

    if has_older_print:
        made_library.printed(box, "5", outcome=PrintOutcome.SUCCESS, finished_at=PRINTED_AT)

    set_waiting(monkeypatch, waiting(box.revisions[None]))

    assert shown(session, last_results=[ResultChoice.UNKNOWN]) == ["Names box"]
    assert shown(session, last_results=[ResultChoice.GOOD]) == []
    assert shown(session, last_results=[ResultChoice.NEVER]) == []
    assert shown(session, printed_within=PrintedWithin.DAYS_7) == ["Names box"]
    assert shown(session, printed_within=PrintedWithin.NEVER) == []
    assert shown(session, printers=[NOT_PRINTED]) == []

    choices = catalogue.choices(session, CatalogueView()).library
    counts = {choice.value: choice.count for choice in choices.last_results}
    assert (counts[ResultChoice.UNKNOWN], counts[ResultChoice.NEVER]) == (1, 0)


def test_a_sample_print_says_nothing_about_an_own_model(
    made_library: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    box = made_library.add("Names box", BLACK)
    set_waiting(monkeypatch, waiting(box.revisions[None], is_demo=True))

    assert shown(session, last_results=[ResultChoice.NEVER]) == ["Names box"]


def test_a_stored_print_of_a_plate_waits_and_then_has_its_real_result(
    made_library: MadeLibrary, session: Session, client: TestClient
) -> None:
    box = made_library.add("Names box", BLACK)
    plate_id = made_library.plate(box, "1", {BLACK: "12.5"})
    session.commit()
    attempts = "/api/v1/printer/attempts"

    logged = client.post(
        attempts, json={"status": "finished", "name": "Box", "plate_id": str(plate_id)}
    )
    assert logged.status_code == 201, logged.text
    attempt = logged.json()
    session.expire_all()

    assert shown(session, last_results=[ResultChoice.UNKNOWN]) == ["Names box"]
    assert shown(session, last_results=[ResultChoice.NEVER, ResultChoice.GOOD]) == []

    confirmed = client.post(
        f"{attempts}/{attempt['id']}/confirm",
        json={
            "version": attempt["version"],
            "outcome": "succeeded",
            "contents": [{"revision_id": str(box.revisions[None]), "good": 1, "failed": 0}],
            "lines": [{"spool_id": None, "channel": 1, "grams": None}],
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    session.expire_all()

    assert shown(session, last_results=[ResultChoice.GOOD]) == ["Names box"]
    assert shown(session, last_results=[ResultChoice.UNKNOWN]) == []

    # Its grams are still unknown, so the printer module keeps naming it as unsettled.
    [unsettled] = printer.unsettled_prints(session)
    assert unsettled.usage_confirmed
    choices = catalogue.choices(session, CatalogueView()).library
    counts = {choice.value: choice.count for choice in choices.last_results}
    assert (counts[ResultChoice.GOOD], counts[ResultChoice.UNKNOWN]) == (1, 0)
