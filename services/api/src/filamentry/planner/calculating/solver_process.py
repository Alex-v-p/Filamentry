"""The solver in a process of its own, which can be stopped at any moment.

It is heavy work for one processor. Beside the worker's other lanes, or in a request, it would slow
down everything else, and a thread can't be stopped.

The problems go in and the answers come out as pickles, over the pipes of that process. Both ends
are this module, and nothing else ever writes there.
"""

import contextlib
import os
import pickle
import select
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import filamentry
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import PlanningProblem, PlanResult

_LOOK_EVERY_S = 0.25
# The solver watches the clock itself. This is for one that doesn't come back.
GRACE_S = 5.0


class SolverFailedError(RuntimeError):
    """The process ended without an answer: a fault of the app, never "impossible"."""


def solve(
    problems: Sequence[PlanningProblem],
    *,
    limit_s: float,
    grace_s: float = GRACE_S,
    while_waiting: Callable[[], None] = lambda: None,
) -> list[PlanResult] | None:
    """The answers in the same order. None: the time was up without them.

    ``while_waiting`` is called about four times a second. Whatever it raises ends the process.
    """
    with tempfile.TemporaryFile() as answer_file:
        process = subprocess.Popen(  # noqa: S603 - fixed command, the problems travel on stdin
            [sys.executable, "-m", __name__],
            stdin=subprocess.PIPE,
            stdout=answer_file,
            stderr=subprocess.DEVNULL,
            env=_environment(),
            start_new_session=True,
        )

        try:
            has_ended = _send_and_wait(
                process, pickle.dumps(list(problems)), limit_s + grace_s, while_waiting
            )
        finally:
            _kill(process)

        if not has_ended:
            return None

        if process.returncode != 0:
            raise SolverFailedError("The calculation stopped without an answer.")

        answer_file.seek(0)
        answers: list[PlanResult] = pickle.load(answer_file)  # noqa: S301 - written by this module

        return answers


def _environment() -> dict[str, str]:
    """Without the settings of the app: the solver needs no database and no secrets."""
    return {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(Path(filamentry.__file__).parents[1]),
        "LANG": "C.UTF-8",
        # The order of a set of texts differs per process otherwise, and equal input has to give
        # an equal plan.
        "PYTHONHASHSEED": "0",
    }


def _send_and_wait(
    process: subprocess.Popen[bytes],
    problems: bytes,
    limit_s: float,
    while_waiting: Callable[[], None],
) -> bool:
    # One that died at once is judged by its exit code.
    if process.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(problems)
            process.stdin.close()

    descriptor = os.pidfd_open(process.pid)
    stop_at = time.monotonic() + limit_s

    try:
        while time.monotonic() < stop_at:
            ended, _, _ = select.select([descriptor], [], [], _LOOK_EVERY_S)

            if ended:
                return True

            while_waiting()
    finally:
        os.close(descriptor)

    return False


def _kill(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)

    process.wait()


def main() -> None:
    # Other work on this machine goes first.
    os.nice(10)
    problems: list[PlanningProblem] = pickle.load(sys.stdin.buffer)  # noqa: S301 - see above
    pickle.dump([plan(one, clock=time.monotonic) for one in problems], sys.stdout.buffer)


if __name__ == "__main__":
    main()
