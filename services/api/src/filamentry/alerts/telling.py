"""The facts that the title and text of an alert are made from, and storing them again."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.alerts import unwatched, words
from filamentry.alerts.contracts import AlertCode, AlertFacts, AlertNames, Stretch
from filamentry.alerts.models import Finding, Incident, Period

# On a finding that arrived after "Looks fine": it is remembered, so that a repeat adds nothing,
# but it is no part of the alert.
WHILE_DISMISSED = "while_dismissed"

# The name of the print of that moment, in the words of the alerts (D7, "Names in alerts").
PRINT_NAME = "print_name"


@dataclass(frozen=True)
class _Seen:
    count: int
    first_at: datetime
    last_at: datetime


def stretches_of(
    session: Session, incidents: Sequence[Incident]
) -> Mapping[UUID, tuple[Stretch, ...]]:
    """Oldest first."""
    by_id = {incident.id: incident for incident in incidents}
    found: dict[UUID, list[Stretch]] = defaultdict(list)

    for period in session.scalars(
        select(Period).where(Period.incident_id.in_(by_id)).order_by(Period.started_at, Period.id)
    ):
        gaps = unwatched.during(by_id[period.incident_id], period)
        found[period.incident_id].append(
            Stretch(
                began_at=period.started_at,
                ended_at=period.ended_at,
                unwatched=tuple((gap.start, gap.end) for gap in gaps),
            )
        )

    return {incident_id: tuple(stretches) for incident_id, stretches in found.items()}


def times_seen(session: Session, incident_ids: Sequence[UUID]) -> Mapping[UUID, int]:
    """In how many findings, also those of which no picture is kept."""
    return {incident_id: seen.count for incident_id, seen in _seen(session, incident_ids).items()}


def _seen(session: Session, incident_ids: Sequence[UUID]) -> Mapping[UUID, _Seen]:
    rows = session.execute(
        select(
            Finding.incident_id,
            func.count(Finding.id),
            func.min(Finding.observed_at),
            func.max(Finding.observed_at),
        )
        .where(
            Finding.incident_id.in_(incident_ids),
            Finding.evidence[WHILE_DISMISSED].astext.is_(None),
        )
        .group_by(Finding.incident_id)
    )

    return {incident_id: _Seen(count, first, last) for incident_id, count, first, last in rows}


def facts_of(session: Session, incidents: Sequence[Incident]) -> Mapping[UUID, AlertFacts]:
    """Only of the alerts whose words are made here; the others keep the text they came with."""
    told = [incident for incident in incidents if incident.code is not None]

    if not told:
        return {}

    stretches = stretches_of(session, told)
    seen = _seen(session, [incident.id for incident in told])
    facts = {}

    for incident in told:
        times = seen.get(incident.id)
        facts[incident.id] = AlertFacts(
            code=AlertCode(incident.code or ""),
            evidence=incident.evidence,
            stretches=stretches[incident.id],
            first_seen_at=times.first_at if times else incident.first_observed_at,
            last_seen_at=times.last_at if times else incident.last_observed_at,
            seen_in=times.count if times else 1,
            is_closed=incident.resolved_at is not None,
            closed_by=incident.closed_by,
            not_watched_from=incident.not_watched_from,
            is_scripted=incident.is_scripted,
            has_print=incident.attempt_id is not None,
        )

    return facts


def reported_names(incident: Incident) -> AlertNames:
    """The names it was reported with."""
    named = {item["kind"]: item for item in incident.about if item["name"]}
    spool = named.get("spool")
    of_print = named.get("attempt")
    plate = named.get("plate")

    return AlertNames(
        print=incident.evidence.get(PRINT_NAME) or (of_print["name"] if of_print else None),
        spool=f"{spool['name']} {spool['code']}" if spool else None,
        plate=plate["name"] if plate else None,
    )


def retell(session: Session, incident: Incident) -> None:
    """Call it after every change, before the history or a page takes the title."""
    session.flush()
    facts = facts_of(session, [incident]).get(incident.id)

    if facts is None:
        return

    incident.title, incident.detail = words.words(facts, reported_names(incident))
    session.flush()
