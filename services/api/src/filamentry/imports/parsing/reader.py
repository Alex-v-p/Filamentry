"""Entry point: read one stored file in a separate, limited process.

The child gets its own process group, a memory and CPU limit and a wall-clock timeout, and answers
with JSON only. Nothing it sends back is unpickled or executed.
"""

import contextlib
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

import filamentry
from filamentry.imports.parsing.isolation import hide_this_process
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused

PREVIEW_NAME = "preview.glb"
THUMBNAIL_NAME = "thumbnail.webp"

# Far more than a result with every text field at its cap needs.
_MAX_ANSWER_BYTES = 64 * 1024 * 1024


def read_file(
    path: Path, original_name: str, output_dir: Path, limits: ParseLimits | None = None
) -> ParsedFile:
    """Parses ``path`` in a killable child process and writes derived files to ``output_dir``.

    The contents decide the format; ``original_name`` is only a hint. Raises ``ParseRefused`` for
    a file that is unsafe, damaged beyond use, too large, too slow, or that crashes the reader.
    """
    limits = limits or ParseLimits()
    output_dir.mkdir(parents=True, exist_ok=True)

    # The reader writes aside, so a failed or repeated read never damages files already in use.
    with tempfile.TemporaryDirectory(dir=output_dir, prefix=".reading-") as working_dir:
        job = {
            "path": str(path.resolve()),
            "original_name": original_name,
            "output_dir": str(Path(working_dir).resolve()),
            "limits": limits.model_dump(),
        }
        parsed = _run_child(job, limits.timeout_s)
        _publish(Path(working_dir), output_dir)

    return parsed


def _publish(working_dir: Path, output_dir: Path) -> None:
    """Moves the derived files into place, each in one step."""
    for name in (PREVIEW_NAME, THUMBNAIL_NAME):
        made = working_dir / name

        # A link could point anywhere, and the app serves what stands here.
        if made.is_file() and not made.is_symlink():
            made.replace(output_dir / name)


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


def _run_child(job: Mapping[str, object], timeout_s: int) -> ParsedFile:
    # Before the reader exists, so it never sees a worker it could read.
    hide_this_process()

    with tempfile.TemporaryFile() as answer_file:
        process = subprocess.Popen(  # noqa: S603 - fixed command, the job travels on stdin
            _child_command(),
            stdin=subprocess.PIPE,
            stdout=answer_file,
            stderr=subprocess.DEVNULL,
            env=_child_environment(),
            start_new_session=True,
        )

        try:
            finished = _send_and_wait(process, json.dumps(job).encode(), timeout_s)
        finally:
            _kill_group(process)

        if not finished:
            raise ParseRefused(
                "took_too_long", "Reading this file took too long, so it was stopped."
            )

        if process.returncode == -signal.SIGXCPU:
            raise ParseRefused("took_too_long", "Reading this file took too long.")

        answer_file.seek(0)
        answer = answer_file.read(_MAX_ANSWER_BYTES)

    return _decode_answer(process.returncode, answer)


def _send_and_wait(process: subprocess.Popen[bytes], job: bytes, timeout_s: int) -> bool:
    """Whether the reader ended in time. It is not reaped yet, so its group id stays its own."""
    # A reader that died at once is judged by its exit code.
    if process.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(job)
            process.stdin.close()

    descriptor = os.pidfd_open(process.pid)

    try:
        ended, _, _ = select.select([descriptor], [], [], timeout_s)
    finally:
        os.close(descriptor)

    return bool(ended)


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    """Ends the reader and whatever it started, also after it has exited or crashed."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)

    process.wait()


def _decode_answer(return_code: int, answer: bytes) -> ParsedFile:
    crashed = ParseRefused("reader_crashed", "The file could not be read.")

    if return_code != 0:
        raise crashed

    try:
        message = json.loads(answer)

        if "refused" in message:
            raise ParseRefused(message["refused"]["code"], message["refused"]["message"])

        return ParsedFile.model_validate(message["result"])
    except ValueError, KeyError, TypeError:
        raise crashed from None
