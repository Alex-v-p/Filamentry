"""Entry point: read one stored file in a separate, limited process.

The child gets its own process group, a memory and CPU limit and a wall-clock timeout, and answers
with JSON only. Nothing it sends back is unpickled or executed.
"""

import contextlib
import functools
import json
import logging
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from threading import BoundedSemaphore

import filamentry
from filamentry.core import disk
from filamentry.core.heic import HEIC_HEADER_BYTES, is_heic
from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.parsing import isolation
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused

logger = logging.getLogger(__name__)

PREVIEW_NAME = "preview.glb"
THUMBNAIL_NAME = "thumbnail.webp"
JPEG_THUMBNAIL_NAME = "thumbnail.jpg"

_HTTP_PHOTOS = BoundedSemaphore(2)
_HTTP_SLOT_WAIT_S = 0.1
_HTTP_PHOTO_TIMEOUT_S = 5

# Far more than a result with every text field at its cap needs.
_MAX_ANSWER_BYTES = 64 * 1024 * 1024
_WORKING_PREFIX = ".reading-"
# On top of the longest read: ending the reader and publishing its files.
_ABANDONED_MARGIN_S = 120

# How soon a read notices that the worker stops. Compose allows 30 s for the whole stop.
_WAIT_STEP_S = 0.5

COMPARE_TIMEOUT_S = 60


def read_file(
    path: Path,
    original_name: str,
    output_dir: Path,
    limits: ParseLimits | None = None,
    *,
    while_waiting: Callable[[], None] = lambda: None,
) -> ParsedFile:
    """Parses ``path`` in a killable child process and writes derived files to ``output_dir``.

    The contents decide the format; ``original_name`` is only a hint. Raises ``ParseRefused`` for
    a file that is unsafe, damaged beyond use, too large, too slow, or that crashes the reader.
    ``while_waiting`` is called all the time; when it raises, the reader is ended.
    """
    limits = limits or ParseLimits()
    # The reader writes aside, so a failed or repeated read never damages files already in use.
    with working_folder(output_dir) as working_dir:
        job = {
            "path": str(path.resolve()),
            "original_name": original_name,
            "output_dir": str(working_dir.resolve()),
            "limits": limits.model_dump(),
        }
        parsed = _parsed(_run_child(job, limits.timeout_s, while_waiting))
        published = publish(working_dir, output_dir)

    # The answer comes from the reader of an untrusted file, so it cannot name other files.
    return parsed.model_copy(
        update={
            "preview_file": PREVIEW_NAME if PREVIEW_NAME in published else None,
            "thumbnail_file": THUMBNAIL_NAME if THUMBNAIL_NAME in published else None,
        }
    )


def draw_photo(
    path: Path,
    output_dir: Path,
    limits: ParseLimits | None = None,
    *,
    while_waiting: Callable[[], None] = lambda: None,
    longest_side: int | None = None,
    max_pixels: int | None = None,
) -> str | None:
    """Make a thumbnail in the limited reader and return its file name if published."""
    disk.require_space(disk.SpaceFor.PREVIEWS)
    limits = limits or ParseLimits()
    with path.open("rb") as source:
        heic = is_heic(source.read(HEIC_HEADER_BYTES))

    name = JPEG_THUMBNAIL_NAME if heic else THUMBNAIL_NAME
    with working_folder(output_dir) as working_dir:
        job = {
            "kind": "picture",
            "path": str(path.resolve()),
            "target": str(working_dir.resolve() / name),
            "limits": limits.model_dump(),
            "longest_side": longest_side,
            "max_pixels": max_pixels,
        }
        if _run_child(job, limits.timeout_s, while_waiting) is not True:
            return None

        return name if name in publish(working_dir, output_dir, (name,)) else None


def photo_preview(
    path: Path, *, longest_side: int, max_pixels: int, max_bytes: int
) -> tuple[bytes, str] | None:
    """Draw a fresh preview for a photo URL within a short request budget."""
    if not _HTTP_PHOTOS.acquire(timeout=_HTTP_SLOT_WAIT_S):
        return None

    try:
        limits = ParseLimits(max_file_bytes=max_bytes, timeout_s=_HTTP_PHOTO_TIMEOUT_S)
        temporary_root = Path(tempfile.gettempdir())

        if disk.free_in(temporary_root) < disk.LEAST_FREE_BYTES[disk.SpaceFor.PREVIEWS]:
            return None

        with tempfile.TemporaryDirectory(dir=temporary_root) as working_dir:
            folder = Path(working_dir)
            name = draw_photo(
                path, folder, limits, longest_side=longest_side, max_pixels=max_pixels
            )

            if name is not None:
                media_type = "image/jpeg" if name == JPEG_THUMBNAIL_NAME else "image/webp"
                return (folder / name).read_bytes(), media_type
    except OSError, ParseRefused, disk.DiskFullError:
        return None
    finally:
        _HTTP_PHOTOS.release()

    return None


def compare_shapes(
    shape: tuple[Path, str],
    others: Sequence[tuple[Path, str]],
    limits: ParseLimits | None = None,
    *,
    timeout_s: int = COMPARE_TIMEOUT_S,
    while_waiting: Callable[[], None] = lambda: None,
) -> list[ShapeMatch]:
    """How a shape compares with others, each a file and the fingerprint of the object in it.

    A comparison that fails, takes too long or needs too much is "not compared", never the same.
    """
    limits = (limits or ParseLimits()).model_copy(update={"timeout_s": timeout_s})
    path, fingerprint = shape
    job = {
        "kind": "compare",
        "path": str(path.resolve()),
        "fingerprint": fingerprint,
        "others": [{"path": str(one.resolve()), "fingerprint": other} for one, other in others],
        "limits": limits.model_dump(),
    }

    try:
        answer = _run_child(job, timeout_s, while_waiting)
    except ParseRefused:
        return [ShapeMatch.NOT_COMPARED] * len(others)

    if not isinstance(answer, list) or len(answer) != len(others):
        return [ShapeMatch.NOT_COMPARED] * len(others)

    known = {match.value for match in ShapeMatch}

    return [ShapeMatch(one) if one in known else ShapeMatch.NOT_COMPARED for one in answer]


@contextlib.contextmanager
def working_folder(output_dir: Path) -> Iterator[Path]:
    """Keep unfinished output beside its destination so publishing can use a rename."""
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_dir, prefix=_WORKING_PREFIX) as working_dir:
        yield Path(working_dir)


def publish(
    working_dir: Path,
    output_dir: Path,
    names: Sequence[str] = (PREVIEW_NAME, THUMBNAIL_NAME),
) -> set[str]:
    """Moves the derived files into place, each in one step, and says which there were."""
    published = set()

    for name in names:
        made = working_dir / name

        # A link could point anywhere, and the app serves what stands here.
        if made.is_file() and not made.is_symlink():
            made.replace(output_dir / name)
            published.add(name)

    return published


def remove_abandoned_folders(imports_dir: Path) -> None:
    """Working folders that a killed worker left behind.

    Their age decides: a job renews its lease while it reads, so a lease says nothing about how
    long a read takes.
    """
    oldest_in_use = time.time() - ParseLimits().timeout_s - _ABANDONED_MARGIN_S

    for folder in imports_dir.glob(f"*/{_WORKING_PREFIX}*"):
        with contextlib.suppress(FileNotFoundError):
            if folder.stat().st_mtime < oldest_in_use:
                shutil.rmtree(folder)


@functools.cache
def _warn_once_without_sandbox() -> None:
    if not isolation.landlock_is_available():
        logger.warning(
            "Landlock is not available on this host, so the file reader can read the "
            "environment of other processes of its user, such as the health check."
        )


def _child_command() -> list[str]:
    # -P keeps the working directory off the import path.
    return [sys.executable, "-P", "-m", "filamentry.imports.parsing.child"]


def _child_environment() -> dict[str, str]:
    """A minimal environment: the reader of untrusted files gets no settings or secrets."""
    return {
        "PYTHONPATH": str(Path(filamentry.__file__).resolve().parents[1]),
        "LANG": "C.UTF-8",
        # Thread pools and malloc arenas reserve address space that would count against the limit.
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MALLOC_ARENA_MAX": "2",
    }


def _run_child(
    job: Mapping[str, object], timeout_s: int, while_waiting: Callable[[], None]
) -> object:
    # Before the reader exists, so it never sees a worker it could read.
    isolation.hide_this_process()
    _warn_once_without_sandbox()

    answer = bytearray()
    with subprocess.Popen(  # noqa: S603 - fixed command, the job travels on stdin
        _child_command(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_child_environment(),
        start_new_session=True,
    ) as process:
        try:
            finished = _send_and_wait(
                process, json.dumps(job).encode(), timeout_s, while_waiting, answer=answer
            )
        finally:
            _kill_group(process)

        if not finished:
            raise ParseRefused(
                "took_too_long", "Reading this file took too long, so it was stopped."
            )

        if process.returncode == -signal.SIGXCPU:
            raise ParseRefused("took_too_long", "Reading this file took too long.")

    return _decode_answer(process.returncode, answer)


def _send_and_wait(
    process: subprocess.Popen[bytes],
    job: bytes,
    timeout_s: int,
    while_waiting: Callable[[], None],
    *,
    answer: bytearray | None = None,
) -> bool:
    """Wait for the reader, draining a bounded answer when stdout is piped."""
    # A reader that died at once is judged by its exit code.
    if process.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(job)
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()

    descriptor = os.pidfd_open(process.pid)
    deadline = time.monotonic() + timeout_s
    next_check = time.monotonic() + _WAIT_STEP_S
    watching = [descriptor]
    stdout = None
    if answer is not None and process.stdout is not None:
        stdout = process.stdout.fileno()
        os.set_blocking(stdout, False)
        watching.append(stdout)

    try:
        while (now := time.monotonic()) < deadline:
            ready, _, _ = select.select(watching, [], [], max(0, min(deadline, next_check) - now))
            ended = descriptor in ready
            if (
                answer is not None
                and stdout is not None
                and (stdout in ready or (ended and stdout in watching))
            ):
                # Once the reader ends, drain what is already in the pipe without waiting for
                # descendants that may still have it open. The caller kills the group next.
                while True:
                    remaining = _MAX_ANSWER_BYTES - len(answer)
                    try:
                        chunk = os.read(stdout, min(64 * 1024, remaining + 1))
                    except BlockingIOError:
                        break

                    if not chunk:
                        watching.remove(stdout)
                        break
                    if len(chunk) > remaining:
                        raise ParseRefused(
                            "reader_answer_too_large",
                            "This file describes more information than the reader can return.",
                        )

                    answer.extend(chunk)
                    if not ended:
                        break

            # Keep the child unreaped until its process group has been ended.
            if ended:
                return True

            if time.monotonic() >= next_check:
                while_waiting()
                next_check = time.monotonic() + _WAIT_STEP_S
    finally:
        os.close(descriptor)

    return False


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    """Ends the reader and whatever it started, also after it has exited or crashed."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)

    process.wait()


def _crashed() -> ParseRefused:
    return ParseRefused("reader_crashed", "The file could not be read.")


def _parsed(answer: object) -> ParsedFile:
    try:
        return ParsedFile.model_validate(answer)
    except ValueError:
        raise _crashed() from None


def _decode_answer(return_code: int, answer: bytes | bytearray) -> object:
    crashed = _crashed()

    if return_code != 0:
        raise crashed

    try:
        message = json.loads(answer)

        if "refused" in message:
            raise ParseRefused(message["refused"]["code"], message["refused"]["message"])

        result: object = message["result"]

        return result
    except ValueError, KeyError, TypeError:
        raise crashed from None
