"""Public functions of the demo module. Only ``auth`` calls it, for the choice at setup."""

from filamentry.demo.loading import load, request_load
from filamentry.demo.removal import preview, remove
from filamentry.demo.state import DemoProgress, DemoStatus, read_progress

__all__ = [
    "DemoProgress",
    "DemoStatus",
    "load",
    "preview",
    "read_progress",
    "remove",
    "request_load",
]
