"""Saying what is in a slot, since when, and what that does to prints (D4, "Slots")."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import (
    OWNER,
    ActivityEntry,
    ActivityFilter,
    Actor,
    LinkedItem,
    UndoAvailability,
)
from filamentry.core.errors import ConflictError, DomainError, Issue, NotFoundError
from filamentry.core.idempotency import fingerprint
from filamentry.core.quick_contracts import UndoRef, warning_issue
from filamentry.filament.reading import demo_age_clock, spool_refs
from filamentry.filament.schemas_amounts import SlotRefOut
from filamentry.filament.schemas_slots import (
    ChangedPrint,
    ConfirmedPrint,
    LateSwapRequest,
    LateSwapResult,
    PrintChange,
    SlotChanged,
    SlotChangeRequest,
    SlotPreview,
    SpoolAfter,
)
from filamentry.filament.slot_colours import is_another_colour, spool_colour
from filamentry.filament.slot_review.models import SlotReview
from filamentry.filament.slot_review.reviews import (
    current_evidence,
    matching_reviews,
    pending,
    remember_moves,
    retain,
)
from filamentry.filament.slots import refuse_other_printer, reported_colour, slot_basis
from filamentry.filament.trial import leaving_nothing
from filamentry.printer import service as printer
from filamentry.printer.contracts import PrintEnd, SourceKind, UnsettledPrint
from filamentry.spools import service as spools
from filamentry.spools.contracts import (
    AttemptToReview,
    SettledUsageLine,
    SlotChange,
    SlotContent,
    SlotState,
)
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.print_contracts import UsageMove
from filamentry.spools.schemas import AmountOut

_ENTRIES = ("slot.assigned", "slot.cleared")
_SLOT_WRITE_LOCK = 7_302_052
_SLOT_FIELDS = {
    "before_last_change": "time",
    "time_in_future": "time",
    "printer_changed": "content",
    "spool_in_other_slot": "content",
    "spool_not_found": "content",
    "spool_retired": "content",
    "demo_print_own_spool": "content",
    "own_print_demo_spool": "content",
}

type _SpoolsOfPrints = dict[UUID, list[UUID | None]]


class _Change:
    """One change of one slot of the printer that is followed now."""

    def __init__(self, session: Session, request: SlotChangeRequest) -> None:
        self._session = session
        self._request = request
        reported = printer.reported_slots(session)
        refuse_other_printer(session, reported, request.printer_id)
        self._reported = reported
        self._is_demo = reported.source.kind is SourceKind.DEMO
        self._now = reported.changes_now
        self.age_clock = demo_age_clock(session, reported)
        places = spools.slot_states(session, reported.source.slots_id, reported.source.channels)
        self.basis = slot_basis(places)
        self._places = (*places.slots, places.holder)

    @property
    def slot(self) -> SlotRefOut:
        return SlotRefOut(slot_kind=self._request.slot_kind, channel=self._request.channel)

    def leaves(self) -> SlotRefOut | None:
        """The other place where the chosen spool is now."""
        for place in self._places:
            is_this_one = (place.slot_kind, place.channel) == (
                self._request.slot_kind,
                self._request.channel,
            )

            if place.spool_id is not None and place.spool_id == self._request.spool_id:
                return (
                    None
                    if is_this_one
                    else SlotRefOut(slot_kind=place.slot_kind, channel=place.channel)
                )

        return None

    def is_other_start(self) -> bool:
        """The same content, but since another moment than is recorded."""
        current = self._current()
        since = self._request.since

        return (
            current is not None
            and (current.content, current.spool_id)
            == (self._request.content, self._request.spool_id)
            and current.since is not None
            and since is not None
            and since != current.since
        )

    def check_basis(self) -> None:
        request = self._request
        if request.basis is None:
            return

        if request.basis != self.basis:
            message = "A slot changed while this was open. Check the spools and choose again."
            raise ConflictError(
                message,
                code="slot_changed",
                issues=[Issue(code="slot_changed", field="content", message=message)],
            )

        if request.spool_id is None or not self._reported.is_fresh:
            return

        colour = reported_colour(self._reported, request.slot_kind, request.channel)
        stock = spools.get_spool(self._session, request.spool_id).stock

        if is_another_colour(stock, colour):
            problem = warning_issue(
                Issue(
                    code="reported_colour",
                    kind="warning",
                    message=f"The printer reports {colour} and you chose {stock.label}.",
                ),
                request=request,
                scope="filament.change_slot",
                current_basis=fingerprint(
                    {"slot": self.basis, "reported": colour, "chosen": spool_colour(stock)}
                ),
            )
            if problem is not None:
                raise ConflictError(problem.message, code=problem.code, issues=[problem])

    def _current(self) -> SlotState | None:
        return next(
            (
                place
                for place in self._places
                if (place.slot_kind, place.channel)
                == (self._request.slot_kind, self._request.channel)
            ),
            None,
        )

    def apply(self, actor: Actor, *, move: bool, moves_print: LinkedItem | None = None) -> _Applied:
        request = self._request
        change = SlotChange(
            printer_id=request.printer_id,
            slot_kind=request.slot_kind,
            channel=request.channel,
            spool_id=request.spool_id,
            since=request.since,
            move=move,
            moves_print=moves_print,
            running_print=self._running_print(),
            since_unknown=request.since_unknown,
            # A recording has its own present: the furthest moment it reached.
            now=self._now if self._is_demo else None,
            simulated=self._is_demo,
        )

        if request.content is SlotContent.UNKNOWN:
            staying = spools.charged_to_slot(self._session, change)
            open_before = spools.prints_with_open_lines(self._session)
            changed = spools.clear_slot(self._session, actor, change)
            opened = spools.prints_with_open_lines(self._session) - open_before

            return _Applied(changed=changed, staying=staying, reopened=tuple(sorted(opened)))

        # Prints before slots and spools, as for whoever corrects one of them now.
        printer.hold_prints(self._session, spools.prints_of_slot_change(self._session, change))
        result = spools.assign_slot(self._session, actor, change)

        return _Applied(
            changed=result.changed,
            since=result.assignment.loaded_from,
            to_review=result.attempts_to_review,
            review_to=result.review_to_spool_id,
            staying=result.attempts_that_stay,
            reopened=result.prints_with_open_lines,
        )

    def _running_print(self) -> LinkedItem | None:
        return next(
            (
                LinkedItem("attempt", one.attempt_id, one.label)
                for one in printer.active_attempts(self._session)
                if one.slots_id == self._request.printer_id
            ),
            None,
        )


@dataclass(frozen=True)
class _Applied:
    changed: bool
    since: datetime | None = None
    to_review: tuple[AttemptToReview, ...] = ()
    # The spool that the grams of those could move to.
    review_to: UUID | None = None
    # Contradicted too, without another spool to move to.
    staying: tuple[AttemptToReview, ...] = ()
    # Confirmed prints that got a second spool, or an unknown one.
    reopened: tuple[UUID, ...] = ()


# --- Preview --------------------------------------------------------------------------------------


def preview_slot_change(session: Session, request: SlotChangeRequest) -> SlotPreview:
    """What the change does to running and unconfirmed prints and to their spools, and which
    confirmed ones it contradicts without a question after saving."""
    change = _Change(session, request)
    prints = printer.unsettled_prints(session)
    in_use = [one.spool_id for one in spools.list_stock(session)]
    spools_before = _spools_of(session, prints)
    free_before = spools.free_filament(session, in_use, demo_now=change.age_clock)

    with leaving_nothing(session):
        # The question whether the spool may leave its other slot is asked beside this.
        applied = change.apply(OWNER, move=True)
        session.flush()
        spools_after = _spools_of(session, prints)
        free_after = spools.free_filament(session, in_use, demo_now=change.age_clock)

    return SlotPreview(
        leaves=change.leaves(),
        prints=_changed_prints(session, prints, spools_before, spools_after),
        spools=_changed_spools(session, free_before, free_after),
        confirmed_prints_that_stay=_confirmed(session, applied.staying),
    )


def _spools_of(session: Session, prints: Collection[UnsettledPrint]) -> _SpoolsOfPrints:
    return {
        one.attempt_id: [used.spool_id for used in spools.spools_of_print(session, one.attempt_id)]
        for one in prints
    }


def _changed_prints(
    session: Session,
    prints: Collection[UnsettledPrint],
    before: _SpoolsOfPrints,
    after: _SpoolsOfPrints,
) -> list[ChangedPrint]:
    named = {
        spool_id
        for used in (*before.values(), *after.values())
        for spool_id in used
        if spool_id is not None
    }
    refs = spool_refs(session, named)
    found = []

    for one in prints:
        had, has = before[one.attempt_id], after[one.attempt_id]

        if set(had) == set(has):
            continue

        found.append(
            ChangedPrint(
                attempt_id=one.attempt_id,
                name=one.name,
                is_running=one.end is not PrintEnd.ENDED,
                started_at=one.started_at,
                change=_kind_of_change(set(had), set(has)),
                before=[refs[used] for used in dict.fromkeys(had) if used in refs],
                after=[refs[used] for used in dict.fromkeys(has) if used in refs],
                has_unknown_spool=None in has,
            )
        )

    return found


def _kind_of_change(before: set[UUID | None], after: set[UUID | None]) -> PrintChange:
    known_before, known_after = before - {None}, after - {None}

    if known_before and known_before <= after:
        return PrintChange.JOINS

    return PrintChange.MOVES if known_after - known_before else PrintChange.ASKS


def _changed_spools(
    session: Session, before: Mapping[UUID, FreeFilament], after: Mapping[UUID, FreeFilament]
) -> list[SpoolAfter]:
    changed = [spool_id for spool_id, free in before.items() if after.get(spool_id) != free]
    refs = spool_refs(session, changed)

    return [
        SpoolAfter(
            spool=refs[spool_id],
            before=AmountOut.of(before[spool_id]),
            after=AmountOut.of(after[spool_id]),
        )
        for spool_id in changed
    ]


# --- Saving ---------------------------------------------------------------------------------------


def change_slot(session: Session, actor: Actor, request: SlotChangeRequest) -> SlotChanged:
    """Record placement and its review together, leaving settled quantities on their spools."""
    # Serialise requests to this service before comparing the placement the owner saw.
    session.execute(select(func.pg_advisory_xact_lock(_SLOT_WRITE_LOCK)))
    try:
        change = _Change(session, request)
        change.check_basis()
        left = change.leaves()
        applied = change.apply(
            actor, move=request.move, moves_print=_moved_print(session, change, request)
        )
    except DomainError as problem:
        field = _SLOT_FIELDS.get(problem.code)
        if field is not None and "issues" not in problem.context:
            issue = Issue(code=problem.code, field=field, message=problem.detail)
            problem.context["issues"] = [issue.model_dump(mode="json")]
        raise

    if not applied.changed:
        return SlotChanged(
            changed=False,
            event_id=None,
            slot=change.slot,
            since=applied.since,
            left=None,
            confirmed_prints=[],
            grams_can_move_to=None,
            reopened_prints=[],
        )

    printer.read_open_usage(session, applied.reopened)
    [entry], _ = activity.list_events(session, ActivityFilter(actions=_ENTRIES), limit=1)

    if applied.review_to is not None:
        retain(session, entry.id, request.printer_id, applied.review_to, applied.to_review)

    return SlotChanged(
        changed=True,
        event_id=entry.id,
        undo=UndoRef(kind="filament", id=entry.id),
        slot=change.slot,
        since=applied.since,
        left=left,
        confirmed_prints=_confirmed(session, applied.to_review),
        grams_can_move_to=None
        if applied.review_to is None
        else spool_refs(session, [applied.review_to])[applied.review_to],
        reopened_prints=list(applied.reopened),
    )


def _moved_print(
    session: Session, change: _Change, request: SlotChangeRequest
) -> LinkedItem | None:
    """For the history: the print that another start time of the same content moves."""
    if not change.is_other_start():
        return None

    changed = preview_slot_change(session, request).prints

    return LinkedItem("attempt", changed[0].attempt_id, changed[0].name) if changed else None


def _confirmed(session: Session, found: Collection[AttemptToReview]) -> list[ConfirmedPrint]:
    names = printer.print_answers(session, [one.attempt_id for one in found])
    charged = spool_refs(session, [one.charged_spool_id for one in found])
    lines: dict[tuple[UUID, UUID | None, int | None], SettledUsageLine] = {}

    for attempt_id in names:
        try:
            usage = spools.attempt_usage(session, attempt_id)
        except NotFoundError:
            continue

        for line in usage.lines:
            lines[attempt_id, line.spool_id, line.channel] = line

    confirmed = []
    for one in found:
        if one.attempt_id not in names:
            continue

        charged_line = lines.get((one.attempt_id, one.charged_spool_id, one.channel))
        confirmed.append(
            ConfirmedPrint(
                attempt_id=one.attempt_id,
                name=names[one.attempt_id].name,
                started_at=names[one.attempt_id].started_at,
                settlement_number=one.settlement_number,
                from_spool=charged[one.charged_spool_id],
                channel=one.channel,
                grams=one.grams,
                provenance=charged_line.provenance if charged_line is not None else None,
            )
        )

    return confirmed


# --- Moving the grams of confirmed prints ---------------------------------------------------------


def move_late_swap(
    session: Session,
    actor: Actor,
    request: LateSwapRequest,
    request_key: str,
    *,
    reviewed: bool = False,
) -> LateSwapResult:
    """ "Move it to Black C" for every print that it still applies to, all in one step."""
    asked = [one.attempt_id for one in request.moves]
    # Prints before spools: this changes the usage of prints without ``printer`` doing it.
    printer.hold_prints(session, asked)
    unchanged = [
        move
        for move in (
            UsageMove(
                one.attempt_id,
                one.settlement_number,
                one.from_spool_id,
                request.to_spool_id,
                one.channel,
            )
            for one in request.moves
        )
        if _is_unchanged(session, move)
    ]
    moves, reviews = _reviewable_moves(
        session, spools.moves_that_apply(session, unchanged), reviewed=reviewed
    )

    if reviewed and not moves:
        message = "The print or slot changed. Open the print to check these grams."
        raise ConflictError(
            message,
            code="slot_review_stale",
            issues=[Issue(code="slot_review_stale", message=message)],
        )
    # Several lines of one print can move. They have one entry in the history.
    moved = list(dict.fromkeys(one.attempt_id for one in moves))
    touched = {request.to_spool_id, *(one.from_spool_id for one in moves)}
    age_clock = demo_age_clock(session, printer.reported_slots(session))
    before = spools.free_filament(session, touched, demo_now=age_clock)

    if moves:
        # The HTTP receipt and the ledger receipt have distinct keys.
        spools.move_usage(session, actor, moves, fingerprint({"late_swap": request_key}))
        printer.read_open_usage(session, moved)

    entries = [_entry_of_move(session, attempt_id) for attempt_id in moved]
    remember_moves(reviews, dict(zip(moved, (entry.id for entry in entries), strict=True)))
    can_be_undone = all(one.undo.availability is UndoAvailability.POSSIBLE for one in entries)
    undo_ids = [one.id for one in entries] if can_be_undone else []

    return LateSwapResult(
        event_ids=undo_ids,
        event_id=undo_ids[0] if undo_ids else None,
        undo=UndoRef(kind="filament", id=undo_ids[0]) if undo_ids else None,
        moved=moved,
        left_out=[one for one in asked if one not in moved],
        reopened_prints=sorted(spools.prints_with_open_lines(session).intersection(moved))
        if moved
        else [],
        spools=_changed_spools(
            session, before, spools.free_filament(session, touched, demo_now=age_clock)
        ),
    )


def preview_late_swap(session: Session, request: LateSwapRequest) -> LateSwapResult:
    """What moving these grams would do to both spools. It is the move itself, taken back."""
    with leaving_nothing(session):
        result = move_late_swap(session, OWNER, request, "preview")

    return result.model_copy(update={"event_ids": [], "event_id": None, "undo": None})


def _is_unchanged(session: Session, move: UsageMove) -> bool:
    """Not once the print was corrected, moved or taken back on another device."""
    try:
        usage = spools.attempt_usage(session, move.attempt_id)
    except NotFoundError:
        return False

    return usage.settlement_number == move.settlement_number and any(
        move.between.takes(line.spool_id, line.channel) for line in usage.lines
    )


def _reviewable_moves(
    session: Session, moves: Collection[UsageMove], *, reviewed: bool
) -> tuple[list[UsageMove], list[SlotReview]]:
    eligible: list[UsageMove] = []
    reviews: list[SlotReview] = []

    for move in moves:
        recorded = matching_reviews(session, move)
        if not recorded and not reviewed:
            eligible.append(move)
            continue

        usage = spools.attempt_usage(session, move.attempt_id)
        taken = [line for line in usage.lines if move.between.takes(line.spool_id, line.channel)]
        if len(taken) != 1 or taken[0].channel != move.channel:
            continue

        current = [
            row
            for row in recorded
            if pending(session, row)
            and row.grams == taken[0].grams
            and current_evidence(session, row)[0] == move.settlement_number
        ]
        if current:
            eligible.append(move)
            reviews.extend(current)

    return eligible, reviews


def _entry_of_move(session: Session, attempt_id: UUID) -> ActivityEntry:
    [entry], _ = activity.list_events(
        session, ActivityFilter(item_ids=(attempt_id,), actions=("ledger.corrected",)), limit=1
    )

    return entry
