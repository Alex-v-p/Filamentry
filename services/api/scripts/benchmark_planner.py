"""Fixed synthetic projects with mixed swap hours or short evening swaps and a priority project.

From services/api run PYTHONPATH=src python scripts/benchmark_planner.py
and repeat with --evenings. Use --plates 33 --colours 4 to profile one case with -m cProfile.
"""

import argparse
from dataclasses import replace
from datetime import datetime, time
from decimal import Decimal
from time import monotonic
from zoneinfo import ZoneInfo

from filamentry.planner.calculating.limits import LIMIT_S, budget_for
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    Allowances,
    OperatorHours,
    PlanningProblem,
    PlanTotals,
    Printer,
    Run,
    SleepHours,
    Spool,
    TimeSpan,
    WeeklyWindow,
)

SIZES = (5, 12, 33, 60)
COLOURS = ("Blue", "Green", "Red", "Yellow")
COUNTS = (1, 2, 4)
HOURS = OperatorHours(
    timezone="Europe/Brussels",
    weekly=(
        *(WeeklyWindow(day, TimeSpan(time(7), time(8))) for day in range(5)),
        *(WeeklyWindow(day, TimeSpan(time(18), time(23))) for day in range(5)),
        *(WeeklyWindow(day, TimeSpan(time(9), time(23))) for day in (5, 6)),
    ),
    sleep=SleepHours(TimeSpan(time(23), time(7))),
)


def project(plates: int, colours: int, *, evenings: bool = False) -> PlanningProblem:
    runs = []
    for index in range(plates):
        name = f"plate-{index + 1:02}"
        # A mix of single-colour parts and labels using every project colour.
        channels = tuple(
            channel_need(slot + 1, "PLA", COLOURS[(index + slot) % colours], Decimal(10))
            for slot in range(colours if index % 5 == 0 else 1)
        )
        seconds = 1800 + (index * 17389 + 4271) % 54000
        runs.append(Run(name, name, name, channels, seconds, rank=index + 1))

    hours = HOURS
    if evenings:
        hours = replace(
            hours,
            weekly=tuple(WeeklyWindow(day, TimeSpan(time(18), time(20))) for day in range(7)),
        )

    return PlanningProblem(
        as_of=datetime(2026, 1, 12, 18, tzinfo=ZoneInfo(HOURS.timezone)),
        runs=tuple(runs),
        spools=tuple(Spool(c, c, "PLA", c, Decimal(1000)) for c in COLOURS[:colours]),
        printers=(Printer("one", "Printer", 4),),
        hours=hours,
        first_run_ids=tuple(run.id for run in runs[: plates // 2]) if evenings else (),
        allowances=Allowances(swap_before_every_start=True),
        budget=budget_for(LIMIT_S),
    )


# Before optimization, all three colour counts gave the same finish, visits and waiting.
# Times are UTC. Waiting includes the delay until the final removal can start.
MIXED = {
    5: ("2026-01-13T23:51:16Z", 4, 32455),
    12: ("2026-01-16T22:14:21Z", 10, 86274),
    33: ("2026-01-23T22:14:21Z", 22, 70965),
    60: ("2026-02-02T10:29:56Z", 36, 47610),
}
EVENINGS = {
    5: ("2026-01-15T23:15:27Z", 5, 244855),
    12: ("2026-01-21T22:14:21Z", 11, 550674),
    33: ("2026-02-10T19:11:03Z", 31, 1658565),
    60: ("2026-03-08T18:55:22Z", 57, 3071610),
}


def compare(totals: PlanTotals, baseline: tuple[str, int, int]) -> str:
    finish, visits, waiting = baseline
    if totals.last_print_finish_at is None or totals.visits is None or totals.waiting_s is None:
        raise RuntimeError("Missing times in a fully specified benchmark")

    later = int((totals.last_print_finish_at - datetime.fromisoformat(finish)).total_seconds())
    extra = totals.visits - visits
    if later > 1800 or (later > 0 and extra >= 0):
        raise RuntimeError(f"Finish regressed by {later} seconds with {extra:+} visits")

    return f"{later:+} {extra:+} {totals.waiting_s - waiting:+}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plates", choices=SIZES, type=int)
    parser.add_argument("--colours", choices=COUNTS, type=int)
    parser.add_argument(
        "--evenings", action="store_true", help="Short swaps and a priority project"
    )
    args = parser.parse_args()
    baseline = EVENINGS if args.evenings else MIXED
    print(
        "plates colours seconds finish_utc visits waiting_s planned steps status clock "
        "delta_finish_s delta_visits delta_waiting_s"
    )
    for size in SIZES:
        for count in COUNTS:
            if args.plates not in (None, size) or args.colours not in (None, count):
                continue
            problem = project(size, count, evenings=args.evenings)
            start = monotonic()
            result = plan(problem, clock=monotonic)
            elapsed = monotonic() - start
            if check_plan(problem, result) or len(result.planned) != size:
                raise RuntimeError(f"Invalid or incomplete result for {size}/{count}")
            totals = result.totals
            finish = totals.last_print_finish_at
            print(
                size,
                count,
                f"{elapsed:.3f}",
                finish.isoformat() if finish else None,
                totals.visits,
                totals.waiting_s,
                len(result.planned),
                result.steps,
                result.status.value,
                result.stopped_by_clock,
                compare(totals, baseline[size]),
                flush=True,
            )


if __name__ == "__main__":
    main()
