"""How much of a print the camera detector really checked. The only place that works this out.

One rule (D7, "What a percentage leaves out"): time in which nobody looked never looks checked.
Only a pause stays out of the count, and then it is always in ``stretches``. No I/O, no clock.
"""

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import groupby
from typing import Literal

# The first look comes this long after the start of the print, then one every time.
LOOK_EVERY = timedelta(seconds=30)
# A look without an answer is still waiting for this long. After it, it was missed.
WAIT_FOR_ANSWER = timedelta(seconds=60)
STATUS_FRESH_FOR = timedelta(seconds=30)
# Without a status, checking goes on until this long after the expected end.
KEEP_CHECKING_FOR = timedelta(hours=1)


class MissReason(StrEnum):
    """Why a look wasn't checked, in the order of D7. The values of ``contracts`` are the same.

    It stands here until ``contracts.MissReason`` has the reasons after ``SKIPPED`` too.
    """

    NO_FRAME = "no_frame"
    STALE_FRAME = "stale_frame"
    FROZEN_FRAME = "frozen_frame"
    UNSUPPORTED_PICTURE = "unsupported_picture"
    MODEL_UNAVAILABLE = "model_unavailable"
    MODEL_TIMEOUT = "model_timeout"
    INVALID_REPLY = "invalid_reply"
    NOT_RUN = "not_run"
    SKIPPED = "skipped"
    NOT_ON_YET = "not_on_yet"
    DETECTION_OFF = "detection_off"
    AI_OFF = "ai_off"
    NO_PICTURE_MODEL = "no_picture_model"
    WATCHING_PAUSED = "watching_paused"
    BEFORE_FIRST_STATUS = "before_first_status"
    SAMPLE_AI_ONLY = "sample_ai_only"


_SWITCHED_OFF = {MissReason.NOT_ON_YET, MissReason.DETECTION_OFF}

StretchKind = Literal["checked", "not_checked", "paused"]
Claim = Literal["of_print", "while_it_printed", "so_far", "until_last_status", "since_first_status"]


@dataclass(frozen=True)
class Look:
    """One expected look. ``due_at`` is its moment in the rhythm of the print (``look_due_at``)."""

    due_at: datetime
    state: Literal["checked", "missed", "waiting"]
    reason: MissReason | None = None  # only for a missed look
    # When the checked picture was taken, when that is known.
    picture_at: datetime | None = None
    # The kinds at or above the limit that was in use at that moment.
    reached: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Period:
    began_at: datetime
    ended_at: datetime | None  # None: still going on


@dataclass(frozen=True)
class CheckingChange:
    """From ``at`` on nothing is checked for this reason, or checking goes on (None).

    The switch of detection goes before every other reason: while it is off the reason stays
    ``DETECTION_OFF``, also when AI goes off or its model disappears meanwhile. Any other reason
    therefore says that the switch was on.
    """

    at: datetime
    stopped_by: MissReason | None


@dataclass(frozen=True)
class PrintRecord:
    """What is known about one print. All times are on the clock of its printer."""

    now: datetime
    # Its first layer, or worked out from the elapsed time the printer gave. None: unknown.
    started_at: datetime | None
    # The first and last status in which it was seen. A status that came after an outage and says
    # that the print is over is not one of them: nobody saw the end then.
    first_status_at: datetime | None
    last_status_at: datetime | None
    has_ended: bool
    ended_at: datetime | None  # None after the end: nobody saw it
    expected_end_at: datetime | None

    looks: Sequence[Look] = ()
    # A pause ends at the first other status, or at the last status before contact was lost.
    pauses: Sequence[Period] = ()
    # The owner paused the watching.
    not_watched: Sequence[Period] = ()
    # What kept checking from running when the print began, and every change since.
    stopped_by_at_start: MissReason | None = None
    changes: Sequence[CheckingChange] = ()

    alerted_kinds: frozenset[str] = frozenset()
    is_demo: bool = False


@dataclass(frozen=True)
class Stretch:
    began_at: datetime
    ended_at: datetime
    kind: StretchKind
    reason: MissReason | None  # also None for a moment between two pauses without a look
    looks: int  # 0 for a pause


@dataclass(frozen=True)
class PrintCoverage:
    # For the bar, without holes. Empty when there is nothing to draw.
    stretches: tuple[Stretch, ...]
    checked: int
    expected: int  # a pause is in neither
    # None: "Not checked", or no look was due yet (``expected`` is 0).
    percent: int | None
    missed: tuple[tuple[MissReason, int], ...]  # most frequent first

    # The strongest words the numbers allow. Pauses, start and end are also given apart, because
    # several can count at once.
    claim: Claim
    paused_s: int
    pauses: int
    counted_until: datetime | None
    start_known: bool
    end_known: bool

    last_checked_at: datetime | None  # not the time of the newest picture
    # At least one picture checked, none reached the limit and no alert.
    nothing_seen: bool
    # "Something in 1 picture, too short for an alert." Like ``nothing_seen`` this is about every
    # checked picture of the print, also after ``counted_until``: what was seen stays seen.
    reached_without_alert: int
    is_demo: bool


@dataclass(frozen=True)
class _Reach:
    """The part of the print that the count is about."""

    start: datetime
    until: datetime
    is_over: bool  # nothing more will be added
    claim: Claim


@dataclass(frozen=True)
class _Slot:
    """What became of one expected look."""

    due_at: datetime
    kind: StretchKind
    reason: MissReason | None = None
    # Set when a known period explains it, so that its stretch can start and end exactly there.
    cause: Period | None = None


def look_due_at(started_at: datetime, now: datetime) -> datetime | None:
    """The newest look that is due, or None in the first 30 seconds of a print."""
    count = (now - started_at) // LOOK_EVERY

    return started_at + count * LOOK_EVERY if count > 0 else None


def percentage(checked: int, expected: int) -> int | None:
    """Whole numbers. One missed: at most 99. One checked: at least 1. None checked: None."""
    if checked == 0:
        return None

    if checked == expected:
        return 100

    rounded = (200 * checked + expected) // (2 * expected)

    return min(max(rounded, 1), 99)


def coverage(record: PrintRecord) -> PrintCoverage:
    reach = _reach(record)

    if reach is None or _was_never_on(record):
        return _nothing_counted(record, reach)

    slots, waiting_at = _slots(record, reach, _pauses(record, reach))
    # The bar ends before a look that still waits, so what came after it isn't told yet.
    pauses = [
        pause
        for pause in _pauses(record, reach)
        if waiting_at is None or pause.began_at < waiting_at
    ]
    stretches = _stretches(reach, pauses, slots, waiting_at)

    checked = sum(slot.kind == "checked" for slot in slots)
    expected = sum(slot.kind != "paused" for slot in slots)
    missed = Counter(slot.reason for slot in slots if slot.reason is not None)

    pictures = [
        look
        for look in record.looks
        if look.state == "checked" and reach.start <= look.due_at <= reach.until
    ]
    has_reached = any(look.reached for look in record.looks if look.state == "checked")

    return PrintCoverage(
        stretches=stretches,
        checked=checked,
        expected=expected,
        percent=percentage(checked, expected),
        missed=tuple(
            sorted(missed.items(), key=lambda item: (-item[1], list(MissReason).index(item[0])))
        ),
        claim="while_it_printed" if pauses and reach.claim == "of_print" else reach.claim,
        paused_s=round(sum((_length(pause) for pause in pauses), timedelta()).total_seconds()),
        pauses=_count_pauses(record, reach, pauses),
        counted_until=reach.until,
        start_known=record.started_at is not None,
        end_known=record.has_ended and record.ended_at is not None,
        last_checked_at=max((look.picture_at or look.due_at for look in pictures), default=None),
        nothing_seen=checked > 0 and not has_reached and not record.alerted_kinds,
        reached_without_alert=_reached_without_alert(record),
        is_demo=record.is_demo,
    )


def _reached_without_alert(record: PrintRecord) -> int:
    """In how many pictures something was seen that no alert tells about."""
    return len(
        {
            look.due_at
            for look in record.looks
            if look.state == "checked" and look.reached - record.alerted_kinds
        }
    )


def _nothing_counted(record: PrintRecord, reach: _Reach | None) -> PrintCoverage:
    """No bar and no percentage: detection was never on, or nothing is known of the print."""
    return PrintCoverage(
        stretches=(),
        checked=0,
        expected=0,
        percent=None,
        missed=(),
        claim=reach.claim if reach else "until_last_status",
        paused_s=0,
        pauses=0,
        counted_until=reach.until if reach else None,
        start_known=record.started_at is not None,
        end_known=record.has_ended and record.ended_at is not None,
        last_checked_at=None,
        nothing_seen=False,
        reached_without_alert=_reached_without_alert(record),
        is_demo=record.is_demo,
    )


def _reach(record: PrintRecord) -> _Reach | None:
    start = record.started_at or record.first_status_at

    if start is None:
        return None

    whole: Claim = "of_print" if record.started_at else "since_first_status"

    if record.has_ended and record.ended_at is not None:
        return _Reach(start, max(record.ended_at, start), True, whole)

    last_status_at = record.last_status_at
    is_silent = last_status_at is None or record.now - last_status_at > STATUS_FRESH_FOR

    if record.has_ended or (is_silent and _checking_stopped(record)):
        # Without any status not one moment of printing is known.
        return _Reach(start, max(last_status_at or start, start), True, "until_last_status")

    return _Reach(start, max(record.now, start), False, "so_far" if is_silent else whole)


def _checking_stopped(record: PrintRecord) -> bool:
    """The last status only counts for a print without an expected end (D7)."""
    counted_from = record.expected_end_at or record.last_status_at

    return counted_from is not None and record.now > counted_from + KEEP_CHECKING_FOR


def _was_never_on(record: PrintRecord) -> bool:
    return (
        record.stopped_by_at_start in _SWITCHED_OFF
        and all(change.stopped_by in _SWITCHED_OFF for change in record.changes)
        and not any(look.state == "checked" for look in record.looks)
    )


def _length(period: Period) -> timedelta:
    return period.ended_at - period.began_at if period.ended_at else timedelta()


def _within(periods: Sequence[Period], began_at: datetime, ended_at: datetime) -> list[Period]:
    """The periods inside these limits, oldest first, with overlapping ones joined."""
    joined: list[Period] = []

    for period in sorted(periods, key=lambda period: period.began_at):
        began = max(period.began_at, began_at)
        ended = min(period.ended_at or ended_at, ended_at)

        if ended <= began:
            continue

        previous_end = joined[-1].ended_at if joined else None

        if previous_end is not None and began <= previous_end:
            joined[-1] = Period(joined[-1].began_at, max(previous_end, ended))
        else:
            joined.append(Period(began, ended))

    return joined


def _pauses(record: PrintRecord, reach: _Reach) -> list[Period]:
    """The pauses that count. While nobody watched, a pause is time that wasn't checked."""
    until = reach.until

    # A pause that still went on when contact was lost may be over by now.
    if reach.claim == "so_far":
        until = min(until, max(record.last_status_at or reach.start, reach.start))

    not_watched = _within(record.not_watched, reach.start, reach.until)

    return [
        piece
        for pause in _within(record.pauses, reach.start, until)
        for piece in _outside(pause, not_watched)
    ]


def _outside(pause: Period, taken: Sequence[Period]) -> Iterator[Period]:
    """The pieces of a pause that are in none of the other periods."""
    began = pause.began_at
    ended = pause.ended_at or began

    for other in taken:
        other_ended = other.ended_at or ended

        if other_ended <= began or other.began_at >= ended:
            continue

        if other.began_at > began:
            yield Period(began, other.began_at)

        began = other_ended

    if began < ended:
        yield Period(began, ended)


def _count_pauses(record: PrintRecord, reach: _Reach, pieces: Sequence[Period]) -> int:
    """How often the printer paused: a pause cut in two by unwatched time is still one."""
    return sum(
        any(_within([piece], pause.began_at, pause.ended_at or reach.until) for piece in pieces)
        for pause in _within(record.pauses, reach.start, reach.until)
    )


def _causes(record: PrintRecord, reach: _Reach) -> list[tuple[Period, MissReason]]:
    """Known periods in which nothing could be checked. The first that fits gives the reason."""
    causes = [
        (period, MissReason.WATCHING_PAUSED)
        for period in _within(record.not_watched, reach.start, reach.until)
    ]

    if record.first_status_at is not None and record.first_status_at > reach.start:
        causes.append((Period(reach.start, record.first_status_at), MissReason.BEFORE_FIRST_STATUS))

    changes = sorted(record.changes, key=lambda change: change.at)
    states = [CheckingChange(reach.start, record.stopped_by_at_start), *changes]
    was_on = False  # the switch itself, whatever AI did

    for state, following in zip(states, [*changes, None], strict=True):
        reason = state.stopped_by
        was_on = was_on or reason not in _SWITCHED_OFF

        if reason is None:
            continue

        if reason is MissReason.DETECTION_OFF and not was_on:
            reason = MissReason.NOT_ON_YET

        began = max(state.at, reach.start)
        ended = min(following.at if following else reach.until, reach.until)

        if began <= ended:
            causes.append((Period(began, ended), reason))

    return causes


def _slots(
    record: PrintRecord, reach: _Reach, pauses: Sequence[Period]
) -> tuple[list[_Slot], datetime | None]:
    """What became of every expected look, up to the first one that still waits for its answer."""
    looks = _looks_by_slot(record, reach)
    newest_noted = max(looks, default=0)
    causes = _causes(record, reach)
    slots: list[_Slot] = []

    for number in range(1, (reach.until - reach.start) // LOOK_EVERY + 1):
        due_at = reach.start + number * LOOK_EVERY
        look = looks.get(number)
        pause = next(
            (
                period
                for period in pauses
                if period.began_at < due_at <= (period.ended_at or due_at)
            ),
            None,
        )
        cause = next(
            (
                (period, reason)
                for period, reason in causes
                if period.began_at <= due_at <= (period.ended_at or due_at)
            ),
            None,
        )
        may_wait = record.now - due_at <= WAIT_FOR_ANSWER

        if pause is not None:
            slots.append(_Slot(due_at, "paused", cause=pause))
        elif look is not None and look.state == "checked":
            slots.append(_Slot(due_at, "checked"))
        elif look is not None and look.state == "missed":
            slots.append(_Slot(due_at, "not_checked", look.reason or MissReason.NOT_RUN))
        elif look is not None and may_wait:
            return slots, due_at
        elif look is not None:
            slots.append(_Slot(due_at, "not_checked", MissReason.MODEL_TIMEOUT))
        elif cause is not None:
            slots.append(_Slot(due_at, "not_checked", cause[1], cause[0]))
        elif may_wait and number > newest_noted:
            # Nobody noted this look yet. Something newer would mean that it was passed over.
            return slots, due_at
        else:
            slots.append(_Slot(due_at, "not_checked", MissReason.NOT_RUN))

    return slots, None


def _looks_by_slot(record: PrintRecord, reach: _Reach) -> dict[int, Look]:
    """One look per expected moment. Of several, the one that says most about it counts."""
    weight = {"checked": 2, "missed": 1, "waiting": 0}
    looks: dict[int, Look] = {}

    for look in record.looks:
        number = (look.due_at - reach.start) // LOOK_EVERY
        known = looks.get(number)

        if known is None or weight[look.state] > weight[known.state]:
            looks[number] = look

    return looks


@dataclass(frozen=True)
class _Piece:
    """Looks in a row with the same story, before their exact limits are known."""

    first_at: datetime
    last_at: datetime
    kind: StretchKind
    reason: MissReason | None
    cause: Period | None
    looks: int


def _stretches(
    reach: _Reach,
    pauses: Sequence[Period],
    slots: Sequence[_Slot],
    waiting_at: datetime | None,
) -> tuple[Stretch, ...]:
    def story(slot: _Slot) -> tuple[object, ...]:
        """The same for looks that belong in one piece: a pause always splits, however short."""
        pauses_before = sum(pause.began_at < slot.due_at for pause in pauses)

        return slot.kind, slot.reason, slot.cause, pauses_before

    looked = [slot for slot in slots if slot.kind != "paused"]
    pieces = [_piece(list(group)) for _, group in groupby(looked, key=story)]
    # Until the last settled look. Only a print that is over has its bar up to the very end.
    ends_at = reach.until if reach.is_over and waiting_at is None else reach.start

    # A pause shows from its first second, also when it is shorter than one look.
    for pause in pauses:
        ended_at = pause.ended_at or reach.until
        pieces.append(_Piece(pause.began_at, ended_at, "paused", None, pause, 0))

    pieces.sort(key=lambda piece: (piece.first_at, piece.last_at))

    return tuple(_joined(pieces, reach.start, ends_at))


def _piece(slots: Sequence[_Slot]) -> _Piece:
    first = slots[0]

    return _Piece(first.due_at, slots[-1].due_at, first.kind, first.reason, first.cause, len(slots))


def _joined(pieces: Sequence[_Piece], start: datetime, ends_at: datetime) -> Iterator[Stretch]:
    """Gives neighbouring pieces one limit, so that the bar has no hole."""
    began_at = start

    for piece, following in zip(pieces, [*pieces[1:], None], strict=False):
        if piece.kind == "paused" and began_at < piece.first_at:
            # Time between two pauses, or before the first one, that was too short for a look.
            yield Stretch(began_at, piece.first_at, "not_checked", None, 0)

        if piece.kind == "paused":
            ended_at = piece.last_at
            began_at = piece.first_at
        elif following is None:
            ended_at = max(ends_at, piece.last_at)
        else:
            ended_at = _limit(piece, following)

        yield Stretch(began_at, ended_at, piece.kind, piece.reason, piece.looks)
        began_at = ended_at

    if pieces and began_at < ends_at:
        yield Stretch(began_at, ends_at, "not_checked", None, 0)


def _limit(piece: _Piece, following: _Piece) -> datetime:
    """Where one piece ends and the next begins.

    Without a known moment, unchecked time runs from the last checked picture to the next one.
    """
    if following.cause is not None:
        moment = following.cause.began_at
    elif piece.cause is not None and piece.cause.ended_at is not None:
        moment = piece.cause.ended_at
    elif following.kind == "checked":
        moment = following.first_at
    else:
        moment = piece.last_at

    return min(max(moment, piece.last_at), following.first_at)
