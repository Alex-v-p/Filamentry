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


def run(parse: Callable[[Job], ParsedFile] = parse_job) -> None:
    restrict_this_process()
    job = json.load(sys.stdin)
    apply_limits(ParseLimits.model_validate(job["limits"]))

    try:
        answer: dict[str, Any] = {"result": parse(job).model_dump(mode="json")}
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
