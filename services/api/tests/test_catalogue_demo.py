"""The library page on the sample data, at the moment of the design: Thu 15 January 2026, 18:16.

The sample label prints from Black A and White and nobody knows how much it takes. Slot 3 is empty
and slot 4 is unknown.
"""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CatalogueView
from filamentry.catalogue.schemas import FitRow, FitsAnswer
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.core.signals import SignalState
from filamentry.demo.data import at
from filamentry.demo.seed import load_demo
from filamentry.library.saved_filters import SpoolScope
from filamentry.planner import service as planner
from filamentry.planner.contracts import CannotJudgeCode
from filamentry.printer import candidates
from filamentry.printer import service as printer_service
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    PrinterStatus,
    SourceKind,
)
from filamentry.printer.fact_schemas import CandidateFact
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.spools.contracts import SlotKind

pytestmark = pytest.mark.postgres

NOW = at("2026-01-15 18:16")
STARTED = at("2026-01-15 18:01")


def signal(value: object) -> dict[str, object]:
    return {"value": value, "observed_at": NOW.isoformat(), "reported": SignalState.FRESH}


def recorded_step(session: Session) -> Printer:
    """What the worker reads from the recording at the step of 18:16, with four slots."""
    recorded = printer_service.followed_printer(session, SourceKind.DEMO)
    assert recorded is not None

    recorded.clock_at = NOW
    recorded.clock_wall_at = utc_now()
    recorded.last_observed_at = NOW
    recorded.signals = {
        "status": signal(PrinterStatus.PRINTING),
        "channels": signal([{"channel": number} for number in (1, 2, 3, 4)]),
    }
    session.flush()

    return recorded


def start_label(session: Session, printer_id: UUID) -> None:
    """Prints from slots 1 and 2, without a linked estimate."""
    job = Job(
        printer_id=printer_id,
        external_id="label",
        occurrence=1,
        label="Two-tone label",
        channels=[1, 2],
        first_seen_at=STARTED,
        last_seen_at=NOW,
        last_state=PrinterStatus.PRINTING,
    )
    session.add(job)
    session.flush()
    session.add(
        Attempt(
            printer_id=printer_id,
            observed_job_id=job.id,
            origin=AttemptOrigin.OBSERVED,
            state=AttemptState.RUNNING,
            label="Two-tone label",
            simulated=True,
            started_at=STARTED,
            usage_lines=[],
        )
    )
    printer_service.report_open_prints(session)


@pytest.fixture
def printer_id(session: Session, monkeypatch: pytest.MonkeyPatch) -> UUID:
    """The seed command loads the demo and its slots; then the recording is read and prints."""
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()
    load_demo(session)
    printer_id = recorded_step(session).id
    start_label(session, printer_id)

    return printer_id


def names(rows: list[FitRow]) -> set[str]:
    return {row.model.name for row in rows}


def sections(answer: FitsAnswer) -> tuple[int, int, int]:
    return len(answer.fits), len(answer.cannot_judge), len(answer.does_not_fit)


def test_the_seeded_shelf_label_is_a_candidate_for_the_recorded_print(
    session: Session, printer_id: UUID
) -> None:
    attempt = session.scalars(select(Attempt).where(Attempt.printer_id == printer_id)).one()
    found = candidates.candidates_for(session, attempt.id)
    [label] = [row for row in found.items if row.model_name == "Filament shelf label"]

    assert (label.name, label.colours, label.time) == (
        CandidateFact.MATCHES,
        CandidateFact.MATCHES,
        CandidateFact.UNKNOWN,
    )
    assert attempt.plate_id is None


def test_c10_free_filament_beside_the_plan_gives_2_7_and_4(
    session: Session, printer_id: UUID
) -> None:
    answer = catalogue.fits(session, CatalogueView())
    [enclosure] = [one for one in answer.fits if one.model.name == "NAS enclosure"]

    assert names(answer.fits) == {"Cable comb, 7 slots", "NAS enclosure"}
    assert [part.name for part in enclosure.verdict.left_out_optional] == ["Nut holder"]
    assert enclosure.verdict.plates_fitting == 11
    assert sections(answer) == (2, 7, 4)


def test_c47_only_spools_in_the_printer_beside_the_plan_gives_0_8_and_5(
    session: Session, printer_id: UUID
) -> None:
    answer = catalogue.fits(session, CatalogueView(loaded_only=True))

    assert "NAS enclosure" in names(answer.does_not_fit)
    assert sections(answer) == (0, 8, 5)


def test_without_a_plan_2_fit_9_are_unknown_and_2_do_not(
    session: Session, printer_id: UUID
) -> None:
    planner.remove_sample_plan(session)
    answer = catalogue.fits(session, CatalogueView())

    assert names(answer.fits) == {"Cable comb, 7 slots", "Split Ethernet sleeve"}
    assert names(answer.does_not_fit) == {"Spool hub adapter", "Hex bit tray"}
    assert sections(answer) == (2, 9, 2)

    counted = catalogue.choices(session, CatalogueView(fits_on_hand=SpoolScope.FREE)).on_hand
    assert counted is not None
    assert (counted.fits, counted.cannot_judge, counted.does_not_fit) == (2, 9, 2)


def test_only_spools_in_the_printer_without_a_plan_gives_0_that_fit_10_unknown_and_3_that_do_not(
    session: Session, printer_id: UUID
) -> None:
    planner.remove_sample_plan(session)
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
    """The library has no spool of the owner's own, so with the recording off nothing fits."""
    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    get_settings.cache_clear()

    assert catalogue.fits(session, CatalogueView()).fits == []


def test_before_the_printer_reports_its_slots_nothing_is_ruled_out_for_lack_of_slots(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The seed command alone: the slots are filled in, and nothing was read from the printer."""
    monkeypatch.setenv("FILAMENTRY_REPLAY_URL", "http://replay.internal.test:8793")
    get_settings.cache_clear()
    load_demo(session)

    answer = catalogue.fits(session, CatalogueView(loaded_only=True))

    # The enclosure needs three more black spools than slot 1 holds.
    enclosure = next(row for row in answer.cannot_judge if row.model.name == "NAS enclosure")
    reason = enclosure.verdict.reason
    assert reason is not None and reason.slot is not None
    assert (reason.code, reason.slot.slot_kind) == (CannotJudgeCode.SLOT_UNKNOWN, SlotKind.UNKNOWN)
    # There is no blue and no red spool at all.
    assert names(answer.does_not_fit) == {
        "Spool hub adapter",
        "Hex bit tray",
        "Two-piece sample",
    }
