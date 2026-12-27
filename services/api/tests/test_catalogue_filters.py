"""The filters that need more than the library: grams, estimates and what fits the spools."""

import time
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.catalogue.schemas import FitRow, GramRow
from filamentry.core.signals import Provenance
from filamentry.imports.contracts import PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import Choice, LibraryQuery, PartKind, PrintOutcome, Ranking
from filamentry.library.saved_filters import EstimateChoice, SavedFilters, SavedSort, SpoolScope
from filamentry.planner import service as planner
from filamentry.planner.contracts import (
    CannotJudgeCode,
    FilamentNeed,
    GramsSource,
    MaterialState,
    MaterialVerdict,
    ModelNeeds,
    PlateNeed,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.material_check import HeldPlate, judge
from filamentry.planner.on_hand import OnHand
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind, SourceState
from filamentry.spools import service as spools
from tests.test_catalogue_support import (
    BLACK,
    PRINTED_AT,
    WHITE,
    MadeLibrary,
    MadeModel,
    made_library,
)
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres

ORANGE = ("PLA", "Orange")
BLACK_PETG = CatalogueView(materials=("PETG",), colours=("Black",), max_grams=Decimal(50))


@pytest.fixture
def demo(made_library: MadeLibrary) -> MadeLibrary:
    """The models that C9 is about, with a few that it must leave out."""
    enclosure = made_library.add(
        "NAS enclosure",
        WHITE,
        BLACK,
        parts={
            "Clip test": PartKind.TEST,
            "Rear sleeve": PartKind.NEEDED,
            "Frame": PartKind.NEEDED,
        },
    )
    made_library.plate(enclosure, "01", {BLACK: "21.54"}, "Clip test")
    made_library.plate(enclosure, "05", {BLACK: "133.14"}, "Rear sleeve")
    made_library.plate(enclosure, "04", {WHITE: "287.40"}, "Frame")

    sleeve = made_library.add("Split Ethernet sleeve", BLACK)
    made_library.printed(sleeve, "12.7")

    comb = made_library.add("Cable comb", ORANGE)
    made_library.plate(comb, "1", {ORANGE: "18"}, source=Provenance.MANUAL)

    made_library.add("Four-bay gauge", WHITE)
    made_library.add("Filament shelf label", BLACK, WHITE)

    for name in ("Two-piece sample", "Two-piece sample again"):
        sample = made_library.add(name, BLACK, WHITE)
        made_library.plate(sample, "1", {BLACK: "12.50"})
        made_library.plate(sample, "2", {BLACK: "15", WHITE: "5"})

    return made_library


def names(rows: list[GramRow] | list[FitRow]) -> list[str]:
    return [row.model.name for row in rows]


def shown(session: Session, view: CataloguePage) -> list[str]:
    return [model.name for model in catalogue.list_models(session, view).items]


# --- "Filament needed" ----------------------------------------------------------------------------


def test_c9_black_petg_under_50_g(demo: MadeLibrary, session: Session) -> None:
    answer = catalogue.grams(session, BLACK_PETG)

    assert [
        (row.model.name, row.plate and row.plate.number, row.grams, row.source)
        for row in answer.matches
    ] == [
        ("Two-piece sample", "1", Decimal("12.5"), GramsSource.SLICER),
        ("Two-piece sample again", "1", Decimal("12.5"), GramsSource.SLICER),
        ("Split Ethernet sleeve", None, Decimal("12.7"), GramsSource.LAST_PRINT),
        ("NAS enclosure", "01", Decimal("21.54"), GramsSource.SLICER),
    ]
    assert [row.more_matching_plates for row in answer.matches] == [1, 1, 0, 0]
    assert [row.reserve_g for row in answer.matches] == [17, 17, 17, 27]
    assert names(answer.no_estimate) == ["Filament shelf label"]
    assert answer.material_unknown == []

    under_20 = catalogue.grams(session, BLACK_PETG.model_copy(update={"max_grams": Decimal(20)}))
    assert len(under_20.matches) == 3


def test_the_grams_and_the_filament_are_about_the_same_plate(
    demo: MadeLibrary, session: Session
) -> None:
    """White takes 5 g on plate 2 of the samples; that says nothing about black."""
    white = CatalogueView(colours=("White",), max_grams=Decimal(10))
    black = CatalogueView(colours=("Black",), max_grams=Decimal(10))

    assert names(catalogue.grams(session, white).matches) == [
        "Two-piece sample",
        "Two-piece sample again",
    ]
    assert catalogue.grams(session, black).matches == []


def test_exactly_the_limit_is_not_under_it(made_library: MadeLibrary, session: Session) -> None:
    model = made_library.add("Hook", BLACK)
    made_library.plate(model, "1", {BLACK: "50.00"})

    assert catalogue.grams(session, BLACK_PETG).matches == []
    above = BLACK_PETG.model_copy(update={"max_grams": Decimal("50.01")})
    assert names(catalogue.grams(session, above).matches) == ["Hook"]


def test_a_file_without_its_material_stands_apart(
    made_library: MadeLibrary, session: Session
) -> None:
    model = made_library.add("Hook", (None, "Black"))
    made_library.plate(model, "1", {(None, "Black"): "12.50"})
    answer = catalogue.grams(session, BLACK_PETG)

    assert (answer.matches, answer.no_estimate) == ([], [])
    [row] = answer.material_unknown
    assert (row.grams, row.colour_name, row.material) == (Decimal("12.5"), "Black", None)
    assert catalogue.list_models(session, CataloguePage(**dict(BLACK_PETG))).total == 0


def test_a_row_says_what_its_grams_mean_for_the_spools(demo: MadeLibrary, session: Session) -> None:
    add_spool(session, "Black D", 40)
    rows = {row.model.name: row for row in catalogue.grams(session, BLACK_PETG).matches}
    sleeve = rows["Split Ethernet sleeve"].on_spools

    assert sleeve is not None and sleeve.least_left is not None
    assert (sleeve.least_left.free_g, sleeve.least_left.left_g) == (Decimal(40), Decimal(23))
    # Only the shown plate counts here, not the other plates of the model.
    enclosure = rows["NAS enclosure"].on_spools
    assert enclosure is not None and enclosure.state is MaterialState.FITS


def test_an_old_estimate_matches_but_says_nothing_about_the_spools(
    made_library: MadeLibrary, session: Session
) -> None:
    model = made_library.add("Hook", BLACK)
    made_library.plate(model, "1", {BLACK: "12"})
    [revision_id] = model.revisions.values()
    part_id = library.revision_refs(session, [revision_id])[revision_id].part_id
    # Another revision comes into use, so the figures are old (D3, E9).
    made_library.revise(part_id, "2")

    [row] = catalogue.grams(session, BLACK_PETG).matches

    assert (row.grams, row.on_spools) == (Decimal(12), None)


def test_the_list_and_the_rows_show_the_same_models(demo: MadeLibrary, session: Session) -> None:
    rows = names(catalogue.grams(session, BLACK_PETG).matches)

    assert set(shown(session, CataloguePage(**dict(BLACK_PETG)))) == set(rows)


# --- Order and estimates --------------------------------------------------------------------------


def test_least_filament_first_uses_the_total_and_keeps_unknown_last(
    demo: MadeLibrary, session: Session
) -> None:
    least = shown(session, CataloguePage(sort=SavedSort.LEAST_FILAMENT))
    most = shown(session, CataloguePage(sort=SavedSort.LEAST_FILAMENT, reverse=True))

    # 12.7, 18, 32.50 twice and 442.08 g; equal ones stay in the order of their names.
    assert least == [
        "Split Ethernet sleeve",
        "Cable comb",
        "Two-piece sample",
        "Two-piece sample again",
        "NAS enclosure",
        "Filament shelf label",
        "Four-bay gauge",
    ]
    assert most == [
        "NAS enclosure",
        "Two-piece sample",
        "Two-piece sample again",
        "Cable comb",
        "Split Ethernet sleeve",
        "Filament shelf label",
        "Four-bay gauge",
    ]


def test_a_total_with_too_few_pieces_sorts_last(
    made_library: MadeLibrary, session: Session
) -> None:
    short = made_library.add("Short set", BLACK, quantity=3)
    made_library.plate(short, "1", {BLACK: "1"})
    made_library.plate(short, "2", {BLACK: "1"})
    heavy = made_library.add("Heavy", BLACK)
    made_library.plate(heavy, "1", {BLACK: "500"})

    for reverse in (False, True):
        page = CataloguePage(sort=SavedSort.LEAST_FILAMENT, reverse=reverse)

        assert shown(session, page) == ["Heavy", "Short set"]


def test_plates_with_too_few_pieces_are_no_missing_estimate(
    made_library: MadeLibrary, session: Session
) -> None:
    short = made_library.add("Short set", BLACK, quantity=3)
    made_library.plate(short, "1", {BLACK: "10"})
    made_library.plate(short, "2", {BLACK: "10"})

    assert shown(session, CataloguePage(estimates=(EstimateChoice.SLICER,))) == ["Short set"]
    assert shown(session, CataloguePage(estimates=(EstimateChoice.NONE,))) == []

    answer = catalogue.grams(session, CatalogueView(max_grams=Decimal(5)))

    assert names(answer.matches) == names(answer.no_estimate) == []


def test_the_grams_of_a_last_print_are_no_estimate(demo: MadeLibrary, session: Session) -> None:
    def having(choice: EstimateChoice) -> set[str]:
        return set(shown(session, CataloguePage(estimates=(choice,))))

    assert having(EstimateChoice.ENTERED) == {"Cable comb"}
    assert having(EstimateChoice.SLICER) == {
        "NAS enclosure",
        "Two-piece sample",
        "Two-piece sample again",
    }
    assert having(EstimateChoice.NONE) == {
        "Split Ethernet sleeve",
        "Four-bay gauge",
        "Filament shelf label",
    }


# --- Choices --------------------------------------------------------------------------------------


def counted(choices: tuple[Choice, ...] | list[Choice]) -> dict[str, int]:
    return {choice.value: choice.count for choice in choices}


def test_choices_count_with_the_other_filters_as_they_are(
    demo: MadeLibrary, session: Session
) -> None:
    under_50 = catalogue.choices(session, CatalogueView(max_grams=Decimal(50)))

    assert under_50.total == 5
    assert counted(under_50.library.materials) == {"PETG": 4, "PLA": 1}
    # The enclosure has white too, but no plate with less than 50 g of it.
    assert counted(under_50.library.colours) == {"Black": 4, "White": 2, "Orange": 1}
    assert counted(under_50.estimates) == {"slicer": 3, "entered": 1, "none": 1}

    slicer = catalogue.choices(session, CatalogueView(estimates=(EstimateChoice.SLICER,)))
    # A choice that leaves nothing is still there.
    assert counted(slicer.library.materials) == {"PETG": 3, "PLA": 0}
    assert counted(slicer.estimates) == {"slicer": 3, "entered": 1, "none": 3}


def test_the_days_of_the_demo_and_of_own_prints_are_apart(
    demo: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 23:30 in Brussels is still the 15th.
    now = datetime(2026, 1, 15, 22, 30, tzinfo=UTC)
    monkeypatch.setattr(
        printer, "source_state", lambda session: SourceState(SourceKind.DEMO, uuid4(), now)
    )
    queries: list[LibraryQuery] = []
    ranked_models = library.ranked_models

    def note(session: Session, query: LibraryQuery, **among: Any) -> Ranking:
        queries.append(query)

        return ranked_models(session, query, **among)

    monkeypatch.setattr(library, "ranked_models", note)
    catalogue.list_models(session, CataloguePage())
    asked = queries[-1]

    assert asked.demo_today is not None and asked.today is not None
    assert str(asked.demo_today) == "2026-01-15"
    assert asked.today > asked.demo_today


# --- "Fits filament on hand" ----------------------------------------------------------------------


def test_every_model_stands_in_one_section(demo: MadeLibrary, session: Session) -> None:
    add_spool(session, "Orange 1", 612, colour="Orange", material="PLA")
    add_spool(session, "Black B", 158)
    add_spool(session, "White 1", None, colour="White")

    answer = catalogue.fits(session, CatalogueView())

    assert names(answer.fits) == ["Split Ethernet sleeve", "Cable comb"]
    assert names(answer.cannot_judge) == [
        "Four-bay gauge",
        "Filament shelf label",
        "Two-piece sample",
        "Two-piece sample again",
    ]
    # Both black plates together need more than the one black spool has.
    assert names(answer.does_not_fit) == ["NAS enclosure"]

    on = CataloguePage(fits_on_hand=SpoolScope.FREE)
    assert shown(session, on) == names(answer.fits)
    counts = catalogue.choices(session, on).on_hand
    assert counts is not None
    assert (counts.fits, counts.cannot_judge, counts.does_not_fit) == (2, 4, 1)


def test_other_filters_narrow_all_three_sections(demo: MadeLibrary, session: Session) -> None:
    add_spool(session, "Black B", 158)
    answer = catalogue.fits(session, CatalogueView(materials=("PLA",)))

    assert (names(answer.fits), names(answer.cannot_judge)) == ([], [])
    assert names(answer.does_not_fit) == ["Cable comb"]


def test_c46_models_without_an_answer_in_time_leave_the_others_theirs(
    demo: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_spool(session, "Black B", 158)
    monkeypatch.setattr(planner, "CHECK_ALL_WITHIN_S", 0.0)
    answer = catalogue.fits(session, CatalogueView())
    codes = {row.model.name: row.verdict.reason for row in answer.cannot_judge}

    assert answer.fits == []
    assert codes["Split Ethernet sleeve"] is not None
    assert codes["Split Ethernet sleeve"].code is CannotJudgeCode.CHECK_RAN_OUT
    # What the files don't say is known without a check.
    assert codes["Four-bay gauge"] is not None
    assert codes["Four-bay gauge"].code is CannotJudgeCode.NO_ESTIMATE


class SlowChecks:
    """A clock that only moves when a model is checked, by 4 s each time."""

    SECONDS_PER_MODEL = 4.0

    def __init__(self) -> None:
        self.now = 1000.0
        self.shelves = 0

    def monotonic(self) -> float:
        return self.now

    def judge(
        self,
        needs: ModelNeeds,
        on_hand: OnHand,
        meter: Meter,
        *,
        held: Collection[HeldPlate] = (),
    ) -> MaterialVerdict:
        self.now += self.SECONDS_PER_MODEL

        return judge(needs, on_hand, Meter(10**7), held=held)


@pytest.mark.parametrize("question", ["grams", "contents", "choices", "fits"])
def test_c46_all_checks_of_one_request_share_one_time_limit(
    demo: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    slow = SlowChecks()
    read_stock = spools.list_stock

    def count_reads(session: Session, *ids: Any) -> Any:
        slow.shelves += 1

        return read_stock(session, *ids)

    monkeypatch.setattr(planner, "time", slow)
    monkeypatch.setattr(planner, "judge", slow.judge)
    monkeypatch.setattr(spools, "list_stock", count_reads)
    add_spool(session, "Black B", 158)
    view = CatalogueView(max_grams=Decimal(300), fits_on_hand=SpoolScope.FREE)

    for colour in ("Black", "White"):
        for loaded_only in (False, True):
            search = SavedFilters(
                colours=(colour,), fits_on_hand=SpoolScope.FREE, loaded_only=loaded_only
            )
            library.create_saved_search(session, OWNER, f"{colour} {loaded_only}", search)

    ask: dict[str, Callable[[], object]] = {
        "grams": lambda: catalogue.grams(session, view),
        "contents": lambda: catalogue.contents(session),
        "choices": lambda: catalogue.choices(session, view),
        "fits": lambda: catalogue.fits(session, view),
    }
    began = slow.now
    ask[question]()

    # The model that is being checked when the time is up is still finished.
    assert 0 < slow.now - began <= planner.CHECK_ALL_WITHIN_S + slow.SECONDS_PER_MODEL
    # The same for the spools: once for our own check, and never again per question.
    assert slow.shelves == 1


def test_check_again_answers_for_the_asked_models(demo: MadeLibrary, session: Session) -> None:
    add_spool(session, "Black B", 158)
    sleeve = demo.models[1]

    answer = catalogue.check_again(session, [sleeve.model_id, uuid4()], loaded_only=False)

    assert [one.state for one in answer.verdicts] == [MaterialState.FITS]


# --- The contents list ----------------------------------------------------------------------------


def test_a_saved_search_counts_what_its_list_shows(demo: MadeLibrary, session: Session) -> None:
    filters = SavedFilters(**BLACK_PETG.model_dump(include=set(SavedFilters.model_fields)))
    library.create_saved_search(session, OWNER, "Black PETG under 50 g", filters)

    [search] = catalogue.contents(session).saved_searches

    assert (search.name, search.models) == ("Black PETG under 50 g", 4)


def test_a_saved_search_counts_without_a_deleted_collection(
    demo: MadeLibrary, session: Session
) -> None:
    created = library.create_collection(session, OWNER, "Workshop")
    search = SavedFilters(collection_ids=(created.id,))
    library.create_saved_search(session, OWNER, "In the workshop", search)
    library.delete_collection(session, OWNER, created.id)

    [counted] = catalogue.contents(session).saved_searches

    # Its page runs without the collection, so it shows the whole library.
    assert counted.models == catalogue.contents(session).counts.all_models > 0


# --- Quick with many models -----------------------------------------------------------------------


def _simple_model(made_library: MadeLibrary, number: int) -> MadeModel:
    model = made_library.add(f"Model {number}", BLACK)
    made_library.plate(model, "1", {BLACK: str(10 + number)})

    return model


def _sliced_again(made_library: MadeLibrary, number: int) -> None:
    """A set with a plate of its older revision, and one of the revision in use."""
    model = made_library.add(f"Set {number}", BLACK, quantity=3)
    made_library.plate(model, "1", {BLACK: "10"})
    [part] = library.parts_of(made_library.session, model.model_id)
    newer = made_library.revise(part.part_id, "2")
    made_library.plate(model, "2", {BLACK: "12"}, contents=(PlateContent(newer, 1),))


def _with_an_optional_part(made_library: MadeLibrary, number: int) -> None:
    model = made_library.add(
        f"Rack {number}", BLACK, parts={"Frame": PartKind.NEEDED, "Clip": PartKind.OPTIONAL}
    )
    made_library.plate(model, "1", {BLACK: "10"}, "Frame")
    made_library.plate(model, "2", {BLACK: "5"}, "Clip")


def _failed_after_a_good_print(made_library: MadeLibrary, number: int) -> None:
    model = made_library.add(f"Hook {number}", BLACK)
    made_library.printed(model, "12")
    made_library.printed(
        model, "3", outcome=PrintOutcome.FAILED, finished_at=PRINTED_AT + timedelta(days=1)
    )


def _one_of_each_kind(made_library: MadeLibrary, number: int) -> None:
    _simple_model(made_library, number)
    _sliced_again(made_library, number)
    _with_an_optional_part(made_library, number)
    _failed_after_a_good_print(made_library, number)


@pytest.fixture
def queries(session: Session) -> Callable[[Callable[[], Any]], int]:
    def count(call: Callable[[], Any]) -> int:
        sent: list[str] = []

        def note(connection: Any, cursor: Any, statement: str, *_: Any) -> None:
            sent.append(statement)

        engine = session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        call()
        event.remove(engine, "before_cursor_execute", note)

        return len(sent)

    return count


def test_the_queries_do_not_grow_with_the_models(
    made_library: MadeLibrary,
    session: Session,
    queries: Callable[[Callable[[], Any]], int],
) -> None:
    add_spool(session, "Black A", 192)
    view = CatalogueView(max_grams=Decimal(50), fits_on_hand=SpoolScope.FREE)

    def ask() -> None:
        session.expire_all()
        catalogue.fits(session, view)
        catalogue.grams(session, view)
        catalogue.choices(session, view)
        catalogue.facts(session, [one.model_id for one in made_library.models][:100])

    _one_of_each_kind(made_library, 0)
    for_one_of_each = queries(ask)

    for number in range(1, 8):
        _one_of_each_kind(made_library, number)

    assert queries(ask) == for_one_of_each


def test_500_models_are_checked_quickly(session: Session) -> None:
    """A search of 500 models over 40 spools, each with 12 plates."""
    for number in range(40):
        add_spool(session, f"Black {number}", 150 + number)

    def need(grams: int) -> PlateNeed:
        filament = FilamentNeed(1, "PETG", "Black", None, Decimal(grams))

        return PlateNeed(None, False, (), (filament,), GramsSource.SLICER, None)

    needs = [
        ModelNeeds(
            UUID(int=number), False, True, tuple(need(20 + (number + p) % 90) for p in range(12))
        )
        for number in range(500)
    ]
    began = time.monotonic()
    verdicts = planner.check_needs(session, needs, loaded_only=False)

    assert {verdict.state for verdict in verdicts} == {MaterialState.FITS}
    assert time.monotonic() - began < planner.CHECK_ALL_WITHIN_S
