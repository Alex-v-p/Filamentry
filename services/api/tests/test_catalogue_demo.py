"""The library page on the sample data, at the moment of the design: Thu 15 January 2026, 18:16.

The sample label prints from Black A and White and nobody knows how much it takes. Slot 3 is empty
and slot 4 is unknown.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CatalogueView
from filamentry.catalogue.schemas import FitRow, FitsAnswer
from filamentry.demo.data import at
from filamentry.demo.seed import load_demo
from filamentry.library.saved_filters import SpoolScope
from filamentry.printer import service as printer
from filamentry.printer.contracts import (
    PrintEnd,
    PrintFilament,
    SourceKind,
    SourceState,
    SpoolOfPrint,
    UnsettledPrint,
)
from filamentry.spools import service as spools
from filamentry.spools.contracts import SlotChange, SlotKind

pytestmark = pytest.mark.postgres

NOW = at("2026-01-15 18:16")
STARTED = at("2026-01-15 17:30")


def spool_id(session: Session, code: str) -> UUID:
    found = spools.find_by_code(session, code)
    assert found is not None

    return found.spool_id


def set_source(monkeypatch: pytest.MonkeyPatch, kind: SourceKind, printer_id: UUID) -> None:
    source = SourceState(kind, printer_id, NOW, (1, 2, 3, 4))
    monkeypatch.setattr(printer, "source_state", lambda session: source)


def label_print(session: Session, started: datetime) -> UnsettledPrint:
    """Two colours, from Black A and White, without a linked estimate."""
    filaments = tuple(
        PrintFilament(channel, (SpoolOfPrint(spool_id(session, code), True, started),), None)
        for channel, code in enumerate(("B-04", "W-02"), start=1)
    )

    return UnsettledPrint(
        attempt_id=uuid4(),
        name="Two-tone label",
        end=PrintEnd.RUNNING,
        is_demo=True,
        planned_run_id=None,
        plate_id=None,
        revision_ids=(),
        started_at=started,
        seen_running_until=NOW,
        ended_by=None,
        usage_confirmed=False,
        filaments=filaments,
    )


@pytest.fixture
def printer_id(session: Session, monkeypatch: pytest.MonkeyPatch) -> UUID:
    load_demo(session)
    printer_id = uuid4()
    set_source(monkeypatch, SourceKind.DEMO, printer_id)

    places = [
        (SlotKind.FEEDER, 1, spool_id(session, "B-04")),
        (SlotKind.FEEDER, 2, spool_id(session, "W-02")),
        (SlotKind.FEEDER, 3, None),
        (SlotKind.EXTERNAL, None, None),
    ]

    for kind, channel, loaded in places:
        spools.assign_slot(session, OWNER, SlotChange(printer_id, kind, channel, loaded))

    running = label_print(session, STARTED)
    monkeypatch.setattr(printer, "unsettled_prints", lambda session: [running])

    return printer_id


def names(rows: list[FitRow]) -> set[str]:
    return {row.model.name for row in rows}


def sections(answer: FitsAnswer) -> tuple[int, int, int]:
    return len(answer.fits), len(answer.cannot_judge), len(answer.does_not_fit)


def test_free_filament_gives_2_that_fit_9_unknown_and_2_that_do_not(
    session: Session, printer_id: UUID
) -> None:
    answer = catalogue.fits(session, CatalogueView())

    assert names(answer.fits) == {"Cable comb, 7 slots", "Split Ethernet sleeve"}
    assert names(answer.does_not_fit) == {"Spool hub adapter", "Hex bit tray"}
    assert sections(answer) == (2, 9, 2)

    counted = catalogue.choices(session, CatalogueView(fits_on_hand=SpoolScope.FREE)).on_hand
    assert counted is not None
    assert (counted.fits, counted.cannot_judge, counted.does_not_fit) == (2, 9, 2)


def test_only_spools_in_the_printer_gives_0_that_fit_10_unknown_and_3_that_do_not(
    session: Session, printer_id: UUID
) -> None:
    answer = catalogue.fits(session, CatalogueView(loaded_only=True))

    assert names(answer.does_not_fit) == {"NAS enclosure", "Spool hub adapter", "Hex bit tray"}
    assert sections(answer) == (0, 10, 3)


def test_c9_black_petg_under_50_and_under_20_g(session: Session, printer_id: UUID) -> None:
    black_petg = CatalogueView(materials=("PETG",), colours=("Black",), max_grams=Decimal(50))

    answer = catalogue.grams(session, black_petg)

    assert [row.grams for row in answer.matches] == [
        Decimal("12.5"),
        Decimal("12.5"),
        Decimal("12.7"),
        Decimal("21.54"),
    ]
    assert [row.model.name for row in answer.matches][2:] == [
        "Split Ethernet sleeve",
        "NAS enclosure",
    ]
    assert [row.model.name for row in answer.no_estimate] == ["Filament shelf label"]

    under_20 = black_petg.model_copy(update={"max_grams": Decimal(20)})
    assert len(catalogue.grams(session, under_20).matches) == 3


def test_the_saved_search_of_the_demo_counts_its_four_models(
    session: Session, printer_id: UUID
) -> None:
    [saved] = catalogue.contents(session).saved_searches

    assert saved.models == 4


def test_sample_models_use_sample_spools_only_while_the_demo_is_the_source(
    session: Session, printer_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The library has no spool of the owner's own, so with another source nothing fits."""
    set_source(monkeypatch, SourceKind.OWN, printer_id)

    assert catalogue.fits(session, CatalogueView()).fits == []
