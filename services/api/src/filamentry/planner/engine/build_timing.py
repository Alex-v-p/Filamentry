"""Turns the planning problem for one printer into jobs, reviews and due moments in seconds."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from filamentry.planner.engine.calendar import to_seconds
from filamentry.planner.engine.material import Allocation, Need
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import order_pairs, swaps_before_first
from filamentry.planner.engine.timing import Due, Job, OnBed, Review, Timing
from filamentry.planner.engine.types import GateState, Printer


def build_timing(
    prepared: Prepared,
    printer: Printer,
    run_ids: Sequence[str],
    needs: Sequence[Need],
    allocation: Allocation | None,
    accepted_places: Mapping[str, int] | None = None,
) -> Timing:
    """``run_ids`` are the runs with times. ``accepted_places`` counts over the same runs."""
    problem = prepared.problem
    active = prepared.active_on(printer.id)
    bits = {run_id: 1 << position for position, run_id in enumerate(run_ids)}

    if active is not None:
        bits[active.run_id] = 1 << len(run_ids)

    before = {run_id: set(prepared.waits_for[run_id]) for run_id in run_ids}

    for earlier, later in order_pairs(problem):
        if later in before:
            before[later].add(earlier)

    spools: dict[str, set[int]] = {run_id: set() for run_id in run_ids}

    if allocation is not None:
        for need in (need for need in needs if need.run_id in spools):
            spools[need.run_id].update(portion.spool for portion in allocation[need.key])

    places = prepared.places(run_ids)
    accepted = accepted_places or {}

    jobs = tuple(
        Job(
            run_id=run_id,
            bit=bits[run_id],
            duration=prepared.runs[run_id].duration_s or 0,
            waits_for=sum(bits[other] for other in before[run_id] if other in bits),
            release=released_at(prepared, run_id),
            pinned_start=prepared.start_pins.get(run_id),
            no_overnight_running=prepared.no_running_at_night(prepared.runs[run_id]),
            no_overnight_swaps=prepared.no_swaps_at_night(run_id),
            spools=frozenset(spools[run_id]),
            place=places.get(run_id),
            goes_first=run_id in problem.first_run_ids,
            waits_for_slice=prepared.runs[run_id].waits_for_slice,
            accepted_place=accepted.get(run_id),
            order=prepared.by_rank[run_id],
        )
        for run_id in run_ids
    )

    return Timing(
        jobs=jobs,
        start=prepared.start,
        on_bed=_on_bed(prepared, printer, bits),
        calendar=prepared.calendar,
        handling=problem.allowances.handling_s,
        cooling=problem.allowances.cooling_s,
        loading=problem.allowances.loading_s,
        prefer_daytime_finish=problem.rules.prefer_daytime_finish,
        reviews=_reviews(prepared, bits),
        dues=_dues(prepared, bits),
        slot_count=printer.channel_count,
        loaded=loaded_spools(prepared, printer),
        track_spools=allocation is not None,
        swap_first=active is None and swaps_before_first(problem, printer),
        one_swap=problem.allowances.swap_before_every_start,
        count_loads=problem.rules.fewer_loads,
        count_order=prepared.has_ranks,
    )


def accepted_places(prepared: Prepared, run_ids: Collection[str]) -> dict[str, int]:
    """The place of each run in the accepted plan, counted over the runs with times."""
    return {item.run_id: item.place for item in prepared.problem.accepted if item.run_id in run_ids}


def in_accepted_order(timing: Timing) -> Timing:
    """The runs of the accepted plan follow each other as they do there. New ones go anywhere."""
    accepted = sorted(
        (job for job in timing.jobs if job.accepted_place is not None),
        key=lambda job: (job.accepted_place, job.bit),
    )
    before: dict[int, int] = {}
    earlier = 0

    for job in accepted:
        before[job.bit] = earlier
        earlier |= job.bit

    jobs = tuple(replace(job, kept_behind=before.get(job.bit, 0)) for job in timing.jobs)

    return replace(timing, jobs=jobs)


def released_at(prepared: Prepared, run_id: str) -> int:
    """Tests that are printed already may still need their review, and a slice may still come."""
    release = prepared.start
    not_before = prepared.runs[run_id].not_before

    if not_before is not None:
        hours = prepared.calendar.attended_hours(
            no_overnight_swaps=prepared.no_swaps_at_night(run_id)
        )
        swap = hours.fit(to_seconds(not_before), prepared.problem.allowances.handling_s)
        release = max(release, swap.end if swap else prepared.calendar.horizon_end + 1)

    for gate in prepared.problem.gates:
        waits = gate.state is GateState.PENDING and run_id in gate.dependents

        if not waits or not gate.review_s or not set(gate.tests) <= set(prepared.completed):
            continue

        ends = [prepared.completed[test].ended_at for test in gate.tests]
        ready = max([prepared.start, *(to_seconds(end) for end in ends if end is not None)])
        block = prepared.calendar.attended.fit(ready, gate.review_s)
        release = max(release, block.end if block else prepared.calendar.horizon_end + 1)

    return release


def _on_bed(prepared: Prepared, printer: Printer, bits: dict[str, int]) -> OnBed | None:
    active = prepared.active_on(printer.id)

    if active is None:
        return None

    # Without a known end the order is made as if the print ends now. The times are left out of
    # the result, and what is impossible even then is impossible.
    finish = prepared.start if active.finish_at is None else to_seconds(active.finish_at)

    return OnBed(bits[active.run_id], finish, prepared.no_swaps_at_night(active.run_id))


def _reviews(prepared: Prepared, bits: dict[str, int]) -> tuple[Review, ...]:
    reviews: list[Review] = []

    for gate in prepared.problem.gates:
        tests = sum(bits[test] for test in set(gate.tests) if test in bits)
        dependents = sum(bits[run_id] for run_id in set(gate.dependents) if run_id in bits)

        if gate.state is GateState.PENDING and gate.review_s and tests and dependents:
            reviews.append(Review(tests, dependents, gate.review_s))

    return tuple(reviews)


def _dues(prepared: Prepared, bits: dict[str, int]) -> tuple[Due, ...]:
    dues: list[Due] = []

    for deadline in prepared.problem.deadlines:
        jobs = sum(bits[run_id] for run_id in set(deadline.run_ids) if run_id in bits)

        if jobs:
            dues.append(Due(jobs, to_seconds(deadline.at), deadline.hard, deadline.at_finish))

    return tuple(dues)


def loaded_spools(prepared: Prepared, printer: Printer) -> frozenset[int]:
    return frozenset(
        prepared.spool_index[item.spool_id]
        for item in printer.loaded
        if item.spool_id in prepared.spool_index and item.slot <= printer.channel_count
    )
