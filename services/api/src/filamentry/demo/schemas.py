"""Request and response shapes of the demo routes."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from filamentry.demo.state import DemoStatus


class PrinterBesideDemo(StrEnum):
    """What becomes of the printer when the demo data is loaded or removed."""

    # The recorded demo: loading turns it on, removing turns it off.
    RECORDING = "recording"
    # An own printer stays connected and watched.
    OWN = "own"
    # There is no recording here, so it stays off.
    NONE = "none"


class DemoOut(BaseModel):
    state: DemoStatus
    # While loading: "6 of 13".
    models_done: int
    models_total: int
    spools_total: int
    # Why the last load failed. Null: it didn't.
    problem: str | None
    # After loading: what is different because something of the owner was in the way.
    differences: list[str]
    printer: PrinterBesideDemo


class AddedByOwnerOut(BaseModel):
    """Something of the owner that can't stay without the sample it is on, so it goes too."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["model", "spool", "plan"]
    # Of the sample. A spool with its code.
    name: str
    files: int
    revisions: int
    estimates: int
    tags: int
    links: int
    weighings: int
    has_note: bool
    has_price: bool


class DemoRemovalOut(BaseModel):
    """What removing the demo data takes away and what stays, with real numbers."""

    model_config = ConfigDict(from_attributes=True)

    # To send back with the removal: it is refused when something of the owner changed since.
    seen: str

    models: int
    archived_models: int
    spools: int
    has_sample_plan: bool
    prints: int
    logged_prints: int
    alerts: int
    has_sample_hours: bool

    own_models: int
    own_spools: int
    own_prints: int
    has_own_hours: bool

    added: list[AddedByOwnerOut]
    printer: PrinterBesideDemo


class RemoveDemoRequest(BaseModel):
    seen: str
