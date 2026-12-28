"""Removing the demo data as a whole: what goes, what stays, and doing it (D9, "Removing").

It never deletes or changes anything of the owner. Every module takes away only its own rows that
are marked as demo. The three things of the owner that can't stay without a sample (what was added
to a sample model or spool, and a plan that holds a sample model) are listed first, and the removal
has to send back the ``seen`` value of that list: nothing goes that wasn't shown.
"""

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.ai import demo_removal as ai
from filamentry.alerts import demo_removal as alerts
from filamentry.alerts import service as alerts_service
from filamentry.core.clock import utc_now
from filamentry.core.demo_port import stop_recording
from filamentry.core.errors import ConflictError
from filamentry.demo import history
from filamentry.demo.data import fixed_id
from filamentry.demo.library_data import ARCHIVED, MODELS
from filamentry.demo.models import DemoStateRow
from filamentry.demo.state import DemoStatus, lock_demo, lock_row, made_by_loading, mark_removed
from filamentry.imports import demo_removal as imports
from filamentry.library import demo_removal as library
from filamentry.library import service as library_service
from filamentry.planner import service as planner
from filamentry.printer import demo_removal as printer
from filamentry.printer import service as printer_service
from filamentry.spools import demo_removal as spools


@dataclass(frozen=True)
class AddedByOwner:
    """Something of the owner on a sample, or a plan with a sample in it. It goes too."""

    kind: str  # "model", "spool" or "plan"
    # Of the sample. A spool with its code: "White W-02".
    name: str
    files: int = 0
    revisions: int = 0
    estimates: int = 0
    tags: int = 0
    links: int = 0
    weighings: int = 0
    has_note: bool = False
    has_price: bool = False


@dataclass(frozen=True)
class DemoRemoval:
    # Goes away
    models: int
    archived_models: int
    spools: int
    has_sample_plan: bool
    prints: int
    logged_prints: int
    alerts: int
    has_sample_hours: bool
    # Stays
    own_models: int
    own_spools: int
    own_prints: int
    has_own_hours: bool
    # Of the owner, and goes along
    added: tuple[AddedByOwner, ...] = field(default=())

    @property
    def seen(self) -> str:
        """Changes when anything about the owner's own things in this list does. The recorded
        printer adds prints and alerts by itself, which is no reason to ask again."""
        shown = asdict(self)

        for by_itself in ("prints", "alerts"):
            del shown[by_itself]

        return hashlib.sha256(repr(sorted(shown.items())).encode()).hexdigest()


def preview(session: Session) -> DemoRemoval:
    """What removing would do now. Changes nothing."""
    row = session.get(DemoStateRow, 1)

    return _preview(session, _loaded_since(row))


def remove(session: Session, seen: str) -> None:
    """All of it in the caller's transaction: stopping halfway leaves everything as it was."""
    lock_demo(session)
    row = lock_row(session)
    since = _loaded_since(row)
    printer_ids = _lock_everything(session)
    shown = _preview(session, since)

    if shown.seen != seen:
        raise ConflictError(
            "Something of yours changed meanwhile. Look at the list again.", code="demo_changed"
        )

    made = made_by_loading(row)

    # The planner frees what is reserved while the spools and the models are still there. Then
    # whoever asks the printer module which prints are demo, then the ledger, then the prints.
    planner.remove_demo(session)
    print_ids = printer.demo_print_ids(session)
    ai.remove_demo(session)

    # A plan of the owner's own was on the clock of the recording too, and its visits with it.
    for printer_id in printer_ids:
        alerts_service.stop_watching_visits(session, printer_id, utc_now())

    alerts.remove_demo(session, print_ids, printer_ids)
    still_named = spools.remove_demo(session, printer_ids)
    printer.remove_demo(session, printer_ids, still_named=still_named)

    # The owner's own prints of a sample model keep the names of what they were of.
    revisions = library.demo_revisions(session)
    printer_service.keep_names(
        session, [one for of_model in revisions.values() for one in of_model]
    )
    still_used = imports.remove_demo(session, revisions)
    library.remove_demo(session, made, still_used=still_used)

    mark_removed(session)
    history.record_removed(session, shown.models, shown.spools)


def _lock_everything(session: Session) -> list[UUID]:
    """Before the list is compared: what the owner is saving now is stored first and then shows in
    it, and what he saves next waits until the removal is done.

    In the order of docs/architecture/README.md, "Lock order". Returns the demo printers.
    """
    # The worker brings no new demo print from here on.
    stop_recording(session)
    planned_run_ids = planner.lock_for_removal(session)
    printer_ids = printer.lock_demo_printers(session)
    printer.lock_prints_and_spools(session, planned_run_ids, spools.sample_spool_ids(session))

    imports.lock_files(session, library.demo_model_ids(session))
    library.lock_demo_models(session)
    imports.lock_sample_plates(session, library.demo_revisions(session))

    # What was read before a lock can be old by now.
    session.flush()
    session.expire_all()

    return printer_ids


def _loaded_since(row: DemoStateRow | None) -> datetime:
    if row is not None and row.state == DemoStatus.LOADING:
        raise ConflictError(
            "The demo data is still being loaded. Remove it when that is done.",
            code="demo_is_loading",
        )

    if row is None or row.loaded_at is None:
        raise ConflictError("There is no demo data to remove.", code="demo_not_loaded")

    return row.loaded_at


def _preview(session: Session, since: datetime) -> DemoRemoval:
    models = library.count_demo(session)
    of_spools = spools.count_demo(session)
    prints = printer.count_demo(session)
    plans = planner.count_plans(session)
    hours = planner.count_demo(session)

    return DemoRemoval(
        models=models.models,
        archived_models=models.archived,
        spools=of_spools.spools,
        has_sample_plan=plans.has_sample_plan,
        prints=prints.prints,
        logged_prints=prints.logged_by_owner,
        alerts=alerts.count_demo(session),
        has_sample_hours=hours.has_sample_hours or hours.sample_dates > 0,
        own_models=models.own_models,
        own_spools=of_spools.own_spools,
        own_prints=prints.own_prints,
        has_own_hours=hours.has_own_hours,
        added=(
            *_plan_with_samples(session, plans.samples_in_it),
            *_added_to_models(session, since),
            *_added_to_spools(session, since),
        ),
    )


def _plan_with_samples(session: Session, model_ids: tuple[UUID, ...]) -> list[AddedByOwner]:
    names = sorted(one.name for one in library_service.model_summaries(session, list(model_ids)))

    return [AddedByOwner(kind="plan", name=name) for name in names]


def _added_to_models(session: Session, since: datetime) -> list[AddedByOwner]:
    notes = {fixed_id(f"model:{one.key}"): one.notes for one in (*MODELS, *ARCHIVED)}
    added = {one.model_id: one for one in library.added_by_owner(session, since, notes)}
    estimates = imports.estimates_added_by_owner(
        session, list(library.demo_revisions(session)), since
    )
    summaries = library_service.model_summaries(session, sorted({*added, *estimates}))
    found = []

    for model in sorted(summaries, key=lambda one: (one.name.lower(), one.id)):
        own = added.get(model.id)
        found.append(
            AddedByOwner(
                kind="model",
                name=model.name,
                files=own.files if own else 0,
                revisions=own.revisions if own else 0,
                estimates=estimates.get(model.id, 0),
                tags=own.tags if own else 0,
                links=own.links if own else 0,
                has_note=own.has_note if own else False,
            )
        )

    return found


def _added_to_spools(session: Session, since: datetime) -> list[AddedByOwner]:
    return [
        AddedByOwner(
            kind="spool",
            name=f"{one.label} {one.code}",
            weighings=one.weighings,
            has_note=one.has_note,
            has_price=one.has_price,
        )
        for one in spools.added_by_owner(session, since)
    ]
