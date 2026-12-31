"""What the printer last said: a full status, with the changes it sent since.

A change names only what is different. Merged into the status of an earlier print it would give a
look that was never true, such as a new print under the old name. Such a change is not merged.
"""

from collections.abc import Mapping

from filamentry.core.clock import utc_now
from filamentry.printer.cc2_identity import IdentifiedSnapshot, PrintIdentity
from filamentry.printer.cc2_protocol import number
from filamentry.printer.cc2_status import ACTIVE, OUTCOMES, Fields, Snapshot
from filamentry.printer.contracts import PrinterStatus

_JOB_FIELDS = (("print_status", "uuid"), ("print_status", "filename"))
_PROGRESS = ("machine_status", "progress")


class StatusMemory:
    def __init__(self, state: Mapping[str, object] | None = None) -> None:
        # None until a full status arrived.
        self.latest: IdentifiedSnapshot | None = None
        # The end of a print that nobody was told about yet.
        self._outcome: IdentifiedSnapshot | None = None
        self._last_known_status: PrinterStatus | None = None
        self._identity = PrintIdentity(state)

    def resume_state(self) -> dict[str, str | int]:
        return self._identity.resume_state()

    def forget(self) -> None:
        """After a gap nothing said before it may be completed by what is said after it."""
        self.latest = None
        self._outcome = None
        self._last_known_status = None
        self._identity.note_gap()

    @property
    def has_outcome(self) -> bool:
        return self._outcome is not None

    def take_outcome(self) -> IdentifiedSnapshot | None:
        """The end of a print, once. "Idle" can follow so quickly that it would hide the end."""
        outcome, self._outcome = self._outcome, None

        return outcome

    def replace(self, fields: Fields) -> None:
        """Keeps a full status."""
        self._keep(Snapshot(received_at=utc_now(), fields=fields))

    def change(self, changes: Fields) -> bool:
        """Merges a change. False when only a new full status can tell what is true now."""
        before = self.latest

        # Changes count only after a full status, which has been or will be asked for.
        if before is None:
            return True

        after = Snapshot(received_at=utc_now(), fields={**before.fields, **changes})

        if self._may_be_another_print(before, after):
            self._identity.note_doubt(after)
            self.latest = None
            return False

        self._keep(after)

        return True

    def _may_be_another_print(self, before: Snapshot, after: Snapshot) -> bool:
        if not _is_same_print(before, after):
            return True

        if after.status in ACTIVE:
            return before.status not in ACTIVE or _progress_fell(before, after)

        # An unknown phase in between does not hide which print this is the end of.
        if after.status in OUTCOMES and after.status is not before.status:
            return self._last_known_status not in ACTIVE

        return False

    def _keep(self, received: Snapshot) -> None:
        before = self.latest
        snapshot = self._identity.identified(received)
        self.latest = snapshot

        if snapshot.status is not PrinterStatus.UNKNOWN:
            self._last_known_status = snapshot.status

        if snapshot.status not in OUTCOMES:
            return

        if self._outcome is None:
            # Also news: the same end, now that the printer says which print it was.
            is_news = (
                before is None
                or before.status is not snapshot.status
                or not before.identity.is_decided
            )
        else:
            # Still showing the same end: the newest look says it as well. The end of another
            # print does not replace one that was not handed out yet.
            is_news = _is_same_print(self._outcome, snapshot)

        if is_news:
            self._outcome = snapshot


def _is_same_print(one: Snapshot, other: Snapshot) -> bool:
    return all(one.fields.get(name) == other.fields.get(name) for name in _JOB_FIELDS)


def _progress_fell(before: Snapshot, after: Snapshot) -> bool:
    earlier = number(before.fields.get(_PROGRESS), 0, 100)
    later = number(after.fields.get(_PROGRESS), 0, 100)

    return earlier is not None and later is not None and later < earlier
