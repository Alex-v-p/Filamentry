"""How large a revision is, wherever it is asked (D2, "Size and units")."""

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.imports import shapes
from filamentry.imports.figures.facts import PlateObject
from filamentry.library import service as library
from filamentry.library.comparing import compared_sides
from filamentry.library.contracts import (
    LibraryQuery,
    MeasuredSize,
    SizeClass,
    SizeOrigin,
    SizeUnit,
    UnitSave,
)
from filamentry.library.models import Model
from filamentry.library.schemas import Size
from filamentry.library.sizes import size_class
from filamentry.library.views import model_detail
from tests.test_activity_sentences_support import written_out
from tests.test_library_page_support import Sleeve, newest_entry

pytestmark = pytest.mark.postgres

B = (25, 27, 12)


def sides(size: Size | None) -> tuple[Decimal, ...] | None:
    return None if size is None else (size.x, size.y, size.z)


def mm(*values: str | int) -> tuple[Decimal, ...]:
    return tuple(Decimal(value) for value in values)


def set_unit(
    sleeve: Sleeve, label: str, choice: SizeUnit | None = None, **values: object
) -> object:
    save = UnitSave(sleeve.version(label), choice, **values)  # type: ignore[arg-type]

    return library.set_unit(sleeve.session, OWNER, sleeve.revisions[label], save)


@pytest.fixture
def sleeve(session: Session) -> Sleeve:
    made = Sleeve(session, "a", "b")
    made.attach("a", "sleeve-a.stl", (25, 27, 18))
    made.attach("b", "sleeve-b.stl", B)

    return made


def test_a_file_without_a_unit_is_assumed_to_be_in_millimetres(sleeve: Sleeve) -> None:
    """C2."""
    size = sleeve.card("b").size

    assert (sides(size.value), size.origin) == (mm(*B), SizeOrigin.ASSUMED_MM)
    assert not size.file_has_unit


def test_inches_change_the_size_everywhere(session: Session, sleeve: Sleeve) -> None:
    """C15: the page, the list, the filters and Compare."""
    set_unit(sleeve, "b", SizeUnit.INCH)

    inches = mm("635.0", "685.8", "304.8")
    size = sleeve.card("b").size
    assert (sides(size.value), size.origin) == (inches, SizeOrigin.SET_BY_YOU)
    assert (size.mm_per_unit, sides(size.file_numbers)) == (Decimal("25.4"), mm(*B))
    assert size.set_at is not None

    [summary] = library.model_summaries(session, [sleeve.id])
    assert summary.size_mm is not None
    assert summary.size_mm.x == inches[0]

    large = LibraryQuery(sizes=(SizeClass.LARGE,))
    assert library.ranked_models(session, large).model_ids == (sleeve.id,)

    compared = compared_sides(session, sleeve.revisions["a"], sleeve.revisions["b"])
    assert sides(compared.second.size.value) == inches
    assert sides(compared.first.size.value) == mm(25, 27, 18)

    library.undo(session, OWNER, newest_entry(session))
    assert sleeve.card("b").size.origin is SizeOrigin.ASSUMED_MM


def test_the_unit_of_the_owner_counts_for_the_files_and_the_ai_too(
    session: Session, sleeve: Sleeve
) -> None:
    def seen() -> list[tuple[str | None, str | None]]:
        """Of revision b: the unit that the AI hears, and the width of its file on the page."""
        context = library.model_context(session, sleeve.id)
        [geometry] = context.parts[0].revisions[1].geometry
        detail = model_detail(session, sleeve.id)
        [file] = next(one for one in detail.parts[0].revisions if one.label == "b").files
        width = file.size_mm.x if file.size_mm else None

        return [(geometry.unit, file.unit), (None if width is None else f"{width:.0f}", None)]

    assert seen() == [(None, None), (None, None)]

    set_unit(sleeve, "b", SizeUnit.INCH)
    assert seen() == [("inch", "inch"), ("635", None)]

    set_unit(sleeve, "b", SizeUnit.UNKNOWN)
    assert seen() == [(None, None), (None, None)]


def test_the_unit_can_go_for_other_revisions_too(session: Session, sleeve: Sleeve) -> None:
    set_unit(sleeve, "b", SizeUnit.CM, also_revision_ids=(sleeve.revisions["a"],))

    assert sides(sleeve.card("a").size.value) == mm(250, 270, 180)

    entry = activity.get_event(session, newest_entry(session))
    assert written_out(entry.sentence) == "Set the unit of **sleeve-b.stl**"
    assert written_out(entry.detail) == "Unknown to centimetres. Also for revision a."


def test_a_revision_of_another_model_is_refused(session: Session, sleeve: Sleeve) -> None:
    other = Sleeve(session, "1", name="Lid")

    with pytest.raises(InvalidInputError):
        set_unit(sleeve, "b", SizeUnit.CM, also_revision_ids=(other.revisions["1"],))


def test_i_dont_know_shows_no_size(session: Session, sleeve: Sleeve) -> None:
    set_unit(sleeve, "b", SizeUnit.UNKNOWN, also_revision_ids=(sleeve.revisions["a"],))

    size = sleeve.card("b").size
    assert (size.value, size.origin, size.mm_per_unit) == (None, None, None)
    # "Also for revision a" isn't there with this answer.
    assert sleeve.card("a").size.origin is SizeOrigin.ASSUMED_MM

    unknown = LibraryQuery(sizes=(SizeClass.UNKNOWN,))
    assert library.ranked_models(session, unknown).model_ids == (sleeve.id,)


def test_the_unit_of_the_file_itself_wins(session: Session) -> None:
    sleeve = Sleeve(session, "a")
    sleeve.attach("a", "sleeve.3mf", (1, 2, 3), unit="inch")

    size = sleeve.card("a").size
    assert (sides(size.value), size.origin) == (mm("25.4", "50.8", "76.2"), SizeOrigin.FILE)

    with pytest.raises(ConflictError) as refused:
        set_unit(sleeve, "a", SizeUnit.MM)

    assert refused.value.code == "unit_in_file"


# --- Measured -----------------------------------------------------------------------------------


def test_one_measured_side_tells_the_unit(sleeve: Sleeve) -> None:
    # 12 inch is 304.8 mm.
    measured = MeasuredSize(z=Decimal(305))

    set_unit(sleeve, "b", measured=measured, also_revision_ids=(sleeve.revisions["a"],))

    size = sleeve.card("b").size
    assert (size.origin, size.in_file) == (SizeOrigin.SET_BY_YOU, None)
    assert sides(size.value) == mm("635.0", "685.8", "304.8")
    # The others get the unit, never the measurement.
    assert sleeve.card("a").size.origin is SizeOrigin.SET_BY_YOU
    assert sleeve.card("a").size.measured is None


def test_a_measurement_that_fits_no_unit_stands_beside_the_file(sleeve: Sleeve) -> None:
    set_unit(sleeve, "b", measured=MeasuredSize(z=Decimal(15)))

    size = sleeve.card("b").size
    assert (sides(size.value), size.origin) == (mm(25, 27, 15), SizeOrigin.MEASURED)
    assert (sides(size.in_file), size.in_file_origin) == (mm(*B), SizeOrigin.ASSUMED_MM)


@pytest.mark.parametrize(("height", "counts"), [("12.6", False), ("12.7", True)])
def test_within_five_percent_the_file_is_right(sleeve: Sleeve, height: str, counts: bool) -> None:
    set_unit(sleeve, "b", measured=MeasuredSize(z=Decimal(height)))

    assert (sleeve.card("b").size.origin is SizeOrigin.MEASURED) == counts


def test_a_unit_chosen_later_goes_before_an_older_measurement(sleeve: Sleeve) -> None:
    set_unit(sleeve, "b", measured=MeasuredSize(Decimal(25), Decimal(27), Decimal(15)))

    set_unit(sleeve, "b", SizeUnit.INCH)

    size = sleeve.card("b").size
    assert (size.origin, size.measured) == (SizeOrigin.SET_BY_YOU, None)


@pytest.mark.parametrize("side", ["0", "-12", "10001"])
def test_an_impossible_side_is_refused(sleeve: Sleeve, side: str) -> None:
    with pytest.raises(InvalidInputError):
        set_unit(sleeve, "b", measured=MeasuredSize(z=Decimal(side)))


# --- Several plates and files -------------------------------------------------------------------


def test_with_several_plates_the_largest_counts(session: Session) -> None:
    sleeve = Sleeve(session, "3")
    plates = ((2, 2, 2), (3, 3, 3))
    sleeve.attach("3", "sample.3mf", (9, 3, 3), unit="mm", plates=plates)

    size = sleeve.card("3").size
    assert [sides(one) for one in size.per_plate] == [mm(2, 2, 2), mm(3, 3, 3)]
    assert sides(size.value) == mm(3, 3, 3)


def test_the_size_comes_from_the_file_with_the_shape(session: Session, sleeve: Sleeve) -> None:
    """A newer file of another shape was moved to b. The size is the same wherever it is asked."""
    wide = sleeve.attach("b", "sleeve-wide.stl", (40, 27, 12))
    shapes.register(session, sleeve.revisions["b"], wide, [PlateObject(shape="wide")])
    sleeve.attach("b", "moved.3mf", (180, 180, 180), unit="mm")

    def check_size(factor: str) -> None:
        width = longest = 40 * Decimal(factor)
        size = sleeve.card("b").size
        assert size.value is not None
        assert size.value.x == width
        assert sleeve.card("b").view_file_id == wide

        [summary] = library.model_summaries(session, [sleeve.id])
        assert summary.size_mm is not None
        assert (summary.size_mm.x, summary.size_mm.z) == (size.value.x, size.value.z)

        compared = compared_sides(session, sleeve.revisions["a"], sleeve.revisions["b"])
        assert compared.second.size.value == size.value

        wanted = LibraryQuery(sizes=(size_class(longest),))
        assert library.ranked_models(session, wanted).model_ids == (sleeve.id,)

    check_size("1")

    # The page asks for the unit of that file, so it can be answered.
    set_unit(sleeve, "b", SizeUnit.INCH)
    check_size("25.4")


def test_a_deleted_revision_gets_no_unit(session: Session, sleeve: Sleeve) -> None:
    library.delete_revision(session, OWNER, sleeve.revisions["a"])

    with pytest.raises(ConflictError) as refused:
        set_unit(sleeve, "a", SizeUnit.CM)

    assert refused.value.code == "revision_archived"


# --- Without a file -----------------------------------------------------------------------------


def test_a_tag_is_never_a_size(session: Session) -> None:
    """C25."""
    guard = Sleeve(session, name="Fan guard")
    library.add_tag(session, OWNER, guard.id, "92 mm")

    assert guard.page.size is not None
    assert guard.page.size.value is None


def test_the_first_revision_takes_over_the_size_of_the_model(session: Session) -> None:
    """C34: the size typed for a link, and a photo that makes no revision."""
    guard = Sleeve(session, name="Fan guard")
    version = session.get_one(Model, guard.id).version
    size = MeasuredSize(Decimal(92), Decimal(92), Decimal(4))
    library.set_model_size(session, OWNER, guard.id, version=version, size=size)
    [summary] = library.model_summaries(session, [guard.id])
    assert guard.page.size is not None
    assert guard.page.size.origin is SizeOrigin.MEASURED
    assert summary.size_mm is not None

    guard.attach(None, "guard.jpg")
    assert guard.page.revisions == []

    guard.add(guard.page.next_revision_label or "")
    card = guard.card("1")
    assert (card.is_in_use, card.status) == (True, "not_checked")
    assert sides(card.size.value) == mm(92, 92, 4)
    assert session.get_one(Model, guard.id).entered_size_x is None

    with pytest.raises(ConflictError) as refused:
        library.set_model_size(
            session,
            OWNER,
            guard.id,
            version=session.get_one(Model, guard.id).version,
            size=None,
        )

    assert refused.value.code == "has_revision"

    library.undo(session, OWNER, newest_entry(session))
    assert sides(guard.page.size.value) == mm(92, 92, 4)


def test_a_size_without_every_side_stays_unknown_in_the_list(session: Session) -> None:
    sleeve = Sleeve(session, "a")

    set_unit(sleeve, "a", measured=MeasuredSize(z=Decimal(15)))

    size = sleeve.card("a").size
    assert size.value is None
    assert size.measured is not None
    assert size.measured.z == Decimal(15)
