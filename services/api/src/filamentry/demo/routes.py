"""Routes of the demo module: is the demo data there, load it, and remove it as a whole."""

from fastapi import APIRouter
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.settings import get_settings
from filamentry.demo import service
from filamentry.demo.schemas import (
    DemoOut,
    DemoRemovalOut,
    PrinterBesideDemo,
    RemoveDemoRequest,
)
from filamentry.demo.spool_data import SPOOLS

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("")
def get_demo(session: SessionDep) -> DemoOut:
    return _demo_out(session)


@router.post("/load")
def load(session: SessionDep, key: IdempotencyKey) -> DemoOut:
    """Starts in the background. ``GET /demo`` says how far it is, and whether it worked."""

    def change() -> DemoOut:
        service.request_load(session)

        return _demo_out(session)

    return run_once(
        session, scope="demo.load", key=key, request={}, result_type=DemoOut, operation=change
    )


@router.get("/removal")
def get_removal(session: SessionDep) -> DemoRemovalOut:
    shown = service.preview(session)

    return DemoRemovalOut.model_validate(
        {
            **{
                name: getattr(shown, name)
                for name in DemoRemovalOut.model_fields
                if name != "printer"
            },
            "printer": _printer(session),
        }
    )


@router.post("/removal")
def remove(body: RemoveDemoRequest, session: SessionDep, key: IdempotencyKey) -> DemoOut:
    """All of it, or nothing. Refused when the list that the owner saw isn't true any more."""

    def change() -> DemoOut:
        service.remove(session, body.seen)

        return _demo_out(session)

    return run_once(
        session, scope="demo.remove", key=key, request=body, result_type=DemoOut, operation=change
    )


def _demo_out(session: Session) -> DemoOut:
    now = service.read_progress(session)

    return DemoOut(
        state=now.status,
        models_done=now.models_done,
        models_total=now.models_total,
        spools_total=len(SPOOLS),
        problem=now.problem,
        differences=list(now.differences),
        printer=_printer(session),
    )


def _printer(session: Session) -> PrinterBesideDemo:
    if alerts.printer_source(session) is PrinterSource.CC2:
        return PrinterBesideDemo.OWN

    # Also while it is off because the demo data isn't loaded.
    return PrinterBesideDemo.RECORDING if get_settings().replay_url else PrinterBesideDemo.NONE
