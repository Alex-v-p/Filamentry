"""Something else changes the model at the very moment that a file is added, or that this is undone.

Whatever it is, the undo never takes it away (``imports/locks.py``).
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from types import ModuleType
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import removal
from filamentry.core.database import unit_of_work
from filamentry.imports import added_rows, manual, review
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.imports.models import Estimate, ImportRecord, Plate, ProjectObject
from filamentry.library import service as library
from filamentry.library.models import Revision, Tag
from tests.test_imports_drafts_routes import a_gcode, a_project, a_sliced_3mf
from tests.test_imports_drafts_rules import gcode, one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
from tests.test_imports_support import channel
from tests.test_library_parts import wait_until_blocked

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres

type Change = Callable[[Session, UUID], None]


def _type_figures(session: Session, model_id: UUID) -> None:
    plate_id = session.scalars(
        select(Plate.id).where(Plate.model_id == model_id).order_by(Plate.position).limit(1)
    ).one()
    manual.set_manual_estimate(
        session,
        OWNER,
        plate_id,
        channels=[ChannelRequirement(1, "PETG", None, "#111111", Decimal(3))],
        total_grams=None,
        duration_s=60,
    )


def _make_a_plate(session: Session, model_id: UUID) -> None:
    [part] = library.parts_of(session, model_id)
    assert part.best_revision is not None
    contents = (PlateContent(part.best_revision.revision_id, 2),)
    manual.create_plate(session, OWNER, NewPlate(model_id, "By hand", contents))


def _type_a_tag(session: Session, model_id: UUID) -> None:
    library.add_tag(session, OWNER, model_id, "Garage")


def _what_was_changed(incoming: Incoming, model_id: UUID) -> tuple[int, int, int]:
    """How many typed figures, plates by hand and typed tags there are."""
    with incoming.factory() as session:
        typed = session.scalars(select(Estimate).where(Estimate.duration_s == 60)).all()
        by_hand = session.scalars(select(Plate).where(Plate.name == "By hand")).all()
        tags = session.scalars(select(Tag).where(Tag.model_id == model_id)).all()

    return len(typed), len(by_hand), len(tags)


CHANGES: dict[str, tuple[Change, tuple[int, int, int]]] = {
    "typed figures": (_type_figures, (1, 0, 0)),
    "a plate by hand": (_make_a_plate, (0, 1, 0)),
    "a tag": (_type_a_tag, (0, 0, 1)),
}


def _joining(incoming: Incoming) -> tuple[UUID, dict[str, Any]]:
    """A model, and the page of a file that is about to give it a new revision."""
    model_id = incoming.new_model("sleeve.3mf", one_part())
    page = incoming.one("sleeve-v2.3mf", one_part("another-shape"))

    return UUID(model_id), incoming.say(page, belongs_to=page["next_question"]["suggested"])


def _take_back(incoming: Incoming, page: dict[str, Any]) -> Any:
    return incoming.client.post(f"{API}/files/{page['id']}/take-back", headers=incoming.key())


def _try_halfway(
    monkeypatch: pytest.MonkeyPatch,
    incoming: Incoming,
    halfway: tuple[ModuleType, str],
    change: Callable[[Session], None],
) -> list[bool]:
    """Tries the change in a session of its own, right before this function is called. The answer
    holds per call whether it had to wait."""
    module, name = halfway
    original = getattr(module, name)
    had_to_wait: list[bool] = []

    def tried_first(*args: Any, **kwargs: Any) -> Any:
        try:
            with unit_of_work(incoming.factory) as other:
                other.execute(text("SET LOCAL lock_timeout = '300ms'"))
                change(other)
        except OperationalError:
            had_to_wait.append(True)
        else:
            had_to_wait.append(False)

        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, tried_first)

    return had_to_wait


@pytest.mark.parametrize("what", CHANGES)
def test_a_change_waits_until_the_file_is_added_and_then_stops_its_undo(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    change, expected = CHANGES[what]
    model_id, page = _joining(incoming)

    with monkeypatch.context() as patch:
        had_to_wait = _try_halfway(
            patch, incoming, (review, "file_subject"), lambda other: change(other, model_id)
        )
        incoming.added(page)

    assert had_to_wait == [True]
    assert _what_was_changed(incoming, model_id) == (0, 0, 0)

    # What waited goes on now.
    with unit_of_work(incoming.factory) as session:
        change(session, model_id)

    refused = _take_back(incoming, page)
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_added")
    assert _what_was_changed(incoming, model_id) == expected


@pytest.mark.parametrize("what", CHANGES)
def test_a_change_waits_until_the_file_is_taken_back_and_then_stays(
    incoming: Incoming, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    change, expected = CHANGES[what]
    model_id, page = _joining(incoming)
    incoming.added(page)

    with monkeypatch.context() as patch:
        # The state was compared by now, and nothing was put back yet.
        had_to_wait = _try_halfway(
            patch, incoming, (added_rows, "put_back"), lambda other: change(other, model_id)
        )
        undone = _take_back(incoming, page)

    assert undone.status_code == 200, undone.text
    assert had_to_wait == [True]

    with unit_of_work(incoming.factory) as session:
        change(session, model_id)

    assert _what_was_changed(incoming, model_id) == expected


def test_a_tag_that_is_just_being_saved_is_none_of_the_file(incoming: Incoming) -> None:
    model_id, page = _joining(incoming)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as owner:
            _type_a_tag(owner, model_id)
            adding = pool.submit(incoming.add, page)
            wait_until_blocked(incoming.factory)

        added = adding.result(timeout=30)

    assert added.status_code == 200, added.text
    assert _take_back(incoming, page).status_code == 200
    assert _what_was_changed(incoming, model_id) == (0, 0, 1)


def test_figures_that_are_just_being_typed_are_shown_first(incoming: Incoming) -> None:
    """The page showed the plate without them, so nothing is added yet."""
    model_id, page = _joining(incoming)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as owner:
            _type_figures(owner, model_id)
            adding = pool.submit(incoming.add, page)
            wait_until_blocked(incoming.factory)

        refused = adding.result(timeout=30)

    assert (refused.status_code, refused.json()["code"]) == (409, "outcome_changed")
    assert _what_was_changed(incoming, model_id) == (1, 0, 0)


# --- An import and the file that goes with it -----------------------------------------------------


type Request = Callable[[Incoming, dict[str, Any]], Any]


def _type_a_name(incoming: Incoming, page: dict[str, Any]) -> Any:
    return incoming.client.patch(
        f"{API}/files/{page['id']}/draft",
        json={"version": page["version"], "changes": {"name": "Rail"}},
        headers=incoming.key(),
    )


def _type_a_name_at_the_partner(incoming: Incoming, page: dict[str, Any]) -> Any:
    return _type_a_name(incoming, {**page, "id": page["goes_with"][0]["id"]})


def _post(action: str) -> Request:
    def request(incoming: Incoming, page: dict[str, Any]) -> Any:
        return incoming.client.post(f"{API}/files/{page['id']}/{action}", headers=incoming.key())

    return request


def _add_a_gcode(incoming: Incoming, page: dict[str, Any]) -> Any:
    url = f"{API}/uploads/files/{page['id']}/sliced"

    return incoming.send("more.gcode", a_gcode("15"), url=url)


def _replace(incoming: Incoming, page: dict[str, Any]) -> Any:
    url = f"{API}/uploads/files/{page['id']}/replacement"

    return incoming.send("other.3mf", a_project("20", shape="other"), url=url)


SLICED_FIRST = ("rail.gcode.3mf", "rail.3mf")
REQUESTS: dict[str, tuple[Request, tuple[str, str]]] = {
    "typing": (_type_a_name, SLICED_FIRST),
    "typing at the address of the partner": (_type_a_name_at_the_partner, SLICED_FIRST[::-1]),
    "reading again": (_post("read-again"), SLICED_FIRST),
    "keeping apart": (_post("keep-apart"), SLICED_FIRST),
    "a sliced file": (_add_a_gcode, SLICED_FIRST),
    "a replacement": (_replace, SLICED_FIRST),
}


@pytest.mark.parametrize("what", REQUESTS)
def test_a_save_takes_an_import_and_its_partner_in_one_order(incoming: Incoming, what: str) -> None:
    """The other one is a page that is just being read: it has the older file, and wants both."""
    request, names = REQUESTS[what]
    files = {"rail.gcode.3mf": a_sliced_3mf("15"), "rail.3mf": a_project("15")}
    ids = dict(zip(names, incoming.drop({name: files[name] for name in names}), strict=True))
    page = incoming.get(ids["rail.3mf"])
    older, newer = (UUID(ids[name]) for name in names)
    assert [one["id"] for one in page["goes_with"]] == [ids["rail.gcode.3mf"]]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as reading:
            _hold(reading, older)
            saving = pool.submit(request, incoming, page)
            wait_until_blocked(incoming.factory)
            # Would never come back if the save had this one by now.
            reading.execute(text("SET LOCAL lock_timeout = '2s'"))
            _hold(reading, newer)

        saved = saving.result(timeout=30)

    assert saved.status_code < 300, saved.text


def _hold(session: Session, import_id: UUID) -> None:
    session.execute(select(ImportRecord.id).where(ImportRecord.id == import_id).with_for_update())


# --- What an undo takes away while something else waits for it ------------------------------------


@pytest.mark.parametrize("answer", ["confirm", "use", "shape-answer"])
@pytest.mark.parametrize("kind", ["plate", "new_plate"])
def test_figures_that_an_undo_took_away_are_refused(
    incoming: Incoming, kind: str, answer: str
) -> None:
    model_id = incoming.new_model("sleeve.3mf", one_part())
    [known] = incoming.plates(model_id).values()
    page = incoming.one("sleeve.gcode", gcode(channel("4.5")))
    plate_id = known["plate_id"] if kind == "plate" else None
    page = incoming.say(
        page, belongs_to={"kind": kind, "model_id": model_id, "plate_id": plate_id}
    )
    incoming.added(page)

    with incoming.factory() as session:
        [figures] = session.scalars(select(Estimate)).all()

    bodies = {"confirm": {"outcome_key": "x"}, "use": None, "shape-answer": {"answer": "yes"}}

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as undoing:
            removal.take_back_file(undoing, OWNER, UUID(page["id"]))
            answering = pool.submit(
                incoming.client.post,
                f"{API}/figures/{figures.id}/{answer}",
                json=bodies[answer],
                headers=incoming.key(),
            )
            wait_until_blocked(incoming.factory)

        refused = answering.result(timeout=30)

    assert refused.status_code in (404, 409), refused.text


def test_a_file_that_is_read_during_an_undo_joins_what_is_left(incoming: Incoming) -> None:
    """The old upload has the shape of the revision that goes."""
    model_id, page = _joining(incoming)
    incoming.added(page)
    content = b"PK\x03\x04the same shape again"
    incoming.reader.results[content] = one_part("another-shape")
    sent = incoming.client.post(
        f"{API}/uploads",
        data={"target": "model", "model_id": str(model_id)},
        files={"files": ("again.3mf", content)},
        headers=incoming.key(),
    )
    assert sent.status_code == 201, sent.text

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as undoing:
            removal.take_back_file(undoing, OWNER, UUID(page["id"]))
            reading = pool.submit(incoming.read)
            wait_until_blocked(incoming.factory)

        reading.result(timeout=30)

    record = incoming.record(sent.json()["records"][0]["id"])
    # Another shape than the model has now, so the owner says what it is.
    assert (record.status, record.question["kind"]) == ("done", "new_revision")

    with incoming.factory() as session:
        linked = set(session.scalars(select(ProjectObject.revision_id)))
        assert linked - {None} <= set(session.scalars(select(Revision.id)))


def test_deleting_a_model_waits_for_an_undo_without_a_circle(incoming: Incoming) -> None:
    """Both need the import and the model; whoever has the import goes first."""
    model_id, page = _joining(incoming)
    incoming.added(page)
    archived = incoming.client.post(
        "/api/v1/catalogue/archive",
        json={"model_ids": [str(model_id)], "archived": True},
        headers=incoming.key(),
    )
    assert archived.status_code == 200, archived.text

    def delete() -> None:
        with unit_of_work(incoming.factory) as session:
            removal.delete_model(session, OWNER, model_id)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(incoming.factory) as undoing:
            # As far as an undo gets with its first two steps.
            undoing.execute(
                select(ImportRecord.id)
                .where(ImportRecord.id == UUID(page["id"]))
                .with_for_update()
            )
            deleting = pool.submit(delete)
            wait_until_blocked(incoming.factory)
            # Would never come back if the other one held the model by now.
            undoing.execute(text("SET LOCAL lock_timeout = '2s'"))
            library.lock_models_of_prints(undoing, model_ids=[model_id])

        deleting.result(timeout=30)

    assert incoming.library_rows()["library_models"] == 0
