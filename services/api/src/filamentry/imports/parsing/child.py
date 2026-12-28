"""The reader process: takes a job as JSON on stdin and answers with JSON on stdout."""

import json
import resource
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from filamentry.imports.parsing.isolation import restrict_this_process
from filamentry.imports.parsing.types import ParsedFile, ParseLimits, ParseRefused

Job = dict[str, Any]


def apply_limits(limits: ParseLimits) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (limits.timeout_s + 1, limits.timeout_s + 5))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def parse_job(job: Job) -> ParsedFile:
    # Imported here so that numpy and Pillow load under the memory limit.
    from filamentry.imports.parsing.document import parse_document

    return parse_document(
        Path(job["path"]),
        job["original_name"],
        Path(job["output_dir"]),
        ParseLimits.model_validate(job["limits"]),
    )


def draw_picture(job: Job) -> bool:
    """Draw a preview for a model or print photo."""
    from filamentry.imports.parsing.photos import MAX_PIXELS, save_small_copy
    from filamentry.imports.parsing.thumbnail import SIZE

    path = Path(job["path"])
    limits = ParseLimits.model_validate(job["limits"])

    if path.stat().st_size > limits.max_file_bytes:
        return False

    return save_small_copy(
        path,
        Path(job["target"]),
        longest_side=job.get("longest_side") or SIZE,
        max_pixels=job.get("max_pixels") or MAX_PIXELS,
    )


def compare_shapes(job: Job) -> list[str]:
    """How the shape of one file compares with each of the others, in their order."""
    from filamentry.imports.parsing.shape_compare import compare, load_shape

    limits = ParseLimits.model_validate(job["limits"])
    wanted = load_shape(Path(job["path"]), job["fingerprint"], limits)

    return [
        compare(wanted, load_shape(Path(other["path"]), other["fingerprint"], limits)).value
        for other in job["others"]
    ]


def answer_of(job: Job, parse: Callable[[Job], ParsedFile]) -> object:
    kind = job.get("kind", "read")

    if kind == "picture":
        return draw_picture(job)

    if kind == "compare":
        return compare_shapes(job)

    return parse(job).model_dump(mode="json")


def run(parse: Callable[[Job], ParsedFile] = parse_job) -> None:
    restrict_this_process()
    job = json.load(sys.stdin)
    apply_limits(ParseLimits.model_validate(job["limits"]))

    try:
        answer: dict[str, Any] = {"result": answer_of(job, parse)}
    except ParseRefused as refused:
        answer = {"refused": {"code": refused.code, "message": refused.message}}
    except MemoryError:
        answer = {
            "refused": {
                "code": "out_of_memory",
                "message": "This file needs more memory than the reader is allowed to use.",
            }
        }

    json.dump(answer, sys.stdout)


if __name__ == "__main__":
    run()
