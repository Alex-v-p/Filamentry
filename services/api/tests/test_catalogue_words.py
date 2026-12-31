"""Search words together with a filter of the catalogue: every number is what its list shows."""

from collections.abc import Sequence
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.catalogue import service as catalogue
from filamentry.catalogue.address import CataloguePage, CatalogueView
from filamentry.catalogue.schemas import FitRow, GramRow
from filamentry.library.contracts import Choice
from filamentry.library.saved_filters import EstimateChoice, SpoolScope
from tests.test_catalogue_support import BLACK, MadeLibrary, made_library
from tests.test_spools_support import add_spool

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres


def names(rows: Sequence[FitRow | GramRow]) -> list[str]:
    return sorted(row.model.name for row in rows)


def count_of(choices: Sequence[Choice], value: str) -> int:
    return next(choice.count for choice in choices if choice.value == value)


@pytest.fixture
def clips(made_library: MadeLibrary, session: Session) -> None:
    """Two models with both words that take too much, and one with one word that doesn't."""
    for name, grams in (("Cable clip", "40"), ("Cable clip long", "40"), ("Cable tie", "10")):
        model = made_library.add(name, BLACK)
        made_library.plate(model, "1", {BLACK: grams})

    add_spool(session, "Black A", 30)


@pytest.mark.parametrize(
    "view",
    [
        CatalogueView(text="cable clip", max_grams=Decimal(20)),
        CatalogueView(text="cable clip", fits_on_hand=SpoolScope.FREE),
    ],
    ids=["grams", "fits"],
)
def test_the_words_are_judged_among_what_passes_the_other_filters(
    clips: None, session: Session, view: CatalogueView
) -> None:
    listed = catalogue.list_models(session, CataloguePage(**view.model_dump()))
    choices = catalogue.choices(session, view)

    assert [model.name for model in listed.items] == ["Cable tie"]
    assert choices.total == 1
    assert count_of(choices.library.materials, "PETG") == 1
    assert count_of(choices.estimates, EstimateChoice.SLICER) == 1


def test_the_gram_rows_follow_the_same_order(clips: None, session: Session) -> None:
    answer = catalogue.grams(session, CatalogueView(text="cable clip", max_grams=Decimal(20)))

    assert names(answer.matches) == ["Cable tie"]


def test_the_words_are_judged_within_each_section_of_what_fits(
    clips: None, session: Session
) -> None:
    view = CatalogueView(text="cable clip", fits_on_hand=SpoolScope.FREE)

    answer = catalogue.fits(session, view)
    counted = catalogue.choices(session, view).on_hand

    assert names(answer.fits) == ["Cable tie"]
    assert names(answer.does_not_fit) == ["Cable clip", "Cable clip long"]
    assert counted is not None
    assert (counted.fits, counted.cannot_judge, counted.does_not_fit) == (1, 0, 2)
