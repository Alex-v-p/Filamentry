"""Which print a status is about, also when the printer leaves out its name.

A missing name is unknown; it is not another print. A status without one belongs to the running
print until something certain says otherwise: the printer was idle or done, its progress fell, or
another name was seen. Then, or when no print is known yet, the app waits for a name before it
says anything about a print: a guess would cut one print in two, or join two different ones.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from filamentry.printer.cc2_status import (
    ACTIVE,
    OUTCOMES,
    Snapshot,
    named_job,
    print_progress,
)
from filamentry.printer.contracts import ObservedJob, PrinterStatus

# ASSUMPTION(cc2-name-wait): the name follows within a minute after printing starts. A print
# without one after that is followed as an unnamed print.
_NAME_WAIT = timedelta(seconds=60)

# A printer may correct its progress a little. A larger step back is another print.
_PROGRESS_CORRECTION = 5

_NAMELESS = ObservedJob(external_id=None, label=None)


@dataclass(frozen=True)
class Identity:
    """What the app says about the print in one status."""

    # None: there is no print, or the printer did not say which; then the running one goes on.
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


def _is_same(one: ObservedJob, other: ObservedJob) -> bool | None:
    """By ID, otherwise by file name. None when they have nothing in common to compare."""
    if one.external_id is not None and other.external_id is not None:
        return one.external_id == other.external_id

    if one.label is not None and other.label is not None:
        return one.label == other.label

    return None


class PrintIdentity:
    """Follows the statuses of one unbroken connection, in the order in which they arrived."""

    def __init__(self) -> None:
        self.forget()

    def forget(self) -> None:
        # The running print, once a status named it.
        self._known: ObservedJob | None = None
        # Certainly not the print that the app reported last.
        self._is_another = False
        self._has_ended = False
        self._progress: float | None = None
        self._nameless_since: datetime | None = None

    def identified(self, snapshot: Snapshot) -> IdentifiedSnapshot:
        return IdentifiedSnapshot(
            received_at=snapshot.received_at,
            fields=snapshot.fields,
            identity=self._identify(snapshot),
        )

    def note_doubt(self, snapshot: Snapshot) -> None:
        """A change that is not reported itself, because it may belong to another print."""
        is_next = self._has_ended and snapshot.status in ACTIVE

        if snapshot.status is PrinterStatus.IDLE or is_next:
            self.forget()
        elif self._progress_fell(snapshot) or self._has_another_name(snapshot):
            self._start_another()

    def _identify(self, snapshot: Snapshot) -> Identity:
        if snapshot.status is PrinterStatus.IDLE:
            self.forget()
            return Identity()

        if snapshot.status in OUTCOMES:
            self._has_ended = True
            return self._identify_end(named_job(snapshot.fields))

        if snapshot.status in ACTIVE:
            return self._identify_running(snapshot)

        return Identity()

    # Running

    def _identify_running(self, snapshot: Snapshot) -> Identity:
        if self._has_ended:
            self.forget()

        if self._progress_fell(snapshot):
            self._start_another()

        progress = print_progress(snapshot.fields)

        if progress is not None:
            self._progress = progress

        seen = named_job(snapshot.fields)

        if self._says_which(seen):
            self._remember(seen)
            return Identity(job=seen)

        if self._known is not None:
            return Identity()

        return self._await_name(snapshot)

    def _await_name(self, snapshot: Snapshot) -> Identity:
        self._nameless_since = self._nameless_since or snapshot.received_at
        waited = snapshot.received_at - self._nameless_since

        # Preparing can take long, and ends by itself.
        if snapshot.status is PrinterStatus.PREPARING or waited < _NAME_WAIT:
            return _AWAITS_NAME

        return Identity(job=_NAMELESS if self._is_another else None)

    def _remember(self, seen: ObservedJob) -> None:
        known = self._known

        # A status may name only the file or only the ID; together they recognise more.
        if known is not None and _is_same(known, seen):
            seen = ObservedJob(
                external_id=seen.external_id or known.external_id,
                label=seen.label or known.label,
            )

        self._known = seen
        self._is_another = False
        self._nameless_since = None

    def _start_another(self) -> None:
        self._known = None
        self._is_another = True
        self._nameless_since = None
        self._progress = None

    # The end

    def _identify_end(self, seen: ObservedJob) -> Identity:
        # An ID names one print, whatever happened before.
        if seen.external_id is not None and self._says_which(seen):
            return Identity(job=seen)

        # The same file can be printed twice, so a file name alone proves nothing about a print
        # that was not followed up to here.
        if self._known is None:
            return _UNPROVEN_END

        return Identity(job=seen) if self._says_which(seen) else Identity()

    # Comparing

    def _says_which(self, seen: ObservedJob) -> bool:
        """False without a name, and when it cannot be compared with that of the running print."""
        if seen.external_id is None and seen.label is None:
            return False

        return self._known is None or _is_same(self._known, seen) is not None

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
