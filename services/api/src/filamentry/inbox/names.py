"""What the things of an alert are called now, and finding alerts by those names (D7, "Names in
alerts" and "Search")."""

import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertNames, AlertRecord

# ASSUMPTION(inbox-printer-door): these two belong behind ``printer.service``, which is not this
# slice's to change. See the hand-over.
from filamentry.printer import alerting as printer
from filamentry.printer.alerting import PrintInAlert
from filamentry.spools import service as spools
from filamentry.spools.contracts import SpoolStock


@dataclass(frozen=True)
class Things:
    """The prints and spools of one page of alerts."""

    prints: Mapping[UUID, PrintInAlert]
    spools: Mapping[UUID, SpoolStock]

    def names_of(self, alert: AlertRecord) -> AlertNames:
        """As they are now; of what is gone, the name that the alert was reported with."""
        reported = {item.kind: item for item in alert.about if item.name}
        a_print = self.prints.get(alert.attempt_id) if alert.attempt_id else None
        spool = self.spools.get(alert.spool_id) if alert.spool_id else None
        old_print, old_spool = reported.get("attempt"), reported.get("spool")
        spool_name = None

        if spool is not None:
            spool_name = _with_code(spool.label, spool.code)
        elif old_spool is not None:
            spool_name = _with_code(old_spool.name, old_spool.code)

        return AlertNames(
            print=a_print.name if a_print else old_print.name if old_print else None,
            spool=spool_name,
            plate=reported["plate"].name if "plate" in reported else None,
        )


def _with_code(name: str | None, code: str | None) -> str:
    return " ".join(part for part in (name, code) if part)


def things_of(session: Session, found: Sequence[AlertRecord]) -> Things:
    return Things(
        prints=printer.prints_in_alerts(
            session, {alert.attempt_id for alert in found if alert.attempt_id}
        ),
        spools=_spools(session, {alert.spool_id for alert in found if alert.spool_id}),
    )


def _spools(session: Session, spool_ids: Collection[UUID]) -> dict[UUID, SpoolStock]:
    if not spool_ids:
        return {}

    return {stock.spool_id: stock for stock in spools.list_stock(session, sorted(spool_ids))}


# --- Search ---------------------------------------------------------------------------------------


def fold(text: str) -> str:
    """Without case and accents."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())

    return "".join(letter for letter in decomposed if not unicodedata.combining(letter))


def alerts_with_words(session: Session, text: str) -> list[UUID] | None:
    """The alerts in which every word is found: in its title or text, or in the name of its print,
    model, part or spool, or in the code of the spool. None: there is nothing to search for."""
    words = fold(text).split()

    if not words:
        return None

    texts = alerts.texts_for_search(session)
    prints = printer.names_for_search(session, {one.attempt_id for one in texts if one.attempt_id})
    stocks = _spools(session, {one.spool_id for one in texts if one.spool_id})
    found = []

    for one in texts:
        stock = stocks.get(one.spool_id) if one.spool_id else None
        names = prints.get(one.attempt_id, ()) if one.attempt_id else ()
        spool = _with_code(stock.label, stock.code) if stock else ""
        searched = fold(" ".join([one.title, one.text, *names, spool]))

        if all(word in searched for word in words):
            found.append(one.alert_id)

    return found
