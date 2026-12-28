"""The page of one model in one answer, its files, Compare and deleting a revision (D2)."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue.address import CataloguePage
from filamentry.catalogue.browsing import list_models
from filamentry.catalogue.compare import compare
from filamentry.catalogue.model_files import model_files
from filamentry.catalogue.model_page import delete_revision, model_page
from filamentry.catalogue.schemas_model import (
    ComparedRow,
    Difference,
    DifferenceCode,
    ModelComparison,
    PageAction,
)
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.signals import Provenance
from filamentry.demo.seed import load_demo
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    FitResult,
    FitSave,
    ImportedPrint,
    LibraryQuery,
    NewPart,
    NewRevision,
    UnknownContentsPrint,
)
from filamentry.library.schemas import ModelDetail
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, UnsettledPrint
from tests.test_library_page_support import FAILED, GOOD, PRINTED_AT, Sleeve

pytestmark = pytest.mark.postgres


def add_plate(
    sleeve: Sleeve,
    label: str,
    number: int,
    grams: str | None,
    *,
    duration_s: int | None = 3600,
    source: Provenance = Provenance.SLICER,
) -> UUID:
    return imports.create_plate(
        sleeve.session,
        OWNER,
        NewPlate(
            model_id=sleeve.id,
            name=f"Plate {number}",
            contents=(PlateContent(sleeve.revisions[label], 1),),
            channels=(
                ChannelRequirement(
                    1, "PLA", "White", "#ffffff", None if grams is None else Decimal(grams)
                ),
            ),
            total_grams=None if grams is None else Decimal(grams),
            duration_s=duration_s,
            slicer_plate_id=str(number),
            provenance=source,
        ),
    )


def an_open_print(revision_id: UUID, end: PrintEnd) -> UnsettledPrint:
    return UnsettledPrint(
        attempt_id=uuid4(),
        name="sleeve",
        end=end,
        is_demo=False,
        planned_run_id=None,
        plate_id=None,
        revision_ids=(revision_id,),
        started_at=PRINTED_AT,
        seen_running_until=PRINTED_AT,
        ended_by=None,
        usage_confirmed=False,
        filaments=(),
    )


# --- The sample sleeve --------------------------------------------------------------------------


@pytest.fixture
def demo(session: Session) -> Session:
    load_demo(session)

    return session


def _demo_model(session: Session, name: str) -> UUID:
    model_ids = library.ranked_models(session, LibraryQuery()).model_ids

    return next(one.id for one in library.model_summaries(session, model_ids) if one.name == name)


def test_the_sample_models_open_as_the_design_says(demo: Session) -> None:
    """C1, C2, C3, C14 and C25, in one test because loading the demo takes long."""
    sleeve = model_page(demo, _demo_model(demo, "Split Ethernet sleeve"))
    b, a = sleeve.revisions

    assert (b.label, b.status, b.is_in_use) == ("b", "fits", True)
    assert (a.label, a.status, a.note) == ("a", "poor_fit", "Lip did not sit flat")
    assert sleeve.shown == sleeve.in_use == b.id
    assert [card.size.origin for card in (b, a)] == ["assumed_mm", "assumed_mm"]
    assert b.size.value is not None
    assert (b.size.value.x, b.size.value.y, b.size.value.z) == (
        Decimal(25),
        Decimal(27),
        Decimal(12),
    )
    assert (sleeve.parts, sleeve.model.is_simple, sleeve.button) == (None, True, "print_again")
    assert sleeve.material is not None
    assert (sleeve.material.origin, sleeve.material.filaments[0].material) == (
        "print_of_revision",
        "PETG",
    )

    found = compare(demo, a.id, b.id)
    [height] = differences(found, ComparedRow.HEIGHT)
    assert (height.code, height.amount) == (DifferenceCode.SHORTER, Decimal(6))
    assert codes(found, ComparedRow.FOOTPRINT) == [DifferenceCode.SAME]
    assert codes(found, ComparedRow.USED) == [DifferenceCode.CANT_COMPARE]

    rail = model_page(demo, _demo_model(demo, "NAS drive rail"))
    assert rail.size is not None
    assert rail.size.value is None
    assert rail.material is not None
    assert rail.material.print_failed
    assert not any(card.status == "fits" for card in rail.revisions)

    guard = model_page(demo, _demo_model(demo, "Fan guard"))
    assert (guard.revisions, guard.shown, guard.next_revision_label) == ([], None, "1")
    assert guard.size is not None
    assert guard.size.value is None


# --- One answer ---------------------------------------------------------------------------------


@contextmanager
def counted_queries(session: Session) -> Iterator[list[str]]:
    asked: list[str] = []
    connection = session.connection()

    def note(*arguments: object) -> None:
        asked.append(str(arguments[2]))

    event.listen(connection, "before_cursor_execute", note)

    try:
        yield asked
    finally:
        event.remove(connection, "before_cursor_execute", note)


def test_the_number_of_queries_doesnt_grow(session: Session) -> None:
    def queries(sleeve: Sleeve) -> int:
        session.flush()
        session.expunge_all()

        with counted_queries(session) as asked:
            page = model_page(session, sleeve.id)

        assert len(page.revisions) == len(sleeve.revisions)

        return len(asked)

    small = Sleeve(session, "1", name="Small")
    small.attach("1", "1.stl", (1, 2, 3))
    small.printed("1")
    add_plate(small, "1", 1, "3")

    large = Sleeve(session, *"12345678", name="Large")

    for label in large.revisions:
        large.attach(label, f"{label}.stl", (1, 2, 3))

    for number in range(26):
        large.printed(str(number % 8 + 1), FAILED if number % 5 == 0 else GOOD)

    for number in range(1, 5):
        add_plate(large, "8", number, "3")

    assert queries(large) == queries(small)


def test_the_address_only_changes_which_one_is_shown(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    sleeve.attach("a", "a.stl", (1, 1, 1))
    a = sleeve.revisions["a"]

    by_id = model_page(session, sleeve.id, str(a))
    by_name = model_page(session, sleeve.id, "A")
    gone = model_page(session, sleeve.id, "z")

    assert (by_id.shown, by_id.in_use) == (a, sleeve.revisions["b"])
    assert by_name.shown == a
    assert (gone.shown, gone.rev_missing) == (sleeve.revisions["b"], True)
    assert by_id.size is not None
    assert by_id.size.value is not None


def test_revisions_stand_in_order_with_their_prints(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b", "c")
    library.set_preferred(session, OWNER, sleeve.revisions["b"], True)
    sleeve.printed("b")
    sleeve.printed("b", FAILED, copies=(1, 1))
    sleeve.printed("b", FAILED, at=PRINTED_AT + timedelta(days=1), material=None)
    sleeve.printed("a", FAILED)

    b, c, a = model_page(session, sleeve.id).revisions

    assert [b.label, c.label, a.label] == ["b", "c", "a"]
    # A partly good print counts as good, and the last print doesn't say what it was made of.
    assert (b.prints, b.prints_good, b.prints_failed, b.last_print_material) == (3, 2, 1, None)
    assert (a.status, b.status, c.status) == ("print_failed", "not_checked", "not_checked")


def test_material_comes_from_the_slicer_then_the_prints(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    assert model_page(session, sleeve.id).material is None

    sleeve.printed("a", FAILED)
    material = model_page(session, sleeve.id).material
    assert material is not None
    assert (material.origin, material.revision_label, material.print_failed) == (
        "print_of_model",
        "a",
        True,
    )

    add_plate(sleeve, "b", 1, "3", source=Provenance.MANUAL)
    material = model_page(session, sleeve.id).material
    assert material is not None
    assert material.origin == "print_of_model"

    add_plate(sleeve, "b", 2, "3")
    material = model_page(session, sleeve.id).material
    assert material is not None
    assert (material.origin, material.filaments[0].material) == ("slicer", "PLA")


def test_a_total_with_an_unknown_plate_is_at_least(session: Session) -> None:
    sleeve = Sleeve(session, "2")
    add_plate(sleeve, "2", 1, "12.5")
    assert model_page(session, sleeve.id).revisions[0].plates is None

    add_plate(sleeve, "2", 2, None)
    plates = model_page(session, sleeve.id).revisions[0].plates

    assert plates is not None
    assert (plates.count, plates.grams.known_g, plates.grams.is_complete) == (
        2,
        Decimal("12.5"),
        False,
    )


def test_what_isnt_possible_says_why(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    link = Sleeve(session, name="Link")
    page = model_page(session, link.id)
    assert (page.can[PageAction.PRINT_AGAIN], page.can[PageAction.DELETE_REVISION]) == (
        "no_revision",
        "no_revision",
    )
    assert page.button == "plan_a_print"

    sleeve = Sleeve(session, "a", "b")
    assert model_page(session, sleeve.id).can == {
        "print_again": "no_file",
        "archive": None,
        "delete_revision": None,
    }

    sleeve.attach("b", "b.stl")
    sleeve.printed("a")
    page = model_page(session, sleeve.id)
    assert (page.can[PageAction.PRINT_AGAIN], page.button) == (None, "print_again")

    running = an_open_print(sleeve.revisions["b"], PrintEnd.RUNNING)
    monkeypatch.setattr(printer, "unsettled_prints", lambda _: [running])
    page = model_page(session, sleeve.id)
    assert (page.can[PageAction.ARCHIVE], page.can[PageAction.DELETE_REVISION]) == (
        "printing_now",
        "printing_now",
    )


# --- Parts --------------------------------------------------------------------------------------


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return {*value, *(key for one in value.values() for key in _keys(one))}

    return {key for one in value for key in _keys(one)} if isinstance(value, list) else set()


def test_a_simple_model_says_nothing_about_parts(client: TestClient, session: Session) -> None:
    """A62 and P7."""
    sleeve = Sleeve(session, "a")
    sleeve.attach("a", "a.stl", (1, 2, 3))
    session.commit()

    page = client.get(f"/api/v1/catalogue/models/{sleeve.id}/page").json()
    files = client.get(f"/api/v1/catalogue/models/{sleeve.id}/files").json()

    assert (page["parts"], page["model"]["is_simple"]) == (None, True)
    assert page["model"]["only_part_id"] == str(sleeve.part_id)
    assert {"parts", "part_id", "only_part_id"} >= {key for key in _keys(page) if "part" in key}
    assert files["files"][0]["part_name"] is None

    detail = ModelDetail.model_validate(client.get(f"/api/v1/library/models/{sleeve.id}").json())
    assert [part.name for part in detail.parts] == [None]


def test_every_part_has_its_own_revision_in_use(session: Session) -> None:
    """A63: a new revision of one part changes nothing for the others."""
    case = Sleeve(session, "1", name="Case")
    library.update_part(session, OWNER, case.part_id, name="Frame")
    rail = library.add_part(session, OWNER, NewPart(case.id, "Rail", 8))
    rail_1 = library.add_revision(session, OWNER, NewRevision(rail, "1"))
    case.printed("1", copies=(2, 0))
    library.save_fit(
        session,
        OWNER,
        case.revisions["1"],
        FitSave(FitResult.FIT_CONFIRMED, case.version("1")),
    )
    before = model_page(session, case.id)

    rail_2 = library.add_revision(session, OWNER, NewRevision(rail, "2", use_now=True))
    after = model_page(session, case.id)

    assert before.parts is not None
    assert after.parts is not None
    assert after.parts.parts[0] == before.parts.parts[0]
    frame, rails = after.parts.parts
    assert (frame.good_pieces, frame.status, rails.good_pieces) == (2, "fits", 0)
    assert (before.parts.parts[1].in_use, rails.in_use) == (rail_1, rail_2)
    assert (after.shown, after.in_use, after.button) == (None, None, None)
    assert after.can[PageAction.PRINT_AGAIN] == "several_parts"
    assert after.next_revision_label is None


def test_only_adding_a_revision_leaves_the_one_in_use(session: Session) -> None:
    """P14, for the revision in use and the plates."""
    case = Sleeve(session, "1", name="Case")
    add_plate(case, "1", 1, "3")
    before = imports.plates_for_model(session, case.id)

    case.add("2", use_now=False)

    assert model_page(session, case.id).in_use == case.revisions["1"]
    assert imports.plates_for_model(session, case.id) == before


def test_a_print_of_unknown_parts_is_no_zero(session: Session) -> None:
    case = Sleeve(session, "1", name="Case")
    library.update_part(session, OWNER, case.part_id, name="Frame")
    library.add_part(session, OWNER, NewPart(case.id, "Rail"))
    attempt_id = uuid4()
    unknown = UnknownContentsPrint(attempt_id, case.id, GOOD, PRINTED_AT)
    library.record_prints(session, attempt_id, [], unknown_contents=[unknown])

    parts = model_page(session, case.id).parts

    assert parts is not None
    assert all(part.has_unknown_prints for part in parts.parts)


# --- Files --------------------------------------------------------------------------------------


def test_files_stand_in_the_order_of_the_design(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    twin = Sleeve(session, "1", name="Twin")
    sleeve.attach(None, "older.stl")
    sleeve.attach("a", "photo.jpg", role=FileRole.IMAGE)
    sleeve.attach("a", "sleeve.gcode.3mf", content=b"same")
    sleeve.attach("b", "notes.HEIC", role=FileRole.OTHER)
    twin.attach("1", "other.gcode.3mf", content=b"same")
    broken = sleeve.attach("b", "broken.stl", watched_path="new/broken.stl")

    rows = model_files(session, sleeve.id).files
    library.record_parse_problem(session, rows[0].stored_file_id, "Not an STL.")
    rows = model_files(session, sleeve.id).files

    assert [row.name for row in rows] == [
        "broken.stl",
        "sleeve.gcode.3mf",
        "older.stl",
        "notes.HEIC",
        "photo.jpg",
    ]
    assert (rows[0].id, rows[0].state, rows[0].problem) == (broken, "not_read", "Not an STL.")
    assert (rows[0].watched_path, rows[0].revision_label) == ("new/broken.stl", "b")
    assert [one.model_id for one in rows[1].same_file] == [twin.id]
    assert [row.kind for row in rows[1:]] == [
        "gcode_3mf",
        "stl",
        "picture_without_view",
        "picture",
    ]

    library.delete_revision(session, OWNER, sleeve.revisions["b"])
    assert len(model_files(session, sleeve.id).files) == 3


# --- Compare ------------------------------------------------------------------------------------


def differences(found: ModelComparison, row: ComparedRow) -> list[Difference]:
    return next(one.differences for one in found.rows if one.row is row)


def codes(found: ModelComparison, row: ComparedRow) -> list[DifferenceCode]:
    return [one.code for one in differences(found, row)]


def test_two_models_side_by_side(session: Session) -> None:
    first, second = Sleeve(session, "a"), Sleeve(session, "1", name="Other")
    first.attach("a", "a.stl", (25, 27, 18))
    second.attach("1", "1.3mf", (30, 20, 18), unit="mm")
    add_plate(first, "a", 1, "12.5", duration_s=3600)
    add_plate(second, "1", 1, "13", duration_s=3000)

    found = compare(session, first.revisions["a"], second.revisions["1"])

    assert not found.is_same_model
    assert codes(found, ComparedRow.HEIGHT) == [DifferenceCode.SAME]
    assert codes(found, ComparedRow.FOOTPRINT) == [DifferenceCode.WIDER, DifferenceCode.LESS_DEEP]
    [grams] = differences(found, ComparedRow.ESTIMATE)
    assert (grams.code, grams.amount, grams.unit) == (DifferenceCode.MORE, Decimal("0.5"), "g")
    [time] = differences(found, ComparedRow.PRINT_TIME)
    assert (time.code, time.amount) == (DifferenceCode.LESS_LONG, Decimal(600))
    # Neither was printed or has a note.
    assert {row.row for row in found.rows}.isdisjoint({ComparedRow.USED, ComparedRow.NOTE})


def test_an_unknown_side_is_never_a_number(session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    sleeve.attach("a", "a.stl", (25, 27, 18))
    add_plate(sleeve, "a", 1, "12.5")
    add_plate(sleeve, "b", 2, "12.5")
    add_plate(sleeve, "b", 3, None, duration_s=None)

    found = compare(session, sleeve.revisions["a"], sleeve.revisions["b"])

    for row in (ComparedRow.HEIGHT, ComparedRow.FOOTPRINT, ComparedRow.ESTIMATE):
        [difference] = differences(found, row)
        assert (difference.code, difference.amount) == (DifferenceCode.CANT_COMPARE, None)

    library.delete_revision(session, OWNER, sleeve.revisions["b"])

    with pytest.raises(NotFoundError):
        compare(session, sleeve.revisions["a"], sleeve.revisions["b"])


@pytest.mark.parametrize(
    ("copies", "code"),
    [((None, None), "cant_compare"), ((1, None), "cant_compare"), ((1, 1), "more")],
)
def test_grams_are_only_compared_for_as_many_copies(
    session: Session, copies: tuple[int | None, int | None], code: str
) -> None:
    sleeve = Sleeve(session, "a", "b")

    for label, count, grams in zip("ab", copies, ("10", "40"), strict=True):
        old_print = ImportedPrint(
            sleeve.revisions[label], GOOD, PRINTED_AT, copies=count, grams=Decimal(grams)
        )
        library.record_imported_print(session, old_print)

    found = compare(session, sleeve.revisions["a"], sleeve.revisions["b"])

    assert codes(found, ComparedRow.USED) == [DifferenceCode(code)]


def test_two_revisions_are_compared_over_http(client: TestClient, session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    sleeve.attach("a", "a.stl", (25, 27, 18))
    sleeve.attach("b", "b.stl", (25, 27, 12))
    session.commit()
    first, second = str(sleeve.revisions["a"]), str(sleeve.revisions["b"])
    address = "/api/v1/catalogue/compare"

    found = client.get(address, params={"a": first, "b": second}).json()
    unknown = client.get(address, params={"a": first, "b": str(uuid4())})

    assert (found["first"]["revision_id"], found["second"]["revision_id"]) == (first, second)
    [height] = [row["differences"] for row in found["rows"] if row["row"] == "height"]
    assert [(one["code"], Decimal(one["amount"])) for one in height] == [("shorter", Decimal(6))]
    assert unknown.status_code == 404


# --- Deleting a revision ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("end", "code"), [(PrintEnd.RUNNING, "printing_now"), (PrintEnd.ENDED, "has_prints")]
)
def test_a_revision_in_an_open_print_stays(
    session: Session, monkeypatch: pytest.MonkeyPatch, end: PrintEnd, code: str
) -> None:
    sleeve = Sleeve(session, "a", "b")
    found = [an_open_print(sleeve.revisions["b"], end)]
    monkeypatch.setattr(printer, "unsettled_prints", lambda _: found)

    with pytest.raises(ConflictError) as refused:
        delete_revision(session, OWNER, sleeve.revisions["b"])

    assert refused.value.code == code
    assert model_page(session, sleeve.id).revisions[0].delete_refusal == code


def test_a_revision_is_deleted_over_http(client: TestClient, session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    session.commit()
    address = f"/api/v1/catalogue/revisions/{sleeve.revisions['b']}"
    key = {"Idempotency-Key": str(uuid4())}

    done = client.delete(address, headers=key)
    again = client.delete(address, headers=key)
    last = client.delete(f"/api/v1/catalogue/revisions/{sleeve.revisions['a']}")

    assert (done.status_code, again.json()) == (200, done.json())
    assert (last.status_code, last.json()["code"]) == (409, "last_revision")
    page = client.get(f"/api/v1/catalogue/models/{sleeve.id}/page").json()
    assert [one["label"] for one in page["revisions"]] == ["a"]


@pytest.mark.parametrize("case", ["has prints", "is the last one", "is printing now"])
def test_the_form_of_a_revision_never_deletes_it(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Deleting has a route of its own, with the rules."""
    labels = ("b",) if case == "is the last one" else ("a", "b")
    sleeve = Sleeve(session, *labels)

    if case == "has prints":
        sleeve.printed("b")

    if case == "is printing now":
        found = [an_open_print(sleeve.revisions["b"], PrintEnd.RUNNING)]
        monkeypatch.setattr(printer, "unsettled_prints", lambda _: found)

    form = {"version": sleeve.version("b"), "label": "b", "notes": None, "archived": True}
    session.commit()

    refused = client.patch(f"/api/v1/library/revisions/{sleeve.revisions['b']}", json=form)

    assert (refused.status_code, refused.json()["code"]) == (409, "use_delete")
    page = client.get(f"/api/v1/catalogue/models/{sleeve.id}/page").json()
    assert [one["label"] for one in page["revisions"]] == [*reversed(labels)]


def test_the_form_of_a_revision_brings_it_back(client: TestClient, session: Session) -> None:
    sleeve = Sleeve(session, "a", "b")
    delete_revision(session, OWNER, sleeve.revisions["b"])
    form = {"version": sleeve.version("b"), "label": "b", "notes": None, "archived": False}
    session.commit()

    done = client.patch(f"/api/v1/library/revisions/{sleeve.revisions['b']}", json=form)

    assert done.status_code == 200
    page = client.get(f"/api/v1/catalogue/models/{sleeve.id}/page").json()
    assert [one["label"] for one in page["revisions"]] == ["a", "b"]


# --- Material and colour typed with the grams -----------------------------------------------------


def test_typed_figures_give_the_material_and_colour_of_the_used_channels(
    session: Session,
) -> None:
    sleeve = Sleeve(session, "b")
    plate_id = add_plate(sleeve, "b", 1, None, source=Provenance.MANUAL)
    imports.set_manual_estimate(
        session,
        OWNER,
        plate_id,
        channels=(
            ChannelRequirement(1, "PLA", "White", "#ffffff", None),
            ChannelRequirement(2, "PETG", "Black", "#000000", Decimal("20")),
        ),
        total_grams=Decimal("20"),
        duration_s=None,
        not_used=[1],
    )

    page = model_page(session, sleeve.id)
    [card] = list_models(session, CataloguePage()).items

    assert page.material is not None
    assert page.material.origin == "entered"
    assert [(one.material, one.colour_name) for one in page.material.filaments] == [
        ("PETG", "Black")
    ]
    assert [(one.material, one.colour_name) for one in card.filaments] == [("PETG", "Black")]
