import io
import os

import pytest

from filamentry.core.errors import InvalidInputError, PayloadTooLargeError
from filamentry.core.settings import get_settings
from filamentry.library import storage


def _stored_files() -> list[str]:
    return [path.name for path in get_settings().originals_dir.rglob("*") if path.is_file()]


def test_identical_bytes_are_kept_once() -> None:
    first = storage.store_original(io.BytesIO(b"same"))
    second = storage.store_original(io.BytesIO(b"same"))

    assert first == second
    assert storage.original_path(first.sha256).read_bytes() == b"same"
    assert _stored_files() == [first.sha256]


def test_a_refused_file_leaves_nothing_behind() -> None:
    with pytest.raises(PayloadTooLargeError):
        storage.store_original(io.BytesIO(b"12345"), max_bytes=4)
    with pytest.raises(InvalidInputError):
        storage.store_original(io.BytesIO(b""))

    assert _stored_files() == []


@pytest.mark.parametrize("digest", ["../../etc/passwd", "A" * 64, ""])
def test_only_a_digest_names_an_original(digest: str) -> None:
    with pytest.raises(ValueError, match="digest"):
        storage.original_path(digest)


def test_derived_paths_stay_in_their_folder() -> None:
    with pytest.raises(ValueError, match="leaves"):
        storage.derived_path("../originals/x")


def test_only_old_unfinished_uploads_are_removed() -> None:
    stored = storage.store_original(io.BytesIO(b"kept"))
    originals = get_settings().originals_dir
    (originals / ".incoming-old").touch()
    (originals / ".incoming-new").touch()
    os.utime(originals / ".incoming-old", (0, 0))

    assert storage.remove_abandoned_uploads() == 1
    assert sorted(_stored_files()) == sorted([".incoming-new", stored.sha256])
