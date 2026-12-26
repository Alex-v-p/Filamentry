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
from filamentry.imports.models import Estimate, ImportRecord, Plate
from filamentry.library import service as library
from filamentry.library.models import Tag
from tests.test_imports_drafts_rules import one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming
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
