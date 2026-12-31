import tempfile
from collections.abc import Callable, Mapping
from datetime import timedelta
from importlib import import_module
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from filamentry.activity.contracts import OWNER
from filamentry.core import disk
from filamentry.core.clock import utc_now
from filamentry.core.database import get_engine
from filamentry.imports import pipeline, receiving
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.parsing import photos, reader
from filamentry.imports.parsing.types import ParseLimits
from filamentry.library import service as library
from filamentry.library.contracts import DerivativeKind, FileRole, NewModel, NewModelFile
from filamentry.library.models import ModelFile
from filamentry.storage.jobs import make_previews_again
from tests.parsing_samples import picture
from tests.test_imports_support import Importer, fake_reader, importer, library_notes

__all__ = ["fake_reader", "importer", "library_notes"]

BROKEN_HEIC = b"\x00\x00\x00\x14ftypheic\x00\x00\x00\x00mif1"


def test_no_decoder_means_no_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> None:
        raise ImportError(name)

    monkeypatch.setattr(photos, "import_module", missing)
    original = tmp_path / "photo.heic"
    original.write_bytes(BROKEN_HEIC)
    target = tmp_path / "preview.jpg"

    assert not photos.save_small_copy(original, target)
    assert original.read_bytes() == BROKEN_HEIC
    assert not target.exists()


def test_broken_heic_leaves_the_reader_available_for_the_next_photo(tmp_path: Path) -> None:
    original = tmp_path / "photo.heic"
    original.write_bytes(BROKEN_HEIC)
    output = tmp_path / "out"

    assert reader.draw_photo(original, output) is None
    assert original.read_bytes() == BROKEN_HEIC
    assert list(output.iterdir()) == []

    good = tmp_path / "good.png"
    good.write_bytes(picture())

    assert reader.draw_photo(good, output) == reader.THUMBNAIL_NAME


def test_heic_is_bounded_and_drawn_as_jpeg_without_metadata(tmp_path: Path) -> None:
    original = tmp_path / "photo.heic"
    before = _heic()
    original.write_bytes(before)
    output = tmp_path / "out"

    assert reader.draw_photo(original, output, ParseLimits(max_file_bytes=len(before) - 1)) is None
    assert reader.draw_photo(original, output, max_pixels=100) is None
    assert reader.draw_photo(original, output, longest_side=160) == reader.JPEG_THUMBNAIL_NAME

    with Image.open(output / reader.JPEG_THUMBNAIL_NAME) as preview:
        assert preview.format == "JPEG"
        assert preview.size == (160, 80)
        assert not preview.getexif()
        assert "xmp" not in preview.info

    assert original.read_bytes() == before


def _heic() -> bytes:
    encoder = import_module("pillow_heif")
    source = Image.new("RGB", (640, 320), "red")
    exif = source.getexif()
    exif[0x8825] = {1: "N"}
    exif[0x010E] = "Synthetic location"
    original = BytesIO()
    encoder.from_pillow(source).save(original, exif=exif.tobytes())
    return original.getvalue()


def test_http_preview_waits_only_briefly_for_a_slot_and_uses_a_short_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "photo.heic"
    path.write_bytes(BROKEN_HEIC)
    timeouts: list[int] = []
    slot_waits: list[float | None] = []

    class Slots(BoundedSemaphore):
        def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
            slot_waits.append(timeout)
            return super().acquire(blocking=False)

    def run_child(
        job: Mapping[str, object], timeout_s: int, while_waiting: Callable[[], None]
    ) -> bool:
        timeouts.append(timeout_s)
        return False

    slots = Slots(1)
    monkeypatch.setattr(reader, "_HTTP_PHOTOS", slots)
    monkeypatch.setattr(reader, "_run_child", run_child)

    with slots:
        assert reader.photo_preview(path, longest_side=480, max_pixels=100, max_bytes=100) is None
        assert timeouts == []

    assert reader.photo_preview(path, longest_side=480, max_pixels=100, max_bytes=100) is None
    assert slot_waits[-2:] == [0.1, 0.1]
    assert timeouts == [5]


def test_http_preview_can_retry_after_the_temporary_disk_has_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = tmp_path / "original.png"
    photo.write_bytes(picture())
    temporary_root = tmp_path / "temporary"
    temporary_root.mkdir()
    free = 900 * disk.MB
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(temporary_root))

    def free_in(path: Path) -> int:
        return free if path == temporary_root else 2 * disk.GB

    monkeypatch.setattr(disk, "free_in", free_in)

    result = reader.photo_preview(photo, longest_side=480, max_pixels=10_000, max_bytes=10_000)
    assert result is None
    assert list(temporary_root.iterdir()) == []

    free = 2 * disk.GB
    result = reader.photo_preview(photo, longest_side=480, max_pixels=10_000, max_bytes=10_000)
    assert result is not None
    assert result[1] == "image/webp"


def _attach_photo(session: Session, stored_id: UUID) -> UUID:
    model = library.create_model(session, OWNER, NewModel(name="Clip"))
    return library.attach_file(
        session,
        OWNER,
        NewModelFile(
            model_id=model.model_id,
            revision_id=None,
            stored_file_id=stored_id,
            display_name="clip.jpg",
            role=FileRole.IMAGE,
        ),
    )


@pytest.mark.postgres
def test_import_without_preview_space_can_be_rebuilt_after_the_disk_recovers(
    importer: Importer, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(disk, "free_in", lambda _: 900 * disk.MB)
    stream = BytesIO(_heic())
    with session_factory.begin() as session:
        uploaded = receiving.receive(
            session, stream, receiving.look_at(stream, "clip.heic"), uuid4(), None
        )

    importer.run()
    record = importer.record(uploaded.id)
    stored_id = record.stored_file_id

    with session_factory.begin() as session:
        assert record.status == ImportStatus.READY
        assert library.get_derivative(session, stored_id, DerivativeKind.THUMBNAIL) is None
        assert library.get_derivative(session, stored_id, DerivativeKind.NO_THUMBNAIL) is None
        reference = session.get_one(ModelFile, _attach_photo(session, stored_id))
        reference.created_at = utc_now() - timedelta(hours=2)

    monkeypatch.setattr(disk, "free_in", lambda _: 2 * disk.GB)
    make_previews_again(session_factory)
    importer.run()

    with session_factory() as session:
        derivative = library.get_derivative(session, stored_id, DerivativeKind.THUMBNAIL)
        assert derivative is not None
        assert derivative.media_type == "image/jpeg"


@pytest.mark.postgres
def test_clearing_a_heic_thumbnail_rebuilds_it_and_http_releases_the_connection(
    client: TestClient,
    importer: Importer,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = _heic()
    with session_factory.begin() as session:
        stored = library.store_file(session, BytesIO(original))
        reference_id = _attach_photo(session, stored.id)
        pipeline.queue_pictures(session, stored.id, "clip.jpg")

    importer.run()
    thumbnail_url = f"/api/v1/library/files/{stored.id}/thumbnail"
    first = client.get(thumbnail_url)
    assert (first.status_code, first.headers.get("content-type")) == (200, "image/jpeg")

    cleared = client.post("/api/v1/storage/previews/clear")
    assert cleared.status_code == 200
    assert client.get(thumbnail_url).status_code == 404
    importer.run()
    assert client.get(thumbnail_url).content == first.content

    pool = get_engine().pool
    assert isinstance(pool, QueuePool)
    real_child = reader._run_child

    def run_child(
        job: Mapping[str, object], timeout_s: int, while_waiting: Callable[[], None]
    ) -> object:
        assert pool.checkedout() == 0
        return real_child(job, timeout_s, while_waiting)

    monkeypatch.setattr(reader, "_run_child", run_child)
    preview = client.get(f"/api/v1/library/files/{reference_id}/picture")
    assert (preview.status_code, preview.headers.get("content-type")) == (200, "image/jpeg")
    assert client.get(f"/api/v1/library/files/{reference_id}/download").content == original
