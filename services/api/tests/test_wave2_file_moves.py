"""``library.move_file_to_revision``: within one model, without history, once."""

import io
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.errors import NotFoundError
from filamentry.library import models
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel, NewModelFile, NewRevision

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]


def _model_with_revision(session: Session, name: str) -> tuple[UUID, UUID]:
    model_id = library.create_model(session, OWNER, NewModel(name=name)).model_id
    part_id = library.parts_of(session, model_id)[0].part_id

    return model_id, library.add_revision(session, OWNER, NewRevision(part_id, "v1"))


def _loose_file(session: Session, model_id: UUID) -> UUID:
    stored = library.store_file(session, io.BytesIO(b"synthetic"))
    new = NewModelFile(
        model_id=model_id,
        revision_id=None,
        stored_file_id=stored.id,
        display_name="rail.3mf",
        role=FileRole.MODEL,
    )

    return library.attach_file(session, OWNER, new)


def _entries(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ActivityRecord)) or 0


def test_the_file_moves_once_and_writes_no_history(session_factory: Factory) -> None:
    with session_factory() as session, session.begin():
        model_id, revision_id = _model_with_revision(session, "Drive rail")
        file_id = _loose_file(session, model_id)
        entries = _entries(session)

        library.move_file_to_revision(session, OWNER, file_id, revision_id)
        library.move_file_to_revision(session, OWNER, file_id, revision_id)

        assert session.get_one(models.ModelFile, file_id).revision_id == revision_id
        assert _entries(session) == entries


def test_a_revision_of_another_model_is_refused(session_factory: Factory) -> None:
    with session_factory() as session, session.begin():
        model_id, _ = _model_with_revision(session, "Drive rail")
        _, foreign_revision_id = _model_with_revision(session, "Hood")
        file_id = _loose_file(session, model_id)

        with pytest.raises(NotFoundError):
            library.move_file_to_revision(session, OWNER, file_id, foreign_revision_id)

        assert session.get_one(models.ModelFile, file_id).revision_id is None


def test_a_move_to_another_model_happens_and_is_recorded_once(session_factory: Factory) -> None:
    with session_factory() as session, session.begin():
        model_id, _ = _model_with_revision(session, "Drive rail")
        other_model_id, _ = _model_with_revision(session, "Hood")
        file_id = _loose_file(session, model_id)
        entries = _entries(session)

        assert library.move_file_to_model(session, OWNER, file_id, other_model_id)
        assert not library.move_file_to_model(session, OWNER, file_id, other_model_id)

        assert session.get_one(models.ModelFile, file_id).model_id == other_model_id
        assert _entries(session) == entries + 1
