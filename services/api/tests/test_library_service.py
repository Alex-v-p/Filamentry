import io
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import NotFoundError
from filamentry.library import service as library
from filamentry.library.contracts import (
    FileRole,
    FitResult,
    NewModel,
    NewModelFile,
    NewPart,
    NewRevision,
)
from filamentry.library.models import StoredFile

pytestmark = pytest.mark.postgres


def test_two_models_can_share_the_same_bytes(session: Session) -> None:
    references = []

    for name in ("Two-piece sample", "Two-piece sample, incoming"):
        stored = library.store_file(session, io.BytesIO(b"identical"))
        created = library.create_model(session, OWNER, NewModel(name=name))
        revision_id = library.add_revision(
            session, OWNER, NewRevision(part_id=created.part_id, label="v1", fit=FitResult.POOR_FIT)
        )
        library.attach_file(
            session,
            OWNER,
            NewModelFile(created.model_id, revision_id, stored.id, f"{name}.3mf", FileRole.MODEL),
        )
        references.append((stored.id, revision_id))

    (first_file, first_revision), (second_file, second_revision) = references

    assert first_file == second_file
    assert first_revision != second_revision

    refs = library.revision_refs(session, [first_revision, second_revision])

    assert refs[first_revision].model_name == "Two-piece sample"
    assert refs[second_revision].fit is FitResult.POOR_FIT


def test_parts_have_their_own_revisions(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel(name="NAS enclosure"))
    rail = library.add_part(session, OWNER, NewPart(model.model_id, "Drive rail", quantity=8))
    frame = library.add_part(session, OWNER, NewPart(model.model_id, "Frame"))
    rail_r1 = library.add_revision(session, OWNER, NewRevision(rail, "r1", fit=FitResult.FAILED))
    frame_r1 = library.add_revision(session, OWNER, NewRevision(frame, "r1"))

    refs = library.revision_refs(session, [rail_r1, frame_r1])

    assert (refs[rail_r1].part_name, refs[rail_r1].fit) == ("Drive rail", FitResult.FAILED)
    assert (refs[frame_r1].part_name, refs[frame_r1].fit) == ("Frame", FitResult.UNTESTED)


def test_a_file_cannot_point_to_a_revision_of_another_model(session: Session) -> None:
    sleeve = library.create_model(session, OWNER, NewModel(name="Sleeve"))
    other = library.create_model(session, OWNER, NewModel(name="Fan guard"))
    revision_id = library.add_revision(session, OWNER, NewRevision(sleeve.part_id, "a"))
    stored = library.store_file(session, io.BytesIO(b"mesh"))

    with pytest.raises(NotFoundError):
        library.attach_file(
            session,
            OWNER,
            NewModelFile(other.model_id, revision_id, stored.id, "a.stl", FileRole.MODEL),
        )


def test_attaching_the_same_file_twice_makes_one_reference(session: Session) -> None:
    model = library.create_model(session, OWNER, NewModel(name="Sleeve"))
    stored = library.store_file(session, io.BytesIO(b"mesh"))
    new = NewModelFile(model.model_id, None, stored.id, "a.stl", FileRole.MODEL)

    assert library.attach_file(session, OWNER, new) == library.attach_file(session, OWNER, new)


def test_bytes_that_another_module_uses_cannot_be_deleted(session: Session) -> None:
    attempt_id = uuid4()
    first = library.store_file(session, io.BytesIO(b"first photo"))
    second = library.store_file(session, io.BytesIO(b"second photo"))
    library.hold_file(session, first.id, "attempt_photo", attempt_id)
    library.hold_file(session, second.id, "attempt_photo", attempt_id)

    # A replaced photo is no longer in use.
    session.execute(delete(StoredFile).where(StoredFile.id == first.id))

    with pytest.raises(IntegrityError):
        session.execute(delete(StoredFile).where(StoredFile.id == second.id))
