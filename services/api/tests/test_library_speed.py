"""Regression checks for the work done by the main reading routes."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CataloguePage
from filamentry.core.signals import Provenance
from filamentry.filament import service as filament
from filamentry.filament.schemas_list import ListView
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, FigureSetView, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.choices import _Counter
from filamentry.library.contracts import LibraryQuery, LibrarySort, NewModel
from filamentry.planner import service as planner
from filamentry.planner.contracts import NewPlanItem
from filamentry.printer import service as printer
from filamentry.printer.model_history import HistoryFilter, model_history
from filamentry.spools import service as spools
from tests.test_catalogue_support import BLACK, MadeLibrary, made_library
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("sort", [LibrarySort.NAME, LibrarySort.RECENT, LibrarySort.ADDED])
@pytest.mark.parametrize("reverse", [False, True])
def test_plain_ranking_needs_no_related_rows(
    session: Session, made_library: MadeLibrary, sort: LibrarySort, reverse: bool
) -> None:
    models = [made_library.add(name) for name in ("Stand 12", "Stand 2", "Stand 1")]
    expected = models if sort is LibrarySort.RECENT else models[::-1]

    if reverse:
        expected = expected[::-1]

    statements: list[str] = []

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    connection = session.connection()
    event.listen(connection, "before_cursor_execute", count)
    try:
        answer = library.ranked_models(session, LibraryQuery(sort=sort, reverse=reverse))
    finally:
        event.remove(connection, "before_cursor_execute", count)

    assert answer.model_ids == tuple(model.model_id for model in expected)
    assert len(statements) == 1
    assert "library_model_files" not in statements[0]


def test_catalogue_batches_the_typed_filaments(
    made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = [made_library.add(f"Clip {number}") for number in range(3)]
    for model in models:
        made_library.plate(model, "1", {BLACK: "12"}, source=Provenance.MANUAL)

    original = imports.figure_sets
    calls: list[Sequence[UUID]] = []

    def figure_sets(session: Session, plate_ids: Sequence[UUID]) -> dict[UUID, list[FigureSetView]]:
        calls.append(plate_ids)
        return original(session, plate_ids)

    monkeypatch.setattr(imports, "figure_sets", figure_sets)
    answer = catalogue.list_models(made_library.session, CataloguePage())

    assert len(answer.items) == 3
    assert [row.filaments[0].material for row in answer.items] == ["PETG"] * 3
    assert len(calls) == 1
    assert len(calls[0]) == 3


def test_plain_catalogue_page_does_not_read_pending_prints(
    session: Session, made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = made_library.add("Bracket", BLACK)

    def unexpected_prints(*args: object, **kwargs: object) -> None:
        pytest.fail("The list order and filters do not use pending prints")

    monkeypatch.setattr(printer, "unsettled_prints", unexpected_prints)
    answer = catalogue.list_models(session, CataloguePage())

    assert [row.id for row in answer.items] == [model.model_id]


def test_creator_choices_do_not_filter_the_collection_again_for_each_name(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number, creator in enumerate(("Mina", "mina", "Noor")):
        library.create_model(session, OWNER, NewModel(f"Bracket {number}", creator=creator))

    original = _Counter._count

    def count(counter: _Counter, name: str, value: object) -> int:
        if name == "creators":
            pytest.fail("The creator names can be counted in one pass")

        return original(counter, name, value)

    monkeypatch.setattr(_Counter, "_count", count)
    choices = library.filter_choices(session, LibraryQuery()).creators

    assert [(choice.label, choice.count) for choice in choices] == [("Mina", 2), ("Noor", 1)]


def test_never_weighed_spools_do_not_read_their_histories(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(4):
        add_spool(session, f"Black {number}", None)

    def unexpected_history(*args: object, **kwargs: object) -> None:
        pytest.fail("A spool with no weighing does not need its history")

    monkeypatch.setattr(spools, "spool_history", unexpected_history)
    rows = filament.list_filament(session, ListView()).items

    assert len(rows) == 4
    assert all(row.last_weighing is None and row.amount.net_g is None for row in rows)


def test_no_spools_means_no_book_queries(session: Session) -> None:
    connection = session.connection()

    def unexpected_query(*args: object) -> None:
        pytest.fail("No spool books were requested")

    event.listen(connection, "before_cursor_execute", unexpected_query)
    try:
        stock = spools.list_stock(session, [])
    finally:
        event.remove(connection, "before_cursor_execute", unexpected_query)

    assert stock == []


def test_filament_slots_do_not_read_the_whole_stock(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_spool(session, "On the shelf", 200)

    def unexpected_list(*args: object, **kwargs: object) -> None:
        pytest.fail("The slots do not show spools on the shelf")

    monkeypatch.setattr(spools, "find_spools", unexpected_list)
    answer = filament.filament_slots(session)

    assert answer.holder.spool is None
    assert all(slot.spool is None for slot in answer.slots)


def test_planning_needs_skip_details_that_only_the_tiles_show(
    session: Session, made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = made_library.add("Bracket", BLACK)
    made_library.plate(model, "1", {BLACK: "12"})

    def unexpected_summaries(*args: object, **kwargs: object) -> None:
        pytest.fail("Planning needs do not need the full tile summaries")

    monkeypatch.setattr(library, "model_summaries", unexpected_summaries)
    needs = planner.model_needs(session, [model.model_id])[model.model_id]

    assert needs.parts_without_plate == 0
    assert needs.has_file
    assert len(needs.plates) == 1


@pytest.mark.filterwarnings(r"error:The Result\.tuples:sqlalchemy.exc.SADeprecationWarning")
def test_planner_projects_read_model_names_without_building_tiles(
    session: Session, made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = made_library.add("Bracket", BLACK)
    grams = Decimal(12)
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Plate 1",
            contents=(PlateContent(model.revisions[None], 1),),
            channels=(ChannelRequirement(1, *BLACK, None, grams),),
            total_grams=grams,
            duration_s=1800,
        ),
    )
    planner.add_item(session, OWNER, NewPlanItem(model.model_id, (plate_id,)))

    def unexpected_summaries(*args: object, **kwargs: object) -> None:
        pytest.fail("The project row only needs the model name")

    monkeypatch.setattr(library, "model_summaries", unexpected_summaries)
    rows, total = planner.list_items(session, limit=24, offset=0)

    assert total == 1
    assert rows[0].model_name == "Bracket"


def test_model_history_does_not_build_full_model_context(
    session: Session, made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = made_library.add("Bracket", BLACK)

    def unexpected_context(*args: object, **kwargs: object) -> None:
        pytest.fail("Reading print history only needs to check whether the model exists")

    monkeypatch.setattr(library, "model_context", unexpected_context)
    answer = model_history(session, model.model_id, HistoryFilter(), limit=24, offset=0)

    assert answer.total == 0


@pytest.mark.parametrize(
    ("table", "first_column"),
    [
        ("library_revisions", "part_id"),
        ("printer_attempt_contents", "revision_id"),
        ("printer_attempts", "plate_id"),
    ],
)
def test_model_page_lookups_are_indexed(session: Session, table: str, first_column: str) -> None:
    indexes = inspect(session.connection()).get_indexes(table)

    assert any(
        index["column_names"]
        and index["column_names"][0] == first_column
        and "postgresql_where" not in index.get("dialect_options", {})
        for index in indexes
    )
