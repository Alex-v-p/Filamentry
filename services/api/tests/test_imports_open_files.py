"""Files of an import that is still open: their previews are told about, kept and made again."""

from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select

from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobStatus
from filamentry.core.settings import get_settings
from filamentry.imports.parsing.types import ParsedFile, ParseProblem
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind
from filamentry.storage.jobs import make_previews_again
from tests.test_imports_drafts_rules import one_part
from tests.test_imports_drafts_support import API, Incoming, fake_reader, incoming

__all__ = ["fake_reader", "incoming"]
pytestmark = pytest.mark.postgres


def _stored(incoming: Incoming, import_id: str) -> UUID:
    stored: UUID = incoming.record(import_id).stored_file_id

    return stored


def _draw(incoming: Incoming, stored_file_id: UUID) -> list[Path]:
    """What the reader leaves behind, and the full version."""
    drawn = []

    with unit_of_work(incoming.factory) as session:
        for kind, relative in (
            (DerivativeKind.THUMBNAIL, f"imports/{stored_file_id}/thumbnail.webp"),
            (DerivativeKind.PREVIEW_MESH, f"imports/{stored_file_id}/preview.glb"),
            (DerivativeKind.PREVIEW_FULL, f"imports/full-{stored_file_id}/preview.glb"),
        ):
            path = get_settings().derived_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic")
            library.record_derivative(session, stored_file_id, kind, relative, "image/x")
            drawn.append(path)

    return drawn


def _clear(incoming: Incoming) -> None:
    cleared = incoming.client.post("/api/v1/storage/previews/clear", headers=incoming.key())
    assert cleared.status_code == 200, cleared.text


def _to_draw(incoming: Incoming) -> list[str]:
    with incoming.factory() as session:
        jobs = session.scalars(
            select(Job).where(Job.kind == "imports.pictures", Job.status == JobStatus.QUEUED)
        )

        return [job.payload["stored_file_id"] for job in jobs]


@pytest.mark.parametrize(
    ("problem", "code"), [(None, "preview_not_ready"), ("preview_failed", "not_found")]
)
def test_a_waiting_file_says_whether_its_preview_is_still_to_come(
    incoming: Incoming, problem: str | None, code: str
) -> None:
    found = (ParseProblem(code=problem, message="No preview."),) if problem else ()
    parsed: ParsedFile = one_part().model_copy(update={"problems": found})
    page = incoming.one("sleeve.3mf", parsed)
    answer = incoming.client.get(
        f"/api/v1/library/files/{_stored(incoming, page['id'])}/preview"
    )

    assert (answer.status_code, answer.json()["code"]) == (404, code)


def test_clearing_keeps_the_previews_of_an_open_import(incoming: Incoming) -> None:
    open_page = incoming.one("sleeve.3mf", one_part())
    added = incoming.one("comb.3mf", one_part("comb"))
    incoming.added(added)
    kept = _draw(incoming, _stored(incoming, open_page["id"]))
    cleared = _draw(incoming, _stored(incoming, added["id"]))

    _clear(incoming)

    assert [path.exists() for path in kept] == [True, True, True]
    assert [path.exists() for path in cleared] == [False, False, False]
    assert _to_draw(incoming) == [str(_stored(incoming, added["id"]))]


def test_clearing_keeps_the_previews_of_a_file_that_can_still_come_back(
    incoming: Incoming,
) -> None:
    page = incoming.one("sleeve.3mf", one_part())
    kept = _draw(incoming, _stored(incoming, page["id"]))
    incoming.client.post(f"{API}/files/discard", json={"ids": [page["id"]]}, headers=incoming.key())

    _clear(incoming)

    assert all(path.exists() for path in kept)


def test_a_lost_preview_of_an_open_import_is_made_again(incoming: Incoming) -> None:
    """As after a restore, which brings no previews back."""
    page = incoming.one("sleeve.3mf", one_part())
    stored_file_id = _stored(incoming, page["id"])

    for path in _draw(incoming, stored_file_id):
        path.unlink()

    make_previews_again(incoming.factory)
    make_previews_again(incoming.factory)

    assert _to_draw(incoming) == [str(stored_file_id)]
