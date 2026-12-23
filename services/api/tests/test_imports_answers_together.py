"""Two answers at the same moment, each in its own database session."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Barrier, BrokenBarrierError
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.errors import ConflictError
from filamentry.imports import decisions
from tests.test_imports_certain_links import CAP_AND_LID, next_version
from tests.test_imports_support import Importer, fake_reader, importer, library_notes
from tests.test_imports_unsure_answers import (
    BASE,
    CHANGED_BASE,
    LEFT,
    Answer,
    confirm_as_proposed,
    known_kit,
    new_revision_of,
    on_plate,
)

__all__ = ["fake_reader", "importer", "library_notes"]

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("second_kind", ["parts", "new_revision"])
def test_two_answers_at_once_wait_for_each_other(
    second_kind: str,
    importer: Importer,
    session_factory: sessionmaker[Session],
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kit = known_kit(importer, session_factory, LEFT | BASE)
    first = next_version(importer, kit, LEFT | BASE | CAP_AND_LID)
    # A changed base makes the second file a question about a revision.
    base = BASE if second_kind == "parts" else CHANGED_BASE
    second = next_version(importer, kit, LEFT | base | CAP_AND_LID, "kit-3")
    second_answer = confirm_as_proposed if second_kind == "parts" else new_revision_of("base")
    assert second.question["kind"] == second_kind

    # Both hold their own import by now, or one waits for the other and the barrier gives up.
    both_loaded = Barrier(2)
    open_question = decisions._open_question

    def open_together(*arguments: Any) -> Any:
        with suppress(BrokenBarrierError):
            both_loaded.wait(timeout=1)

        return open_question(*arguments)

    monkeypatch.setattr(decisions, "_open_question", open_together)

    def answer(record: Any, give: Answer) -> str:
        with session_factory() as own_session:
            # A real deadlock ends one of them after PostgreSQL's own second.
            try:
                with own_session.begin():
                    give(own_session, record, kit)
            except ConflictError:
                return "changed meanwhile"

        return "stored"

    with ThreadPoolExecutor(2) as pool:
        results = [
            pool.submit(answer, first, confirm_as_proposed),
            pool.submit(answer, second, second_answer),
        ]
        outcomes = {result.result(timeout=30) for result in results}

    assert "stored" in outcomes
    record_id: UUID = first.id
    assigned, waiting = on_plate(session, importer.record(record_id))
    assert sum(assigned.values()) + len(waiting) == 5
