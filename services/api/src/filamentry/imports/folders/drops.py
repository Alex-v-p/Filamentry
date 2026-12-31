"""Which new files of one check belong together, like files that are dropped together."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from uuid import UUID

from filamentry.core.ids import new_id
from filamentry.imports.folders.names import stem_of


@dataclass
class Drops:
    """New files in one folder with the same name stem are one group."""

    ids: dict[tuple[str, str], UUID] = field(default_factory=dict)

    def resume(self, path: str, drop_id: UUID) -> None:
        key = (str(PurePosixPath(path).parent), stem_of(path))
        self.ids.setdefault(key, drop_id)

    def id_for(self, path: str, is_known_name: Callable[[str], bool]) -> UUID:
        """``is_known_name``: whether a model is called like this. Then every file is an import of
        its own, and the next one is compared again after the first was answered."""
        stem = stem_of(path)
        key = (str(PurePosixPath(path).parent), stem)
        known = self.ids.get(key)

        if known is not None and not is_known_name(stem):
            return known

        drop_id = new_id()
        self.ids[key] = drop_id

        return drop_id
