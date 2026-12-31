"""A model gets a tag or collection at the moment that the owner changes that everywhere."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ChangedElsewhereError, ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.library.models import Collection, TagName
from tests.test_library_parts import wait_until_blocked

pytestmark = pytest.mark.postgres

type Factory = sessionmaker[Session]


def _made(factory: Factory) -> tuple[UUID, UUID, UUID]:
    """A model without anything, a tag and a collection that another model has."""
    with unit_of_work(factory) as session:
        library.create_model(
            session, OWNER, NewModel("Comb", tags=("cable",), collections=("Workshop",))
        )
        clip = library.create_model(session, OWNER, NewModel("Clip")).model_id

        return (
            clip,
            session.scalars(select(TagName.id)).one(),
            session.scalars(select(Collection.id)).one(),
        )


def _rename_tag(session: Session, tag: UUID, _: UUID) -> object:
    return library.rename_tag(session, OWNER, tag, "kabel", version=1)


def _delete_tag(session: Session, tag: UUID, _: UUID) -> object:
    return library.delete_tag(session, OWNER, tag)


def _delete_collection(session: Session, _: UUID, collection: UUID) -> object:
    return library.delete_collection(session, OWNER, collection)


@pytest.mark.parametrize("change", [_rename_tag, _delete_tag, _delete_collection])
def test_a_model_that_joins_meanwhile_is_not_missed(
    session_factory: Factory, change: Callable[[Session, UUID, UUID], object]
) -> None:
    clip, tag, collection = _made(session_factory)

    def change_it() -> None:
        with unit_of_work(session_factory) as session:
            change(session, tag, collection)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as joining:
            library.bulk_tags(joining, OWNER, [clip], ["cable"], [])
            library.bulk_collections(joining, OWNER, [clip], [collection], [])
            changing = pool.submit(change_it)
            wait_until_blocked(session_factory)

        with pytest.raises(ChangedElsewhereError):
            changing.result(timeout=30)

    # Trying again reaches both models.
    change_it()


def test_a_tag_typed_during_a_rename_gets_its_own_name(session_factory: Factory) -> None:
    clip, tag, _ = _made(session_factory)

    def type_it() -> None:
        with unit_of_work(session_factory) as session:
            library.add_tag(session, OWNER, clip, "cable")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as renaming:
            # Locked and not renamed yet, the moment at which the other one finds the old name.
            renaming.get_one(TagName, tag, with_for_update=True)
            typing = pool.submit(type_it)
            wait_until_blocked(session_factory)
            library.rename_tag(renaming, OWNER, tag, "kabel", version=1)

        typing.result(timeout=30)

    with session_factory() as session:
        assert {one.name: one.models for one in library.list_tags(session).tags} == {
            "cable": 1,
            "kabel": 1,
        }


def test_an_undo_sees_a_rename_that_was_not_saved_yet(session_factory: Factory) -> None:
    _, _, collection = _made(session_factory)

    with unit_of_work(session_factory) as session:
        first = library.rename_collection(session, OWNER, collection, "Shed", version=1).event_id
        assert first is not None

    def undo_it() -> None:
        with unit_of_work(session_factory) as session:
            library.undo(session, OWNER, first)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as renaming:
            library.rename_collection(renaming, OWNER, collection, "Barn", version=2)
            undoing = pool.submit(undo_it)
            wait_until_blocked(session_factory)

        with pytest.raises(ConflictError) as refusal:
            undoing.result(timeout=30)

    assert refusal.value.code == "cannot_be_undone"

    with session_factory() as session:
        assert [one.name for one in library.list_collections(session)] == ["Barn"]
