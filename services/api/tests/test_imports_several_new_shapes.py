"""A file with several new shapes never lands on one part without a question (B32.21, B86)."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.imports import decisions
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.models import ProjectObject
from tests.test_imports_support import (
    Importer,
    described,
    fake_reader,
    importer,
    into_model,
    library_notes,
)

__all__ = ["fake_reader", "importer", "library_notes"]
pytestmark = pytest.mark.postgres

_FIRST = {"rail": ("rail", "shape-rail")}
_SEVERAL_NEW = {
    "hood": ("hood", "shape-hood"),
    "grille": ("grille", "shape-grille"),
    "foot": ("foot", "shape-foot"),
}


def _links(factory: sessionmaker[Session], project_id: UUID) -> dict[str, UUID | None]:
    with factory() as session:
        rows = session.query(ProjectObject).filter(ProjectObject.project_id == project_id)

        return {row.key: row.revision_id for row in rows}


@pytest.mark.parametrize("action", [RevisionAction.NEW_PART, RevisionAction.NEW_REVISION])
def test_several_new_shapes_are_all_asked_about(
    importer: Importer, session_factory: sessionmaker[Session], action: RevisionAction
) -> None:
    first: Any = importer.one("rail.3mf", b"rail", described(_FIRST, shape="one"))
    second: Any = importer.one(
        "more.3mf", b"more", described(_SEVERAL_NEW, shape="two"), into_model(first.model_id)
    )
    assert second.question["kind"] == "new_revision"

    with unit_of_work(session_factory) as session:
        decisions.decide_revision(
            session,
            OWNER,
            second.id,
            second.version,
            action,
            part_ids=[UUID(part_id) for part_id in second.question["part_ids"]],
            # Like none of the three, so no name links one of them.
            part_name="Cover",
        )

    answered = importer.record(second.id)

    # Each shape waits for its own answer, and no object was linked without being shown.
    assert answered.question["kind"] == "parts"
    assert {tuple(part["object_keys"]) for part in answered.question["parts"]} == {
        ("hood",),
        ("grille",),
        ("foot",),
    }
    assert set(_links(session_factory, answered.project_id).values()) == {None}
