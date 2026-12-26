"""Which print a status is about, also when the printer leaves out its name.

A missing name is unknown; it is not another print. A status without one belongs to the running
print until something certain says otherwise: the printer was idle or done, its progress fell, or
another name was seen. Then, or when no print is known yet, the app waits for a name before it
says anything about a print: a guess would cut one print in two, or join two different ones.

A print that no status named, and that was out of sight for a while, never gets an end that does
have a name: nothing says that it is the same print.

Names are compared within one connection only. What proves that the last reported print is over is
also remembered over a lost connection, a failed look and a restart of the app. Only when the app
cannot store a look is such a proof lost with it. Each proof starts a new print number, so the rest
of the app keeps two prints apart when neither has a name.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from filamentry.printer.cc2_protocol import number, whole_number
from filamentry.printer.cc2_status import (
    ACTIVE,
    OUTCOMES,
    Snapshot,
    named_job,
    print_progress,
)
from filamentry.printer.contracts import ObservedJob, PrinterStatus

# ASSUMPTION(cc2-name-wait): the name follows within a minute after printing starts, or after the
# end of a print. A print without one after that is followed as an unnamed print.
# A print that was waited for starts, for the app, when the wait is over, so its start was not seen
# and its duration stays unknown.
_NAME_WAIT = timedelta(seconds=60)

# A printer may correct its progress a little. A larger step back is another print.
_PROGRESS_CORRECTION = 5

_NAMELESS = ObservedJob(external_id=None, label=None)


@dataclass(frozen=True)
class Identity:
    """What the app says about the print in one status."""

    # None: there is no print, or nothing says which; then the running one goes on.
    job: ObservedJob | None = None
    # False: this may be a new print, and its name is still awaited.
    is_decided: bool = True
    remark: str | None = None


_AWAITS_NAME = Identity(
    is_decided=False, remark="The printer has not said yet which print this is."
)
_UNPROVEN_END = Identity(
    job=_NAMELESS,
    remark="The printer reports the end of a print, but the app cannot tell which print it was.",
)


@dataclass(frozen=True)
class IdentifiedSnapshot(Snapshot):
    identity: Identity
    # Both as in ``PrinterObservation``.
    print_number: int
    start_unseen: bool


def _is_same(one: ObservedJob, other: ObservedJob) -> bool | None:
    """By ID, otherwise by file name. None when they have nothing in common to compare."""
    if one.external_id is not None and other.external_id is not None:
        return one.external_id == other.external_id

    if one.label is not None and other.label is not None:
        return one.label == other.label

    return None


class PrintIdentity:
    """Follows the statuses of one printer, in the order in which they arrived."""

    def __init__(self, state: Mapping[str, object] | None = None) -> None:
        """``state`` is what ``resume_state`` gave before the app restarted."""
        state = state or {}

        # On this connection
        # The running print, once a status named it.
        self._known: ObservedJob | None = None
        self._nameless_since: datetime | None = None

        # Also after a gap
        # Certainly not the print that the app reported last.
        self._is_another = state.get("print_is_another") == 1
        self._has_ended = state.get("print_has_ended") == 1
        self._progress = number(state.get("print_progress"), 0, 100)
        self._print_number = whole_number(state.get("print_number")) or 0
        # Its first statuses did not say which print it was.
        self._start_unseen = state.get("print_start_unseen") == 1
        # Whether a status saw it running, and whether one named it.
        self._was_seen_running = False
        self._has_name = state.get("print_has_name") == 1
        # It was out of sight while no status had named it.
        self._was_lost_unnamed = state.get("print_lost_unnamed") == 1

    def resume_state(self) -> dict[str, str | int]:
        """Without the name: after a gap, only the printer can say which print it is."""
        state: dict[str, str | int] = {
            "print_is_another": int(self._is_another),
            "print_has_ended": int(self._has_ended),
            "print_number": self._print_number,
            "print_start_unseen": int(self._start_unseen),
            "print_has_name": int(self._has_name),
            # A restart is a gap too.
            "print_lost_unnamed": int(self._is_lost_unnamed_after_a_gap()),
        }

        if self._progress is not None:
            state["print_progress"] = int(self._progress)

        return state

    def note_gap(self) -> None:
        """The connection was lost. Another print may run by now, but nothing proves it yet."""
        self._was_lost_unnamed = self._is_lost_unnamed_after_a_gap()
        self._known = None
        self._nameless_since = None

    def _is_lost_unnamed_after_a_gap(self) -> bool:
        is_unnamed = self._was_seen_running and not self._has_name and not self._has_ended

        return self._was_lost_unnamed or is_unnamed

    def identified(self, snapshot: Snapshot) -> IdentifiedSnapshot:
        identity = self._identify(snapshot)

        return IdentifiedSnapshot(
            received_at=snapshot.received_at,
            fields=snapshot.fields,
            identity=identity,
            print_number=self._print_number,
            start_unseen=self._start_unseen,
        )

    def note_doubt(self, snapshot: Snapshot) -> None:
        """A change that is not reported itself, because it may belong to another print."""
        is_next = self._has_ended and snapshot.status in ACTIVE

        if (
            snapshot.status is PrinterStatus.IDLE
            or is_next
            or self._progress_fell(snapshot)
            or self._has_another_name(snapshot)
        ):
            self._start_another()

    def _identify(self, snapshot: Snapshot) -> Identity:
        if snapshot.status is PrinterStatus.IDLE:
            self._start_another()
            return Identity()

        if snapshot.status in OUTCOMES:
            self._has_ended = True
            return self._identify_end(snapshot)

        if snapshot.status in ACTIVE:
            return self._identify_running(snapshot)

        return Identity()

    # Running

    def _identify_running(self, snapshot: Snapshot) -> Identity:
        seen = named_job(snapshot.fields)

        # A name that differs counts here and not only once it is reported: the connection can
        # fail in between, and then the number is all that tells the two prints apart.
        if self._has_ended or self._progress_fell(snapshot) or self._is_named_differently(seen):
            self._start_another()

        self._was_seen_running = True
        progress = print_progress(snapshot.fields)

        if progress is not None:
            self._progress = progress

        if self._says_which(seen):
            job = self._completed(seen)
            # Without the duration: that belongs to one status, and tells nothing about the next.
            self._known = ObservedJob(external_id=job.external_id, label=job.label)
            self._is_another = False
            self._nameless_since = None
            self._has_name = True
            self._was_lost_unnamed = False

            return Identity(job=job)

        if self._known is not None:
            return Identity(job=self._known)

        # Preparing can take long, and ends by itself.
        if self._is_name_awaited(snapshot) or snapshot.status is PrinterStatus.PREPARING:
            self._start_unseen = True
            return _AWAITS_NAME

        return Identity(job=_NAMELESS if self._is_another else None)

    def _is_name_awaited(self, snapshot: Snapshot) -> bool:
        self._nameless_since = self._nameless_since or snapshot.received_at

        return snapshot.received_at - self._nameless_since < _NAME_WAIT

    def _start_another(self) -> None:
        self._known = None
        self._nameless_since = None
        self._is_another = True
        self._has_ended = False
        self._progress = None
        self._print_number += 1
        self._start_unseen = False
        self._was_seen_running = False
        self._has_name = False
        self._was_lost_unnamed = False

    # The end

    def _identify_end(self, snapshot: Snapshot) -> Identity:
        seen = named_job(snapshot.fields)

        if self._known is not None:
            return Identity(job=self._completed(seen) if self._says_which(seen) else self._known)

        # The name may be that of a print that started while nobody looked.
        if self._was_lost_unnamed and (seen.external_id or seen.label):
            self._start_another()
            self._has_ended = True

        # An ID names one print, whatever happened before.
        if seen.external_id is not None:
            return Identity(job=seen)

        # The same file can be printed twice, so a file name alone proves nothing about a print
        # that was not followed up to here. Without any name, it may still follow.
        may_be_last_print = seen.label is None and not self._is_another

        if may_be_last_print and self._is_name_awaited(snapshot):
            return _AWAITS_NAME

        return _UNPROVEN_END

    # Comparing

    def _completed(self, seen: ObservedJob) -> ObservedJob:
        """A status may name only the file or only the ID. Reported like that, the next one with
        only the other half would look like another print."""
        if self._known is None or not _is_same(self._known, seen):
            return seen

        return ObservedJob(
            external_id=seen.external_id or self._known.external_id,
            label=seen.label or self._known.label,
            nominal_duration_s=seen.nominal_duration_s,
        )

    def _says_which(self, seen: ObservedJob) -> bool:
        """False without a name, and when it cannot be compared with that of the running print."""
        if seen.external_id is None and seen.label is None:
            return False

        return self._known is None or _is_same(self._known, seen) is not None

    def _is_named_differently(self, seen: ObservedJob) -> bool:
        return self._known is not None and _is_same(self._known, seen) is False

    def _progress_fell(self, snapshot: Snapshot) -> bool:
        progress = print_progress(snapshot.fields)

        if progress is None or self._progress is None:
            return False

        return progress < self._progress - _PROGRESS_CORRECTION

    def _has_another_name(self, snapshot: Snapshot) -> bool:
        """One differing part is enough: a change can bring the new file before the new ID."""
        if self._known is None:
            return False

        seen = named_job(snapshot.fields)
        pairs = (
            (self._known.external_id, seen.external_id),
            (self._known.label, seen.label),
        )

        return any(None not in pair and pair[0] != pair[1] for pair in pairs)
