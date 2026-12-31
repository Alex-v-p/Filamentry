"""Shared builders for the planner engine tests: the enclosure from the handover, in the demo hours.

The figures are those of ``docs/handover/fixtures`` (``plates.csv`` and ``spools.csv``).
"""

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.types import (
    ActiveRun,
    Allowances,
    Budget,
    FitGate,
    OperatorHours,
    PlannedRun,
    PlanningProblem,
    PlanResult,
    Printer,
    Proposal,
    ProposalOutcome,
    Rules,
    Run,
    SleepHours,
    Spool,
    TimeSpan,
    WeeklyWindow,
)

BRUSSELS = ZoneInfo("Europe/Brussels")

# --- The enclosure -------------------------------------------------------------------------------

PLATES = (
    ("01", "Clip and sleeve tests", "Black", "21.54", 7791),
    ("02", "Short four-bay gauge", "White", "47.68", 10344),
    ("03", "First rail pair", "White", "41.71", 9253),
    ("04", "Frame", "White", "287.40", 74409),
    ("05", "Rear sleeve", "Black", "133.14", 26215),
    ("06", "Front hood and grille", "Black", "135.23", 25644),
    ("07", "Second rail pair", "White", "41.71", 9250),
    ("08", "Third rail pair", "White", "41.71", 9250),
    ("09", "Fourth rail pair", "White", "41.71", 9250),
    ("10", "Lower panel", "Black", "146.48", 50306),
    ("11", "Upper panel", "Black", "143.16", 44165),
    ("12", "Optional nut holder", "White", "29.10", 14527),
)
SPOOLS = (
    ("Black A", "Black", "192"),
    ("Black B", "Black", "158"),
    ("Black C", "Black", "176"),
    ("Black D", "Black", "164"),
    ("White", "White", "584"),
)
MAIN_PLATES = tuple(plate[0] for plate in PLATES if plate[0] != "12")
ALL_PLATES = tuple(plate[0] for plate in PLATES)


def local(text: str) -> datetime:
    """``2026-01-12 18:00`` in Brussels."""
    return datetime.fromisoformat(text).replace(tzinfo=BRUSSELS)


def span(start: str, end: str) -> TimeSpan:
    return TimeSpan(time.fromisoformat(start), time.fromisoformat(end))


DEMO_HOURS = OperatorHours(
    timezone="Europe/Brussels",
    weekly=(
        *(WeeklyWindow(day, span("07:00", "08:00")) for day in range(5)),
        *(WeeklyWindow(day, span("18:00", "23:00")) for day in range(5)),
        *(WeeklyWindow(day, span("09:00", "23:00")) for day in (5, 6)),
    ),
    sleep=SleepHours(span("23:00", "07:00")),
)
MONDAY_EVENING = local("2026-01-12 18:00")


def spool(name: str, colour: str | None, grams: str | None, material: str = "PETG") -> Spool:
    return Spool(name, name, material, colour, None if grams is None else Decimal(grams))


def simple_run(
    run_id: str, seconds: int | None, *, colour: str = "Black", grams: str | None = "10"
) -> Run:
    amount = None if grams is None else Decimal(grams)

    return Run(run_id, run_id, run_id, (channel_need(1, "PETG", colour, amount),), seconds)


def enclosure_spools() -> tuple[Spool, ...]:
    return tuple(spool(*item) for item in SPOOLS)


def enclosure_runs(plates: Iterable[str] = MAIN_PLATES) -> tuple[Run, ...]:
    chosen = set(plates)

    return tuple(
        replace(simple_run(plate, seconds, colour=colour, grams=grams), optional=plate == "12")
        for plate, _, colour, grams, seconds in PLATES
        if plate in chosen
    )


def enclosure_gates(plates: Iterable[str] = MAIN_PLATES) -> tuple[FitGate, ...]:
    rest = tuple(plate for plate in plates if plate not in {"01", "02"})
    rails = tuple(plate for plate in plates if plate in {"07", "08", "09"})

    return (
        FitGate("tests", "Test prints", ("01", "02"), rest),
        FitGate("rails", "First rail pair", ("03",), rails),
    )


CC2 = Printer("cc2", "CC2", 4)


def enclosure(plates: Iterable[str] = MAIN_PLATES, **changes: object) -> PlanningProblem:
    chosen = tuple(plates)
    problem = PlanningProblem(
        as_of=MONDAY_EVENING,
        runs=enclosure_runs(chosen),
        spools=enclosure_spools(),
        printers=(CC2,),
        hours=DEMO_HOURS,
        gates=enclosure_gates(chosen),
    )

    return replace(problem, **changes)  # type: ignore[arg-type]


def small(*runs: Run, **changes: object) -> PlanningProblem:
    problem = PlanningProblem(
        as_of=MONDAY_EVENING,
        runs=runs,
        spools=(spool("Black", "Black", "1000"),),
        printers=(CC2,),
        hours=DEMO_HOURS,
        budget=Budget(max_steps=200_000),
    )

    return replace(problem, **changes)  # type: ignore[arg-type]


def grams(*amounts: int) -> tuple[Decimal, ...]:
    return tuple(Decimal(amount) for amount in amounts)


# --- Reading a result ----------------------------------------------------------------------------


def local_text(instant: datetime | None) -> str | None:
    return None if instant is None else instant.astimezone(BRUSSELS).strftime("%a %d %b %H:%M:%S")


def outcome_of(proposal: Proposal) -> ProposalOutcome:
    assert proposal.outcome is not None

    return proposal.outcome


def finish_text(result: PlanResult) -> str | None:
    return local_text(result.totals.last_print_finish_at)


def planned_ids(result: PlanResult) -> set[str]:
    return {run.run_id for run in result.planned}


def run_of(result: PlanResult, run_id: str) -> PlannedRun:
    return next(run for run in result.planned if run.run_id == run_id)


def spool_of(result: PlanResult, run_id: str) -> str:
    return run_of(result, run_id).channels[0].uses[0].spool_id


# --- The planner's page --------------------------------------------------------------------------

LABEL_ENDS = local("2026-01-15 19:01")


def thursday(plates: Iterable[str] = MAIN_PLATES, **changes: object) -> PlanningProblem:
    """The boards of the planner: Thursday 18:16, while the Two-tone label prints until 19:01.

    Every start comes at the end of a whole swap, lower plate numbers go first, and the two
    wishes about spools are off.
    """
    problem = enclosure(plates)
    runs = tuple(replace(run, rank=int(run.id)) for run in problem.runs)
    problem = replace(
        problem,
        as_of=local("2026-01-15 18:16"),
        runs=runs,
        active=(ActiveRun("label", "cc2", LABEL_ENDS),),
        allowances=Allowances(swap_before_every_start=True),
        rules=Rules(fewer_loads=False, avoid_leftovers=False),
        budget=Budget(most_proposals=3),
    )

    return replace(problem, **changes)  # type: ignore[arg-type]


def changed_run(problem: PlanningProblem, run_id: str, **changes: object) -> PlanningProblem:
    runs = tuple(
        replace(run, **changes) if run.id == run_id else run  # type: ignore[arg-type]
        for run in problem.runs
    )

    return replace(problem, runs=runs)


def changed_spool(problem: PlanningProblem, spool_id: str, **changes: object) -> PlanningProblem:
    spools = tuple(
        replace(item, **changes) if item.id == spool_id else item  # type: ignore[arg-type]
        for item in problem.spools
    )

    return replace(problem, spools=spools)


def times_of(result: PlanResult, run_id: str) -> tuple[str | None, str | None]:
    run = run_of(result, run_id)

    return local_text(run.start_at), local_text(run.finish_at)
