"""Entry point: read one stored file in a separate, limited process."""

from pathlib import Path

from filamentry.imports.parsing.types import ParsedFile, ParseLimits


def read_file(
    path: Path, original_name: str, output_dir: Path, limits: ParseLimits | None = None
) -> ParsedFile:
    """Parses ``path`` in a killable child process and writes derived files to ``output_dir``.

    The contents decide the format; ``original_name`` is only a hint. Raises ``ParseRefused`` for
    a file that is unsafe, damaged beyond use, too large, too slow, or that crashes the reader.
    """
    raise NotImplementedError("B4a")
