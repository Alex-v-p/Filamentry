"""Answers about filament. Every figure is compared with the module that owns it."""

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from filamentry.ai import tools
from filamentry.ai.schemas_ask import WrittenAnswer
from filamentry.core.clock import utc_now
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery
from filamentry.planner import service as planner
from filamentry.printer.models import Printer
from filamentry.spools import service as spools
from tests.test_ai_ask_support import Demo, Factory, Node, load, text_of
from tests.test_catalogue_demo import printer_id

pytestmark = pytest.mark.postgres
__all__ = ["printer_id"]

IN_USE = "Two-tone label is using Black A B-04 and White W-02. Weigh them after it."


def _answer(session: Session, name: str, *, is_new: bool = False) -> WrittenAnswer:
    ids = library.ranked_models(session, LibraryQuery()).model_ids
    model = next(one for one in library.model_summaries(session, ids) if one.name == name)
    answer = tools.filament_answer(session, model, is_new=is_new)
    assert answer is not None

    return answer


def _text(answer: WrittenAnswer) -> str:
    return text_of(answer.model_dump(mode="json"))


def _stop_status(session: Session) -> None:
    """The recording goes on without a status."""
    recorded = session.scalars(select(Printer)).one()
    recorded.clock_wall_at = utc_now()
    recorded.signals = {
        **recorded.signals,
        "status": {**recorded.signals["status"], "observed_at": "2026-01-15T17:00:00+00:00"},
    }
    session.flush()


def test_c3_why_a_job_does_not_fit_has_the_figures_of_the_planner(
    session: Session, printer_id: Any
) -> None:
    answer = _answer(session, "NAS enclosure")
    [amount] = answer.amounts
    white = next(one for one in spools.list_stock(session) if one.spool_id == amount.spool.id)

    values = [amount.on_spool, amount.reserved, amount.needed, amount.together, amount.short]
    assert [None if one is None else one.value for one in values] == [
        "584",
        "565",
        "35",
        "600",
        "16",
    ]
    assert (white.net_g, white.reserved_g) == (Decimal(584), Decimal(565))
    assert amount.is_at_least and amount.spool.code == "W-02"
    assert len(amount.plates) == 6
    assert "White W-02 is at least 16 g short" in _text(answer)


def test_c32_that_11_plates_fit_never_stands_without_the_print_that_uses_the_spools(
    session: Session, printer_id: Any
) -> None:
    said = _text(_answer(session, "NAS enclosure"))

    assert "11 of the 12 plates" in said and IN_USE in said


def test_c23_a_lost_status_means_that_the_print_may_still_be_using_them(
    session: Session, printer_id: Any
) -> None:
    _stop_status(session)

    assert "Two-tone label may still be using Black A B-04 and White W-02" in _text(
        _answer(session, "NAS enclosure")
    )
    assert "may still be using" in _text(_answer(session, "Split Ethernet sleeve", is_new=True))


def test_a_spool_in_use_is_never_said_to_have_free_grams(session: Session, printer_id: Any) -> None:
    answer = _answer(session, "Split Ethernet sleeve", is_new=True)
    said = _text(answer)

    assert said.startswith("Can't say yet")
    assert "needs 17 g with spare" in said
    assert "Two-tone label is still printing from Black A B-04" in said
    assert answer.amounts == [] and "free" not in said.replace("has enough free", "")


def test_no_spool_of_that_filament_is_the_title(session: Session, printer_id: Any) -> None:
    assert _text(_answer(session, "Spool hub adapter")).startswith("No ")


def test_a_missing_estimate_is_said_and_never_guessed(session: Session, printer_id: Any) -> None:
    said = _text(_answer(session, "Filament shelf label"))

    assert said.startswith("I can't tell yet") and " g " not in said


def test_there_is_enough_when_the_planner_says_so(session: Session, printer_id: Any) -> None:
    comb = _answer(session, "Cable comb, 7 slots")

    assert _text(comb).startswith("It fits")
    assert comb.sources


def test_an_answer_changes_no_print_spool_reservation_or_plan(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = Node(monkeypatch)
    demo: Demo = load(session_factory, client, monkeypatch)

    def everything() -> dict[str, list[str]]:
        with session_factory() as session:
            tables = session.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).all()
            owned = [
                one
                for one in tables
                if one.startswith(("library", "spools", "planner", "printer", "imports", "alerts"))
            ]

            return {
                one: sorted(session.scalars(text(f'SELECT r::text FROM "{one}" AS r')))  # noqa: S608
                for one in owned
            }

    before = everything()
    assert len(before) > 20

    for kind in ("explain_spool_fit", "is_there_enough", "print_status", "compare_versions"):
        node.chooses(kind)
        node.texts = [{"title": "{revision_2} fit", "sentences": ["The part is not as high."]}]
        assert demo.ask("Synthetic question?")["status"] == "succeeded"

    assert everything() == before


def test_the_first_check_is_the_one_of_the_planner(session: Session, printer_id: Any) -> None:
    ids = library.ranked_models(session, LibraryQuery()).model_ids
    verdicts = planner.check_models(session, ids, loaded_only=False)
    names = {one.id: one.name for one in library.model_summaries(session, ids)}

    for model_id, verdict in verdicts.items():
        said = _text(_answer(session, names[model_id])) if names[model_id] != "Fan guard" else ""

        if verdict.state == "cannot_judge" and said:
            assert said.startswith(("Can't say yet", "I can't tell yet")), names[model_id]
