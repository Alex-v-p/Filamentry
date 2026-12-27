"""The full version of a preview: made on demand, once, by a job of the parsing lane."""

import json
import struct
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.responses import Response
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.errors import NotFoundError
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, run_next_job
from filamentry.core.settings import get_settings
from filamentry.imports import full_preview, jobs
from filamentry.imports.contracts import PreviewVersion
from filamentry.imports.full_preview import FULL_PREVIEW_JOB
from filamentry.imports.models import ImportRecord
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParseRefused
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind
from filamentry.library.downloads import derived_file
from filamentry.library.models import Derivative
from tests import parsing_samples as samples
from tests.test_imports_support import FakeReader, Importer

pytestmark = pytest.mark.postgres

_TRIANGLES = 40


@pytest.fixture
def stored(session_factory: sessionmaker[Session], tmp_path: Path) -> UUID:
    """An STL read by the real reader, whose light preview is then called simplified."""
    source = samples.binary_stl(tmp_path / "bracket.stl", triangles=_TRIANGLES)
    record_id = Importer(session_factory, FakeReader()).add(
        {"bracket.stl": (source.read_bytes(), None)}
    )[0]

    with session_factory() as session, session.begin():
        stored_file_id = session.get_one(ImportRecord, record_id).stored_file_id
        light = library.get_derivative(session, stored_file_id, DerivativeKind.PREVIEW_MESH)
        assert light is not None
        library.record_derivative(
            session,
            stored_file_id,
            DerivativeKind.PREVIEW_MESH,
            light.path,
            light.media_type,
            {"simplified": True},
        )

    return stored_file_id


def _ask(factory: sessionmaker[Session], stored_file_id: UUID, version: PreviewVersion) -> Response:
    """As the route does it, in one transaction."""
    with factory() as session, session.begin():
        chosen = full_preview.kind_to_serve(session, stored_file_id, version)

        if isinstance(chosen, Response):
            return chosen

        with full_preview.telling_since(session, stored_file_id):
            return derived_file(session, stored_file_id, chosen, None)


def _jobs(factory: sessionmaker[Session]) -> list[Job]:
    with factory() as session:
        return list(session.scalars(select(Job).where(Job.kind == FULL_PREVIEW_JOB)))


def _work(factory: sessionmaker[Session]) -> None:
    registry = JobRegistry()
    jobs.register(registry)

    while run_next_job(factory, registry, Lane.PARSING):
        pass


def _body(response: Response) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(bytes(response.body))

    return document


def _served_triangles(response: Response) -> int:
    data = Path(response.path).read_bytes()  # type: ignore[attr-defined]
    document = json.loads(data[20 : 20 + struct.unpack_from("<I", data, 12)[0]])
    (mesh,) = document["meshes"]

    return int(document["accessors"][mesh["primitives"][0]["indices"]]["count"]) // 3


def test_the_first_request_queues_one_job_and_says_since_when(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    first = _ask(session_factory, stored, PreviewVersion.FULL)
    second = _ask(session_factory, stored, PreviewVersion.FULL)

    (job,) = _jobs(session_factory)
    assert first.status_code == second.status_code == 404
    assert _body(first)["code"] == "preview_not_ready"
    since = datetime.fromisoformat(_body(second)["context"]["since"])
    assert since == job.created_at


def test_a_running_job_is_not_queued_again(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    _ask(session_factory, stored, PreviewVersion.FULL)

    with session_factory() as session, session.begin():
        session.scalars(
            select(Job).where(Job.kind == FULL_PREVIEW_JOB)
        ).one().status = JobStatus.RUNNING

    _ask(session_factory, stored, PreviewVersion.FULL)

    assert len(_jobs(session_factory)) == 1


def test_the_job_makes_every_triangle_and_leaves_the_light_version(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    light_before = _served_triangles(_ask(session_factory, stored, PreviewVersion.LIGHT))
    _ask(session_factory, stored, PreviewVersion.FULL)

    _work(session_factory)

    full = _ask(session_factory, stored, PreviewVersion.FULL)
    assert full.status_code == 200
    assert _served_triangles(full) == _TRIANGLES
    assert _served_triangles(_ask(session_factory, stored, PreviewVersion.LIGHT)) == light_before

    with session_factory() as session:
        facts = full_preview.preview_facts(session, stored)

    assert facts.full is not None and facts.full.triangles == _TRIANGLES
    assert facts.full.size_bytes == Path(full.path).stat().st_size  # type: ignore[attr-defined]


def test_before_the_job_only_the_number_of_full_triangles_is_known(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    with session_factory() as session:
        facts = full_preview.preview_facts(session, stored)

    assert facts.full == full_preview.MeshFacts(_TRIANGLES, None)
    assert facts.light is not None and facts.light.size_bytes
    assert facts.hole_count is not None


def test_a_full_file_that_is_gone_is_made_again(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    _ask(session_factory, stored, PreviewVersion.FULL)
    _work(session_factory)

    with session_factory() as session:
        full = library.get_derivative(session, stored, DerivativeKind.PREVIEW_FULL)
        assert full is not None
        (get_settings().derived_dir / full.path).unlink()

    assert _ask(session_factory, stored, PreviewVersion.FULL).status_code == 404
    _work(session_factory)

    assert _ask(session_factory, stored, PreviewVersion.FULL).status_code == 200


@pytest.mark.parametrize("damage", [b"not a model", b""])
def test_an_original_that_cannot_be_read_ends_as_failed(
    damage: bytes, session_factory: sessionmaker[Session], stored: UUID
) -> None:
    with session_factory() as session:
        original = library.stored_file_path(session, stored)

    original.chmod(0o600)
    original.write_bytes(damage)
    _ask(session_factory, stored, PreviewVersion.FULL)

    _work(session_factory)

    with pytest.raises(NotFoundError) as refused:
        _ask(session_factory, stored, PreviewVersion.FULL)

    assert refused.value.code == "preview_failed"
    assert refused.value.context["since"]
    assert len(_jobs(session_factory)) == 1


def _fail_with(code: str, factory: sessionmaker[Session], stored_file_id: UUID) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise ParseRefused(code, "Synthetic refusal.")

    _ask(factory, stored_file_id, PreviewVersion.FULL)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reader, "read_file", refuse)

        # The second attempt waits a while; here it is due at once.
        for _ in range(full_preview.MAX_ATTEMPTS):
            with factory() as session, session.begin():
                session.execute(
                    update(Job)
                    .where(Job.kind == FULL_PREVIEW_JOB, Job.status == JobStatus.QUEUED)
                    .values(run_after=Job.created_at)
                )

            _work(factory)


def _move_back(
    factory: sessionmaker[Session], stored_file_id: UUID, kind: DerivativeKind, by: timedelta
) -> None:
    with factory() as session, session.begin():
        derivative = library.get_derivative(session, stored_file_id, kind)
        assert derivative is not None
        derivative.updated_at -= by


@pytest.mark.parametrize(
    ("code", "is_tried_again"), [("reader_crashed", True), ("damaged_mesh", False)]
)
def test_only_a_failure_that_may_pass_is_tried_again_after_a_while(
    code: str, is_tried_again: bool, session_factory: sessionmaker[Session], stored: UUID
) -> None:
    _fail_with(code, session_factory, stored)

    with pytest.raises(NotFoundError) as refused:
        _ask(session_factory, stored, PreviewVersion.FULL)

    assert refused.value.code == "preview_failed"

    # Both, so that the light version stays the older one.
    for kind in (DerivativeKind.PREVIEW_FULL, DerivativeKind.PREVIEW_MESH):
        _move_back(session_factory, stored, kind, full_preview.RETRY_AFTER)

    if not is_tried_again:
        with pytest.raises(NotFoundError):
            _ask(session_factory, stored, PreviewVersion.FULL)

        return

    assert _body(_ask(session_factory, stored, PreviewVersion.FULL))["code"] == "preview_not_ready"
    _work(session_factory)
    assert _ask(session_factory, stored, PreviewVersion.FULL).status_code == 200


def test_reading_the_file_again_clears_a_failure(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    _fail_with("damaged_mesh", session_factory, stored)
    # The light version is then the newer one, as after another read.
    _move_back(session_factory, stored, DerivativeKind.PREVIEW_FULL, timedelta(minutes=30))

    assert _ask(session_factory, stored, PreviewVersion.FULL).status_code == 404
    _work(session_factory)

    assert _ask(session_factory, stored, PreviewVersion.FULL).status_code == 200


def test_a_light_version_with_every_triangle_is_the_full_one(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    source = samples.binary_stl(tmp_path / "small.stl", triangles=8)
    importer = Importer(session_factory, FakeReader())
    record_id = importer.add({"small.stl": (source.read_bytes(), None)})[0]
    stored_file_id = importer.record(record_id).stored_file_id

    full = _ask(session_factory, stored_file_id, PreviewVersion.FULL)

    assert full.status_code == 200
    assert _jobs(session_factory) == []

    with session_factory() as session:
        facts = full_preview.preview_facts(session, stored_file_id)

    assert facts.full == facts.light


def test_a_preview_still_being_made_says_since_when_it_is_waited_for(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    with session_factory() as session, session.begin():
        session.execute(delete(Derivative).where(Derivative.kind == DerivativeKind.PREVIEW_MESH))

    with pytest.raises(NotFoundError) as refused:
        _ask(session_factory, stored, PreviewVersion.LIGHT)

    with session_factory() as session:
        record = session.scalars(select(ImportRecord)).one()
        read_job = session.get_one(Job, record.job_id)

    assert refused.value.code == "preview_not_ready"
    assert datetime.fromisoformat(refused.value.context["since"]) == read_job.created_at


# --- The route ------------------------------------------------------------------------------------


def test_the_route_has_the_full_version_made_and_then_sends_it(
    client: TestClient, session_factory: sessionmaker[Session], stored: UUID
) -> None:
    url = f"/api/v1/library/files/{stored}/preview"
    light = client.get(url)
    assert light.status_code == 200
    assert _jobs(session_factory) == []

    waiting = client.get(url, params={"version": "full"})
    # The refusal keeps the job that it queued.
    (job,) = _jobs(session_factory)
    assert (waiting.status_code, waiting.json()["code"]) == (404, "preview_not_ready")
    assert datetime.fromisoformat(waiting.json()["context"]["since"]) == job.created_at

    _work(session_factory)
    full = client.get(url, params={"version": "full"})
    assert (full.status_code, full.headers["content-type"]) == (200, "model/gltf-binary")
    assert full.headers["etag"] != light.headers["etag"]
    again = client.get(
        url, params={"version": "full"}, headers={"If-None-Match": full.headers["etag"]}
    )
    assert again.status_code == 304


def test_the_route_says_since_when_the_light_version_is_waited_for(
    client: TestClient, session_factory: sessionmaker[Session], stored: UUID
) -> None:
    with session_factory() as session, session.begin():
        session.execute(delete(Derivative).where(Derivative.kind == DerivativeKind.PREVIEW_MESH))

    waiting = client.get(f"/api/v1/library/files/{stored}/preview")

    assert (waiting.status_code, waiting.json()["code"]) == (404, "preview_not_ready")
    assert waiting.json()["context"]["since"]


def test_a_file_that_is_gone_by_then_ends_the_job_without_a_word(
    session_factory: sessionmaker[Session], stored: UUID
) -> None:
    _ask(session_factory, stored, PreviewVersion.FULL)

    with session_factory() as session, session.begin():
        job = session.scalars(select(Job).where(Job.kind == FULL_PREVIEW_JOB)).one()
        job.payload = {**job.payload, "stored_file_id": str(UUID(int=1))}

    _work(session_factory)

    (job,) = _jobs(session_factory)
    assert job.status == JobStatus.SUCCEEDED
