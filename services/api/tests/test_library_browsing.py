"""Searching and filtering the sample library, as in the criteria of docs/design/D1.md."""

from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.demo.data import fixed_id
from filamentry.demo.seed import load_demo
from filamentry.library import service as library
from filamentry.library.contracts import (
    Correction,
    Filament,
    FitState,
    LibraryQuery,
    LibrarySort,
    NewModel,
    NewPart,
    Ranking,
    ResultLayout,
    SizeClass,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def demo(session: Session) -> Session:
    load_demo(session)

    return session


def model(key: str) -> UUID:
    return fixed_id(f"model:{key}")


def search(session: Session, text: str, **filters: object) -> Ranking:
    return library.ranked_models(session, LibraryQuery(text=text, **filters))  # type: ignore[arg-type]


def layout(ranking: Ranking) -> ResultLayout:
    assert ranking.search is not None

    return ranking.search.layout


# --- Searching ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "muurdoorvoer",
        "Muurdoorvoer",
        "the two halves that go through the wall for a network cable",
    ],
)
def test_a_vague_memory_finds_the_sleeve(demo: Session, text: str) -> None:
    ranking = search(demo, text)

    assert layout(ranking) is ResultLayout.ONE
    assert ranking.model_ids[0] == model("sleeve")
    assert ranking.reasons[model("sleeve")][0].field == "alias"
    assert ranking.search is not None
    assert "alias" in ranking.search.matched_fields


def test_a_word_that_many_have_gives_a_plain_grid(demo: Session) -> None:
    ranking = search(demo, "PETG")

    assert layout(ranking) is ResultLayout.SEVERAL
    assert len(ranking.model_ids) == 7
    assert ranking.search is not None
    assert ranking.search.matched_fields == ("tag", "material")


def test_other_names_and_parts_are_found(demo: Session) -> None:
    ranking = search(demo, "grille")
    [part] = ranking.reasons[model("enclosure")]

    assert set(ranking.model_ids) == {model("missing"), model("enclosure")}
    assert (part.field, part.text) == ("part", "Grille")
    assert part.part_id in {one.part_id for one in library.parts_of(demo, model("enclosure"))}


def test_a_typing_mistake_is_corrected_unless_the_owner_means_it(demo: Session) -> None:
    ranking = search(demo, "ethernt")
    exact = search(demo, "ethernt", exact=True)

    assert ranking.model_ids == (model("sleeve"),)
    assert ranking.search is not None
    assert ranking.search.corrections == (Correction("ethernt", "ethernet"),)
    assert (exact.model_ids, layout(exact)) == ((), ResultLayout.NONE)


def test_a_filter_does_not_make_a_word_look_mistyped(demo: Session) -> None:
    ranking = search(demo, "ethernet", colours=("Orange",))

    assert ranking.search is not None
    assert (ranking.model_ids, ranking.search.corrections) == ((), ())


def test_some_of_the_words(session: Session) -> None:
    for name in ("Camera arm", "Camera foot", "Lamp"):
        library.create_model(session, OWNER, NewModel(name))

    ranking = search(session, "camera shelf bolt")

    assert (layout(ranking), len(ranking.model_ids)) == (ResultLayout.SOME_WORDS, 2)


def test_one_model_that_is_far_ahead_is_a_clear_match(session: Session) -> None:
    clear = library.create_model(session, OWNER, NewModel("Camera wall arm")).model_id
    related = library.create_model(session, OWNER, NewModel("Camera foot")).model_id

    # Two of three words, and twice as many as the next one.
    ranking = search(session, "camera wall bracket")
    assert (layout(ranking), ranking.model_ids) == (ResultLayout.ONE, (clear, related))

    # Two of four words is less than 60 %.
    assert layout(search(session, "camera wall bracket shelf")) is ResultLayout.SOME_WORDS


def test_the_strongest_field_comes_first_and_then_a_confirmed_fit(session: Session) -> None:
    in_notes = library.create_model(session, OWNER, NewModel("Clip", notes="For the desk"))
    in_name = library.create_model(session, OWNER, NewModel("Desk clip"))
    in_tag = library.create_model(session, OWNER, NewModel("Hook", tags=("desk",)))

    assert search(session, "desk").model_ids == (
        in_name.model_id,
        in_tag.model_id,
        in_notes.model_id,
    )


def test_nothing_found_says_what_is_near(demo: Session) -> None:
    misses = library.near_misses(demo, LibraryQuery(text="bracket"))

    assert search(demo, "bracket").model_ids == ()
    [tag] = misses.suggested_tags
    assert (tag.model_id, tag.tag, tag.is_sample) == (model("rail"), "bracket", True)
    assert (misses.without_filters, misses.archived) == ((), ())

    [archived] = library.near_misses(demo, LibraryQuery(text="nut tray")).archived
    assert archived.model_id == model("nut")
    assert search(demo, "nut tray", archived_only=True).model_ids[0] == model("nut")


def test_each_filter_says_what_goes_with_it(demo: Session) -> None:
    query = LibraryQuery(fits=(FitState.FITS,), colours=("Red",))
    misses = library.near_misses(demo, query)

    assert library.ranked_models(demo, query).model_ids == ()
    assert {one.filter: one.models for one in misses.without_filters} == {"fits": 1, "colours": 1}
    assert misses.without_any_filter == 13


def test_words_that_only_a_filter_hides(demo: Session) -> None:
    misses = library.near_misses(demo, LibraryQuery(text="grille", colours=("Orange",)))

    assert [(one.filter, one.models) for one in misses.without_filters] == [("colours", 2)]


def test_suggestions_come_from_names_first(demo: Session) -> None:
    found = library.suggest(demo, "sle")

    assert found.models[0].model_id == model("sleeve")
    # The other name "disk sled" of the rail, and then the parts of the enclosure.
    assert [one.reason.field for one in found.models] == ["name", "alias", "part"]
    assert [tag.name for tag in found.tags] == ["sleeve"]
    # Every typed word has to be there, and collections are only suggested by their own name.
    assert library.suggest(demo, "sle zzz").models == ()
    assert [one.name for one in library.suggest(demo, "work").collections] == ["Workshop"]
    assert library.suggest(demo, " ").models == ()


# --- Filters and order --------------------------------------------------------------------------


def names(session: Session, query: LibraryQuery) -> list[str]:
    ranking = library.ranked_models(session, query)

    return [one.name for one in library.model_summaries(session, ranking.model_ids)]


def test_material_and_colour_are_about_the_same_filament(session: Session) -> None:
    created = library.create_model(session, OWNER, NewModel("Two colours"))
    library.record_filaments(
        session, created.model_id, [Filament("PLA", "Black"), Filament("PETG", None, "#FAFAFA")]
    )

    assert names(session, LibraryQuery(materials=("petg",), colours=("white",))) == ["Two colours"]
    assert names(session, LibraryQuery(materials=("PETG",), colours=("Black",))) == []


def test_what_the_owner_set_on_a_part_goes_before_the_file(session: Session) -> None:
    created = library.create_model(session, OWNER, NewModel("Clip"))
    library.record_filaments(session, created.model_id, [Filament("PLA", "Black")])
    library.set_part_filaments(session, OWNER, created.part_id, [Filament("PETG", "Red")])

    assert names(session, LibraryQuery(materials=("PLA",))) == []
    assert names(session, LibraryQuery(text="red")) == ["Clip"]

    library.set_part_filaments(session, OWNER, created.part_id, None)

    assert names(session, LibraryQuery(materials=("PLA",))) == ["Clip"]


def test_unknown_is_a_choice_of_its_own(demo: Session) -> None:
    assert names(demo, LibraryQuery(materials=("unknown",))) == ["Fan guard"]
    assert len(names(demo, LibraryQuery(materials=("unknown", "PLA")))) == 6
    assert names(demo, LibraryQuery(without_collection=True)) == []
    # A model without a size never matches a size in millimetres.
    assert len(names(demo, LibraryQuery(min_size_mm=Decimal("0.1")))) == 9
    assert len(names(demo, LibraryQuery(sizes=(SizeClass.UNKNOWN,)))) == 4


def test_a_tag_or_collection_that_does_not_exist_finds_nothing(demo: Session) -> None:
    assert names(demo, LibraryQuery(tags=("no such tag",))) == []
    assert names(demo, LibraryQuery(collections=("nowhere",))) == []
    assert len(names(demo, LibraryQuery(tags=("petg",), collections=("Storage",)))) == 1


def test_the_default_order_is_that_of_the_design(demo: Session) -> None:
    by_opened = names(demo, LibraryQuery())

    assert by_opened[:7] == [
        "NAS enclosure",
        "Split Ethernet sleeve",
        "Cable comb, 7 slots",
        "Headphone hook",
        "Fan guard",
        "Spool hub adapter",
        "NAS drive rail",
    ]


def test_unknown_stays_last_in_both_directions(demo: Session) -> None:
    newest = names(demo, LibraryQuery(sort=LibrarySort.LAST_PRINTED))
    oldest = names(demo, LibraryQuery(sort=LibrarySort.LAST_PRINTED, reverse=True))

    assert newest[0] == oldest[6] == "Split Ethernet sleeve"
    assert newest[6] == oldest[0] == "Plant pot feet"
    assert set(newest[7:]) == set(oldest[7:])


def test_names_are_sorted_the_dutch_way(session: Session) -> None:
    for name in ("clip 10", "Clip 9", "Één", "arm", "Bracket"):
        library.create_model(session, OWNER, NewModel(name))

    by_name = names(session, LibraryQuery(sort=LibrarySort.NAME))

    assert by_name == ["arm", "Bracket", "Clip 9", "clip 10", "Één"]
    assert names(session, LibraryQuery(sort=LibrarySort.NAME, reverse=True)) == by_name[::-1]


def test_only_the_last_30_opened_are_recent(session: Session) -> None:
    models = [
        library.create_model(session, OWNER, NewModel(f"Model {number}")).model_id
        for number in range(32)
    ]

    for model_id in models:
        library.mark_opened(session, model_id)

    recent = library.ranked_models(session, LibraryQuery(recent_only=True)).model_ids

    assert recent == tuple(reversed(models[2:]))
    assert library.library_counts(session).recently_opened == 30


def test_the_number_of_queries_does_not_grow_with_the_library(session: Session) -> None:
    def add(count: int) -> None:
        for number in range(count):
            created = library.create_model(session, OWNER, NewModel(f"Model {number}"))
            library.add_part(session, OWNER, NewPart(created.model_id, "Lid"))

    def queries() -> int:
        asked = []

        def count(*_: object) -> None:
            asked.append(1)

        session.flush()
        engine = session.get_bind()
        event.listen(engine, "before_cursor_execute", count)

        try:
            ranking = library.ranked_models(session, LibraryQuery(text="model"))
            library.model_summaries(session, ranking.model_ids, ranking.reasons)
            library.filter_choices(session, LibraryQuery())
        finally:
            event.remove(engine, "before_cursor_execute", count)

        return len(asked)

    add(2)
    few = queries()
    add(20)

    assert queries() == few
