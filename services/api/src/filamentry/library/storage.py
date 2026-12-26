"""Files on disk: originals by content hash, derived files in a separate, rebuildable tree."""

import hashlib
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from filamentry.core.errors import InvalidInputError, PayloadTooLargeError
from filamentry.core.settings import get_settings

CHUNK_BYTES = 1024 * 1024
INCOMING_PREFIX = ".incoming-"


@dataclass(frozen=True)
class StoredBytes:
    sha256: str
    size_bytes: int


def original_path(sha256: str) -> Path:
    if len(sha256) != 64 or not all(character in "0123456789abcdef" for character in sha256):
        raise ValueError("Not a SHA-256 hex digest.")

    return get_settings().originals_dir / sha256[:2] / sha256


def _sync_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)

    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def remove_abandoned_uploads(older_than_s: float = 24 * 3600) -> int:
    """Deletes half-written uploads that a killed process left behind."""
    limit = time.time() - older_than_s
    abandoned = [
        path
        for path in get_settings().originals_dir.glob(f"{INCOMING_PREFIX}*")
        if path.stat().st_mtime < limit
    ]

    for path in abandoned:
        path.unlink(missing_ok=True)

    return len(abandoned)


def store_original(
    stream: BinaryIO,
    max_bytes: int | None = None,
    *,
    before_placing: Callable[[str], None] | None = None,
) -> StoredBytes:
    """Copies the stream into the originals tree. Identical bytes are kept once.

    The copy goes to a temporary file first and is moved into place when complete, so a crash
    never leaves a half-written original under its final name. ``before_placing`` gets the hash
    before anything looks whether these bytes are there already.
    """
    limit = max_bytes or get_settings().max_upload_bytes
    root = get_settings().originals_dir
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0

    with tempfile.NamedTemporaryFile(dir=root, prefix=INCOMING_PREFIX, delete=False) as target:
        temporary = Path(target.name)

        try:
            while chunk := stream.read(CHUNK_BYTES):
                size += len(chunk)

                if size > limit:
                    raise PayloadTooLargeError(
                        f"The file is larger than the {limit // (1024 * 1024)} MB limit."
                    )

                digest.update(chunk)
                target.write(chunk)

            if size == 0:
                raise InvalidInputError("The file is empty.")

            target.flush()
            os.fsync(target.fileno())
            sha256 = digest.hexdigest()

            if before_placing is not None:
                before_placing(sha256)

            destination = original_path(sha256)

            if not destination.exists():
                destination.parent.mkdir(exist_ok=True)
                temporary.chmod(0o440)
                temporary.replace(destination)
                # Without this a power loss can undo the rename after the database committed.
                _sync_folder(destination.parent)
                _sync_folder(root)
        finally:
            temporary.unlink(missing_ok=True)

    return StoredBytes(sha256=sha256, size_bytes=size)


def derived_path(relative: str) -> Path:
    """The absolute path of a derived file; refuses a path that leaves the derived tree."""
    root = get_settings().derived_dir.resolve()
    path = (root / relative).resolve()

    if not path.is_relative_to(root):
        raise ValueError("Derived path leaves its folder.")

    return path
