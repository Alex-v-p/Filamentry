"""Pictures of alerts and trials are no cache: they have their own folder, older ones too."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from filamentry.ai import frames
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings

PICTURE = b"\xff\xd8\xff synthetic"


def _write(root: Path, relative: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PICTURE)

    return path


def test_a_new_picture_is_not_in_the_cache() -> None:
    relative = frames.save(frames.EVIDENCE_FOLDER, new_id(), "image/jpeg", PICTURE)

    assert (get_settings().pictures_dir / relative).read_bytes() == PICTURE
    assert list(get_settings().cache_dir.iterdir()) == []


def test_an_older_picture_stays_readable_and_moves_with_its_time() -> None:
    relative = "ai/trials/one/picture.jpg"
    earlier = _write(get_settings().cache_dir, relative)
    os.utime(earlier, (1_000_000, 1_000_000))
    assert frames.path_of(relative).read_bytes() == PICTURE

    frames.move_out_of_cache()
    frames.move_out_of_cache()

    moved = get_settings().pictures_dir / relative
    assert not earlier.exists()
    assert frames.path_of(relative) == moved
    assert moved.read_bytes() == PICTURE
    assert moved.stat().st_mtime == 1_000_000


def test_a_move_that_broke_off_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    earlier = _write(get_settings().cache_dir, "ai/evidence/a.jpg")

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as broken:
        broken.setattr("filamentry.ai.frames.shutil.copy2", full)
        frames.move_out_of_cache()

    assert frames.path_of("ai/evidence/a.jpg") == earlier

    frames.move_out_of_cache()
    assert frames.path_of("ai/evidence/a.jpg").read_bytes() == PICTURE
    assert not earlier.exists()


def test_a_picture_can_be_deleted_before_it_moved() -> None:
    earlier = _write(get_settings().cache_dir, "ai/evidence/a.jpg")

    frames.delete("ai/evidence/a.jpg")

    assert not earlier.exists()


def test_old_pictures_are_found_in_their_new_folder() -> None:
    path = _write(get_settings().pictures_dir, "ai/evidence/a.jpg")
    os.utime(path, (1_000_000, 1_000_000))

    found = frames.stored_before(frames.EVIDENCE_FOLDER, datetime.now(UTC) - timedelta(days=1))

    assert found == ["ai/evidence/a.jpg"]
