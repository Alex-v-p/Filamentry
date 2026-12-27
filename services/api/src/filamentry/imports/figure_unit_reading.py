"""Reads the shape of an STL in the unit that the owner gave, in the limited reader process.

The numbers of the file stay the same, so all that was read before still counts. Only the shape is
worked out again, because that is compared in mm. With it go the exact comparisons with known
shapes of the new size: two programs never write the same corners in the same way.

STOPGAP: ``reader.py`` can start only one kind of reader process. Once its ``_run_child`` takes the
command as an argument, ``_answer_of_reader`` goes.
"""

import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ValidationError

from filamentry.imports.contracts_adding import ShapeMatch
from filamentry.imports.parsing import child, isolation, reader
from filamentry.imports.parsing.types import ParseLimits, ParseRefused


class KnownShape(BaseModel):
    path: Path
    fingerprint: str


class UnitJob(BaseModel):
    path: Path
    unit: str
    others: tuple[KnownShape, ...]
    limits: ParseLimits


class ShapeInUnit(BaseModel):
    """The one shape of an STL. ``matches``: how it compares with each of the others."""

    fingerprint: str
    matches: tuple[ShapeMatch, ...]


def read_in_unit(
    path: Path,
    unit: str,
    others: Sequence[KnownShape],
    limits: ParseLimits,
    *,
    while_waiting: Callable[[], None] = lambda: None,
) -> ShapeInUnit:
    """Raises ``ParseRefused`` as ``reader.read_file`` does."""
    job = UnitJob(path=path.resolve(), unit=unit, others=tuple(others), limits=limits)
    answer = _answer_of_reader(job, while_waiting)

    try:
        found = ShapeInUnit.model_validate(answer)
    except ValidationError:
        raise ParseRefused("reader_crashed", "The file could not be read.") from None

    if len(found.matches) != len(others):
        raise ParseRefused("reader_crashed", "The file could not be read.")

    return found


def _answer_of_reader(job: UnitJob, while_waiting: Callable[[], None]) -> object:
    # As in ``reader._run_child``: the same limits, and nothing of the worker to read.
    isolation.hide_this_process()
    reader._warn_once_without_sandbox()

    with tempfile.TemporaryFile() as answer_file:
        process = subprocess.Popen(  # noqa: S603 - fixed command, the job travels on stdin
            [sys.executable, "-P", "-m", __name__],
            stdin=subprocess.PIPE,
            stdout=answer_file,
            stderr=subprocess.DEVNULL,
            env=reader._child_environment(),
            start_new_session=True,
        )

        try:
            finished = reader._send_and_wait(
                process, job.model_dump_json().encode(), job.limits.timeout_s, while_waiting
            )
        finally:
            reader._kill_group(process)

        if not finished:
            raise ParseRefused("took_too_long", "Reading this file took too long.")

        answer_file.seek(0)

        return reader._decode_answer(process.returncode, answer_file.read(reader._MAX_ANSWER_BYTES))


# --- In the reader process ------------------------------------------------------------------------


def _read(job: UnitJob) -> ShapeInUnit:
    # Imported here so that numpy loads under the memory limit.
    from filamentry.imports.parsing import shape_compare
    from filamentry.imports.parsing.fingerprint import mm_per_unit
    from filamentry.imports.parsing.geometry import measure_groups
    from filamentry.imports.parsing.scene import TooComplex

    try:
        instances, _ = shape_compare._instances(job.path, job.limits)
    except TooComplex:
        raise ParseRefused("too_complex", "This shape is too detailed to read.") from None

    [shape] = measure_groups(instances, job.unit).values()
    matches = [ShapeMatch.NOT_COMPARED] * len(job.others)

    if job.others and shape.triangle_count <= shape_compare.MAX_TRIANGLES:
        solid = shape_compare.solid_of(instances, mm_per_unit(job.unit))
        matches = [
            shape_compare.compare(
                solid, shape_compare.load_shape(one.path, one.fingerprint, job.limits)
            )
            for one in job.others
        ]

    return ShapeInUnit(fingerprint=shape.fingerprint, matches=tuple(matches))


def _main() -> None:
    isolation.restrict_this_process()
    job = UnitJob.model_validate_json(sys.stdin.read())
    child.apply_limits(job.limits)

    try:
        answer: dict[str, object] = {"result": _read(job).model_dump(mode="json")}
    except ParseRefused as refused:
        answer = {"refused": {"code": refused.code, "message": refused.message}}
    except MemoryError:
        answer = {"refused": {"code": "out_of_memory", "message": "This file needs more memory."}}

    json.dump(answer, sys.stdout)


if __name__ == "__main__":
    _main()
