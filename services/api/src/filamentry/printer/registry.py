"""Which printers exist, from the settings. A new provider adds one module and one line here."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from filamentry.core.settings import Settings
from filamentry.printer import replay
from filamentry.printer.cc2 import cc2_printers
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import PrinterObserver, ProviderDescription


@dataclass(frozen=True)
class PrinterSpec:
    """One configured printer. ``key`` is stable and never an address or serial."""

    key: str
    description: ProviderDescription
    # Gets the provider state stored for this printer.
    connect: Callable[[dict[str, Any]], PrinterObserver]


type ProviderFactory = Callable[[Settings, PrinterSettings], list[PrinterSpec]]


def replay_printers(settings: Settings, printer_settings: PrinterSettings) -> list[PrinterSpec]:
    if not settings.replay_url:
        return []

    url = settings.replay_url

    def bench(state: dict[str, Any]) -> replay.ReplayBench:
        return replay.ReplayBench(replay._client(url, printer_settings), printer_settings, state)

    def basic(state: dict[str, Any]) -> replay.ReplayBasic:
        return replay.ReplayBasic(replay._client(url, printer_settings))

    return [
        PrinterSpec("replay-bench", replay.BENCH_DESCRIPTION, bench),
        PrinterSpec("replay-basic", replay.BASIC_DESCRIPTION, basic),
    ]


PROVIDERS: tuple[ProviderFactory, ...] = (replay_printers, cc2_printers)


def configured_printers(settings: Settings, printer_settings: PrinterSettings) -> list[PrinterSpec]:
    return [spec for factory in PROVIDERS for spec in factory(settings, printer_settings)]
