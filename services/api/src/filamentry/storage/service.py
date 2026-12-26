"""Public functions of the storage module. For the worker only: no other module calls storage."""

from filamentry.storage.health import report_parts

__all__ = ["report_parts"]
