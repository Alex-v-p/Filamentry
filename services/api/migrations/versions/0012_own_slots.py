"""spools: one set of own slots, for the source "Off" and for the own printer

What the owner said about the slots stood under the ID of the own printer, or under a fixed ID
while no printer was connected. It is one set now, under that fixed ID (D4, "Your own slots"). Where
both say something about the same slot at the same time, the change that was saved last counts. The
other content is cut there, or voided when nothing of it is left. Only during a print whose grams
aren't all known, what was said for the source of that print counts in its slots: a spool that it
holds never becomes free here. No weighing, settlement or booked gram is touched.

Running it again after a downgrade changes nothing: only prints that don't follow the one set yet
are told what the other source had.

Revision ID: 0012_own_slots
Revises: 0011_storage
"""

import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from alembic import op

revision = "0012_own_slots"
down_revision = "0011_storage"
branch_labels = None
depends_on = None

_OWN_SLOTS = UUID(int=0)
_START_OF_TIME = datetime.min.replace(tzinfo=UTC)
_END_OF_TIME = datetime.max.replace(tzinfo=UTC)

type _Place = tuple[str, int | None]
# Kind, slot number, spool (None: nobody knows from then on), since and until.
type _Known = tuple[str, int | None, str | None, datetime, datetime | None]


@dataclass(frozen=True)
class _Content:
    """A row that counts. ``said_at``: when the owner saved it. ``is_new``: the second part of a row
    that was cut in two."""

    row_id: UUID
    source: UUID
    place: _Place
    spool_id: UUID | None
    since: datetime
    until: datetime
    said_at: datetime
    # From then on an undo gave this content back (``spools.models.SlotInterval``).
    came_back_from: datetime | None
    is_new: bool = False


@dataclass(frozen=True)
class _OpenPrint:
    """A print that runs, or whose grams aren't all known.

    ``since``: the earliest moment at which it can have begun, and ``seen_from`` when it was
    certainly there. ``until``: the end of time while nobody knows that it ended. ``places``: the
    slots that it prints from, None for a print that was logged by hand: any slot can bring it
    another spool.
    """

    source: UUID
    since: datetime
    seen_from: datetime
    until: datetime
    places: frozenset[_Place] | None


@dataclass(frozen=True)
class _Unknown:
    """The owner said to not know any more what is in this slot, for this time."""

    since: datetime
    until: datetime
    said_at: datetime


def upgrade() -> None:
    connection = op.get_bind()
    printers = connection.scalars(
        sa.text("SELECT id FROM printer_printers WHERE NOT simulated ORDER BY id")
    ).all()
    sources = [_OWN_SLOTS, *printers]
    rows = _rows(connection, sources)
    known_before = {
        source: _contents([row for row in rows if row.source == source]) for source in sources
    }
    joined, shared = _joined(rows, _implied(connection), _set_to_unknown(connection))

    for one in _open_prints(connection, sources):
        joined, changed = _with_contents_of_print(joined, rows, one)
        shared |= changed

    _store(connection, rows, joined)
    _move_colour_answers(connection, printers)
    # Before the prints move: which ones still have to is how it knows whom to tell.
    _tell_logged_prints(connection, known_before, _contents(joined))
    _move_prints(connection)
    _move_history(connection, printers, shared)


def downgrade() -> None:
    """Nothing: under one ID nobody can tell any more which source a row was entered for."""


# --- Reading --------------------------------------------------------------------------------------


def _rows(connection: sa.Connection, sources: Sequence[UUID]) -> list[_Content]:
    found = connection.execute(
        sa.text(
            "SELECT id, printer_id, slot_kind, channel, spool_id, loaded_from, loaded_until,"
            " created_at, came_back_from FROM spools_slot_intervals"
            " WHERE voided_at IS NULL AND printer_id = ANY(:sources) ORDER BY loaded_from, id"
        ),
        {"sources": list(sources)},
    )

    return [
        _Content(
            row_id=row.id,
            source=row.printer_id,
            place=(row.slot_kind, row.channel),
            spool_id=row.spool_id,
            since=row.loaded_from,
            until=row.loaded_until or _END_OF_TIME,
            said_at=row.created_at,
            came_back_from=row.came_back_from,
        )
        for row in found
    ]


def _open_prints(connection: sa.Connection, sources: Sequence[UUID]) -> list[_OpenPrint]:
    """Those that the printer reported last, so that they win from one that was logged by hand for
    the same time. A print whose start nobody knows began after the end of the one before it, as
    ``spools`` reads it."""
    found = connection.execute(
        sa.text(
            "SELECT coalesce(used.printer_id, :own) AS source, used.reported_ended_by AS until,"
            " print.origin = 'manual' AS is_by_hand, used.uses,"
            " coalesce(used.reported_started_at, least(used.first_seen_at,"
            "   used.reported_ended_after, used.reported_ended_by)) AS seen_from,"
            " coalesce(used.reported_started_at,"
            "   (SELECT max(coalesce(other.reported_ended_after, other.ended_after,"
            "      other.reported_ended_by, other.effective_at))"
            "    FROM spools_attempts AS other"
            "    WHERE other.printer_id = used.printer_id AND other.attempt_id <> used.attempt_id"
            "    AND NOT other.is_removed"
            "    AND coalesce(other.reported_ended_by, other.effective_at)"
            "      <= least(used.first_seen_at, used.reported_ended_after,"
            "        used.reported_ended_by))) AS since"
            " FROM spools_attempts AS used JOIN printer_attempts AS print"
            " ON print.id = used.attempt_id"
            " WHERE NOT used.simulated AND NOT used.is_removed AND used.uses IS NOT NULL"
            " AND (print.state = 'running' OR NOT print.usage_confirmed"
            "   OR NOT print.settlement_complete)"
            " AND coalesce(used.printer_id, :own) = ANY(:sources)"
            " ORDER BY print.origin <> 'manual', print.id"
        ),
        {"own": _OWN_SLOTS, "sources": list(sources)},
    )

    return [
        _OpenPrint(
            row.source,
            row.since or _START_OF_TIME,
            row.seen_from or _START_OF_TIME,
            row.until or _END_OF_TIME,
            None if row.is_by_hand else _places_of(row.uses),
        )
        for row in found
    ]


def _implied(connection: sa.Connection) -> set[UUID]:
    """The rows that only say that a spool left its slot, for another one or because it is used
    up."""
    found = connection.scalars(
        sa.text(
            "SELECT DISTINCT jsonb_array_elements_text(facts -> 'emptied_intervals')"
            " FROM activity_events"
            " WHERE jsonb_typeof(facts -> 'emptied_intervals') = 'array'"
        )
    )

    return {UUID(row_id) for row_id in found}


def _set_to_unknown(connection: sa.Connection) -> dict[tuple[UUID, _Place], list[tuple[Any, Any]]]:
    """Per slot of a source: since when it was set to Unknown, and when that was saved. Without
    those that were undone."""
    found = connection.execute(
        sa.text(
            "SELECT target_id, facts ->> 'slot_kind' AS kind,"
            " (facts ->> 'channel')::integer AS channel,"
            " (changes -> 'since' ->> 'to')::timestamptz AS since, recorded_at"
            " FROM activity_events AS entry"
            " WHERE action = 'slot.cleared' AND target_id IS NOT NULL"
            " AND changes -> 'since' ->> 'to' IS NOT NULL"
            " AND (SELECT count(*) FROM activity_events AS step"
            "      WHERE step.undo_root_id = entry.id) % 2 = 0"
        )
    )
    cleared = defaultdict(list)

    for one in found:
        cleared[one.target_id, (one.kind, one.channel)].append((one.since, one.recorded_at))

    return cleared


def _places_of(uses: Iterable[dict[str, Any]]) -> frozenset[_Place]:
    return frozenset(
        (use["slot_kind"], use.get("channel")) for use in uses if use.get("slot_kind") is not None
    )


# --- Joining --------------------------------------------------------------------------------------


def _joined(
    rows: Sequence[_Content],
    implied: set[UUID],
    cleared: dict[tuple[UUID, _Place], list[tuple[Any, Any]]],
) -> tuple[list[_Content], set[_Place]]:
    """The contents of the one set, and the slots about which more than one source said something."""
    by_place: dict[_Place, list[_Content]] = defaultdict(list)

    for row in rows:
        by_place[row.place].append(row)

    joined: list[_Content] = []
    shared = set()

    for place, here in by_place.items():
        sources = {row.source for row in here}

        # Several spools can be in "some slot, unknown which", so those never exclude each other.
        if len(sources) == 1 or place[0] == "unknown":
            joined += here
            continue

        shared.add(place)
        said: list[_Content | _Unknown] = []

        for source in sources:
            of_source = [row for row in here if row.source == source]
            said += _with_time_of_stay(of_source, implied)
            said += _unknown_times(of_source, cleared.get((source, place), []))

        joined += _last_said_counts(said)

    return joined, shared


def _with_time_of_stay(rows: Sequence[_Content], implied: set[UUID]) -> list[_Content]:
    """That a slot became empty because its spool left says nothing about what the owner put there
    for the other source. So it only counts as much as the stay of that spool."""
    found: list[_Content] = []

    for row in rows:
        before = found[-1] if found else None

        if row.row_id in implied and before is not None and before.until == row.since:
            row = replace(row, said_at=before.said_at)

        found.append(row)

    return found


def _unknown_times(rows: Sequence[_Content], cleared: Iterable[tuple[Any, Any]]) -> list[_Unknown]:
    """Until something else was said for the same source."""
    return [
        _Unknown(
            since,
            min((row.since for row in rows if row.since >= since), default=_END_OF_TIME),
            said_at,
        )
        for since, said_at in cleared
        if not any(row.since <= since < row.until for row in rows)
    ]


def _last_said_counts(said: Iterable[_Content | _Unknown]) -> list[_Content]:
    def order(one: _Content | _Unknown) -> tuple[datetime, bool, datetime]:
        has_spool = isinstance(one, _Content) and one.spool_id is not None

        return one.said_at, has_spool, one.since

    found: list[_Content] = []

    for one in sorted(said, key=order):
        found = [part for before in found for part in _without(before, one.since, one.until)]

        if isinstance(one, _Content):
            found.append(one)

    return found


def _without(content: _Content, since: datetime, until: datetime) -> list[_Content]:
    """What is left of it beside this time."""
    if until <= content.since or since >= content.until:
        return [content]

    parts = []

    if content.since < since:
        parts.append(replace(content, until=since))

    if until < content.until:
        # The row itself stays the first part.
        is_new = bool(parts) or content.is_new
        parts.append(replace(content, since=until, is_new=is_new))

    return parts


# --- What a print holds ---------------------------------------------------------------------------


def _with_contents_of_print(
    joined: Sequence[_Content], rows: Sequence[_Content], one: _OpenPrint
) -> tuple[list[_Content], set[_Place]]:
    """During the print, what was said for its own source counts in the slots that it uses. Another
    content could free a spool that it holds. Returns the slots that this changed too.

    Was the spool in such a slot unknown for a part of the print, then it may be any spool that was
    in no other known slot. So what the other source said about the other slots doesn't count then.
    """
    # From when it went in, so that it is still the same change of the slot.
    own = [
        replace(row, until=min(row.until, one.until))
        for row in rows
        if row.source == one.source
        # Several spools can be in "some slot, unknown which", so those never exclude each other.
        and row.place[0] != "unknown"
        and row.since < one.until
        and row.until > one.since
    ]
    used = {row.place for row in own} if one.places is None else one.places
    is_unclear = any(_has_gap([row for row in own if row.place == place], one) for place in used)
    by_place: dict[_Place, list[_Content]] = defaultdict(list)

    for content in joined:
        by_place[content.place].append(content)

    changed = set()

    for place in {*by_place, *used}:
        if place[0] == "unknown" or not (is_unclear or place in used):
            continue

        before = by_place[place]
        own_here = [row for row in own if row.place == place]
        times = [(row.since, row.until) for row in own_here]
        beside = list(before)

        if is_unclear:
            times.append((one.seen_from, one.until))

        for since, until in times:
            beside = [part for content in beside for part in _without(content, since, until)]

        by_place[place] = _parts_in_order([*beside, *own_here])

        if by_place[place] != _parts_in_order(before):
            changed.add(place)

    return [content for here in by_place.values() for content in here], changed


def _has_gap(own: Iterable[_Content], one: _OpenPrint) -> bool:
    """Whether for a part of the print nobody named a spool in this slot."""
    known_until = one.seen_from

    for row in sorted(own, key=lambda row: row.since):
        if row.spool_id is not None and row.since <= known_until:
            known_until = max(known_until, row.until)

    return known_until < one.until


def _parts_in_order(contents: Iterable[_Content]) -> list[_Content]:
    """Of one slot. Parts of one row that touch are one part again, and the first of the parts that
    are left is the row itself."""
    found: list[_Content] = []

    for content in sorted(contents, key=lambda one: one.since):
        last = found[-1] if found else None

        if last is not None and last.row_id == content.row_id and last.until == content.since:
            found[-1] = replace(last, until=content.until)
        else:
            is_new = any(one.row_id == content.row_id for one in found)
            found.append(replace(content, is_new=is_new))

    return found


# --- Writing --------------------------------------------------------------------------------------


def _store(
    connection: sa.Connection, before: Sequence[_Content], after: Sequence[_Content]
) -> None:
    """First what gets shorter or goes, so that two contents of one slot never overlap."""
    kept = {one.row_id: one for one in after if not one.is_new}

    for row in before:
        now = kept.get(row.row_id)

        if now is None:
            connection.execute(
                sa.text("UPDATE spools_slot_intervals SET voided_at = now() WHERE id = :id"),
                {"id": row.row_id},
            )
        elif (now.since, now.until) != (row.since, row.until):
            connection.execute(
                sa.text(
                    "UPDATE spools_slot_intervals SET loaded_from = :since, loaded_until = :until,"
                    " came_back_from = :came_back_from WHERE id = :id"
                ),
                {
                    "id": row.row_id,
                    "since": now.since,
                    "until": _or_none(now.until),
                    "came_back_from": _came_back_from(now),
                },
            )

    # Also the rows that were voided before: they tell what was corrected.
    connection.execute(
        sa.text(
            "UPDATE spools_slot_intervals SET printer_id = :own WHERE printer_id IN"
            " (SELECT id FROM printer_printers WHERE NOT simulated)"
        ),
        {"own": _OWN_SLOTS},
    )

    for one in after:
        if one.is_new:
            connection.execute(
                sa.text(
                    "INSERT INTO spools_slot_intervals (id, printer_id, slot_kind, channel,"
                    " spool_id, loaded_from, loaded_until, created_at, came_back_from)"
                    " VALUES (:id, :own, :kind, :channel, :spool_id, :since, :until, :said_at,"
                    " :came_back_from)"
                ),
                {
                    "id": uuid4(),
                    "own": _OWN_SLOTS,
                    "kind": one.place[0],
                    "channel": one.place[1],
                    "spool_id": one.spool_id,
                    "since": one.since,
                    "until": _or_none(one.until),
                    "said_at": one.said_at,
                    "came_back_from": _came_back_from(one),
                },
            )


def _came_back_from(content: _Content) -> datetime | None:
    """Stays marked as long as the content lasts beyond that moment."""
    moment = content.came_back_from

    return moment if moment is not None and moment < content.until else None


def _or_none(until: datetime) -> datetime | None:
    return None if until == _END_OF_TIME else until


def _move_colour_answers(connection: sa.Connection, printers: Sequence[UUID]) -> None:
    """Of two answers about one slot the last one counts. "Off" reports no colour."""
    sources = {"own": _OWN_SLOTS, "sources": [_OWN_SLOTS, *printers]}
    connection.execute(
        sa.text(
            "DELETE FROM spools_slot_colour_answers AS older"
            " USING spools_slot_colour_answers AS newer"
            " WHERE older.printer_id = ANY(:sources) AND newer.printer_id = ANY(:sources)"
            " AND older.place = newer.place"
            " AND (older.created_at, older.printer_id) < (newer.created_at, newer.printer_id)"
        ),
        {"sources": sources["sources"]},
    )
    connection.execute(
        sa.text(
            "UPDATE spools_slot_colour_answers SET printer_id = :own"
            " WHERE printer_id = ANY(:sources)"
        ),
        sources,
    )


def _move_prints(connection: sa.Connection) -> None:
    """Every print of the owner follows these slots, also one that was logged without a printer."""
    connection.execute(
        sa.text(
            "UPDATE spools_attempts SET printer_id = :own"
            " WHERE NOT simulated AND uses IS NOT NULL AND printer_id IS DISTINCT FROM :own"
        ),
        {"own": _OWN_SLOTS},
    )


def _move_history(connection: sa.Connection, printers: Sequence[UUID], shared: set[_Place]) -> None:
    """The entries stay word for word. An undo puts the rows of its entry back as they were, which
    can't be done any more for a slot that got the contents of two sources."""
    for printer_id in printers:
        connection.execute(
            sa.text(
                "UPDATE activity_events SET"
                " target_id = CASE WHEN action LIKE 'slot.%' AND target_id = :printer"
                "   THEN :own ELSE target_id END,"
                " undo_depends_on = replace(undo_depends_on::text, :old, :new)::jsonb,"
                " ends_undo = replace(ends_undo::text, :old, :new)::jsonb"
                " WHERE (action LIKE 'slot.%' AND target_id = :printer)"
                " OR undo_depends_on::text LIKE :contains OR ends_undo::text LIKE :contains"
            ),
            {
                "printer": printer_id,
                "own": _OWN_SLOTS,
                "old": f"slot:{printer_id}:",
                "new": f"slot:{_OWN_SLOTS}:",
                "contains": f"%slot:{printer_id}:%",
            },
        )

    for kind, channel in shared:
        name = f"slot:{_OWN_SLOTS}:{kind}:{channel or ''}"
        connection.execute(
            sa.text(
                "UPDATE activity_events SET undo_possible = false, undo_reason = 'changed_since'"
                " WHERE undo_possible AND undo_depends_on @> CAST(:names AS jsonb)"
            ),
            {"names": json.dumps([name])},
        )


# --- What the owner knew when logging a print -----------------------------------------------------


def _contents(rows: Iterable[_Content]) -> set[_Known]:
    """As ``spools`` tells it to a print that is logged by hand: every content, and since when a slot
    was unknown."""
    rows = list(rows)
    began = {(row.place, row.since) for row in rows}
    found: set[_Known] = {
        (*row.place, str(row.spool_id), row.since, _or_none(row.until))
        for row in rows
        if row.spool_id is not None
    }
    found |= {
        (*row.place, None, row.until, None)
        for row in rows
        if row.until != _END_OF_TIME
        and row.place[0] != "unknown"
        and (row.place, row.until) not in began
    }

    return found


def _tell_logged_prints(
    connection: sa.Connection, before: dict[UUID, set[_Known]], after: set[_Known]
) -> None:
    """The spools that the owner named stay the answer. So what comes from the other source is no
    news about a print, or it would ask again about grams that were confirmed long ago. A print that
    follows the one set already was told before, and what was entered since is news about it."""
    added = {}

    for source, contents in before.items():
        had = {one[:4] for one in contents}
        new = [one for one in after if one[:4] not in had]
        added[source] = [_as_json(one) for one in sorted(new, key=str)]

    prints = connection.execute(
        sa.text(
            "SELECT print.id, print.printer_id, print.known_when_named"
            " FROM printer_attempts AS print JOIN spools_attempts AS used"
            " ON used.attempt_id = print.id"
            " WHERE print.origin = 'manual' AND NOT print.simulated AND used.uses IS NOT NULL"
            " AND used.printer_id IS DISTINCT FROM :own"
        ),
        {"own": _OWN_SLOTS},
    ).all()

    for one in prints:
        news = added.get(one.printer_id or _OWN_SLOTS)

        if not news:
            continue

        known = json.dumps([*(one.known_when_named or []), *news])
        connection.execute(
            sa.text(
                "UPDATE printer_attempts SET known_when_named = CAST(:known AS jsonb)"
                " WHERE id = :id"
            ),
            {"id": one.id, "known": known},
        )
        connection.execute(
            sa.text(
                "UPDATE spools_attempts SET uses = ("
                "  SELECT jsonb_agg(CASE WHEN jsonb_typeof(use -> 'known_when_named') = 'array'"
                "    THEN jsonb_set(use, '{known_when_named}', CAST(:known AS jsonb))"
                "    ELSE use END ORDER BY place)"
                "  FROM jsonb_array_elements(uses) WITH ORDINALITY AS each(use, place))"
                " WHERE attempt_id = :id AND jsonb_typeof(uses) = 'array'"
                " AND jsonb_array_length(uses) > 0"
            ),
            {"id": one.id, "known": known},
        )


def _as_json(known: _Known) -> dict[str, Any]:
    kind, channel, spool_id, since, until = known

    return {
        "slot_kind": kind,
        "channel": channel,
        "spool_id": spool_id,
        "since": _instant(since),
        "until": None if until is None else _instant(until),
    }


def _instant(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")
