"""The revision of an older file arrives while the owner is saving which revision to use."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import FitResult, FitSave, NewModel, NewRevision
from filamentry.library.models import Revision
from tests.test_library_parts import wait_until_blocked

pytestmark = pytest.mark.postgres


def _use(session: Session, revision_id: UUID) -> None:
    library.set_preferred(session, OWNER, revision_id, True)


def _fits(session: Session, revision_id: UUID) -> None:
    version = session.get_one(Revision, revision_id).version
    form = FitSave(FitResult.FIT_CONFIRMED, version, use_now=True)
    library.save_fit(session, OWNER, revision_id, form)


@pytest.mark.parametrize("owner_saves", [_use, _fits])
def test_an_older_file_keeps_what_the_owner_saved_meanwhile(
    session_factory: sessionmaker[Session], owner_saves: Callable[[Session, UUID], None]
) -> None:
    with unit_of_work(session_factory) as session:
        model_id = library.create_model(session, OWNER, NewModel("Sleeve")).model_id
        part_id = library.parts_of(session, model_id)[0].part_id
        first_id = library.add_revision(session, OWNER, NewRevision(part_id, "r1"))
        library.add_revision(session, OWNER, NewRevision(part_id, "r2"))

    def import_older_file() -> None:
        with unit_of_work(session_factory) as session:
            # The import has looked at the revisions before, and its session still holds them.
            seen = session.scalars(select(Revision).where(Revision.part_id == part_id)).all()
            library.add_older_revision(session, OWNER, NewRevision(part_id, "r3"))

            assert seen

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as owner:
            owner_saves(owner, first_id)
            importing = pool.submit(import_older_file)
            wait_until_blocked(session_factory)

        importing.result(timeout=30)

    with session_factory() as session:
        part = library.parts_of(session, model_id)[0]

        assert part.best_revision is not None
        assert part.best_revision.revision_id == first_id
