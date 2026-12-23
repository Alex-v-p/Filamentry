import io

import pytest
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, FitResult, NewModel, NewModelFile, NewRevision

pytestmark = pytest.mark.postgres


def test_two_models_can_share_the_same_bytes(session: Session) -> None:
    references = []

    for name in ("Two-piece sample", "Two-piece sample, incoming"):
        stored = library.store_file(session, io.BytesIO(b"identical"))
        model_id = library.create_model(session, OWNER, NewModel(name=name))
        revision_id = library.add_revision(
            session, OWNER, NewRevision(model_id=model_id, label="v1", fit=FitResult.POOR_FIT)
        )
        library.attach_file(
            session,
            OWNER,
            NewModelFile(revision_id, stored.id, f"{name}.3mf", FileRole.MODEL),
        )
        references.append((stored.id, revision_id))

    (first_file, first_revision), (second_file, second_revision) = references

    assert first_file == second_file
    assert first_revision != second_revision

    refs = library.revision_refs(session, [first_revision, second_revision])

    assert refs[first_revision].model_name == "Two-piece sample"
    assert refs[second_revision].fit is FitResult.POOR_FIT
