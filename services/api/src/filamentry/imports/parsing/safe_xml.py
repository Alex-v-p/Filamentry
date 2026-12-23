"""Streams untrusted XML with expat: no tree is built and no DTD or entity is accepted."""

from collections.abc import Callable
from typing import Protocol
from xml.parsers import expat

from filamentry.imports.parsing.types import ParseLimits, ParseRefused

# Element names arrive as "namespace localname"; readers only care about the local name.
StartHandler = Callable[[str, dict[str, str]], None]
EndHandler = Callable[[str], None]
TextHandler = Callable[[str], None]


class Readable(Protocol):
    def read(self, size: int = ...) -> bytes: ...


class XmlBudget:
    """One byte budget for all XML parts of a file."""

    def __init__(self, limits: ParseLimits) -> None:
        self.max_depth = limits.max_xml_depth
        self._remaining_bytes = limits.max_xml_bytes

    def count(self, size: int) -> None:
        self._remaining_bytes -= size

        if self._remaining_bytes < 0:
            raise ParseRefused("xml_too_large", "The description inside the file is too large.")


def _refuse_declaration(*_: object) -> None:
    raise ParseRefused(
        "unsafe_xml", "The file declares XML definitions or entities, so it was not read."
    )


def local_name(name: str) -> str:
    return name.rpartition(" ")[2]


def stream_xml(
    source: Readable,
    budget: XmlBudget,
    on_start: StartHandler,
    on_end: EndHandler | None = None,
    on_text: TextHandler | None = None,
) -> None:
    parser = expat.ParserCreate(namespace_separator=" ")
    depth = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal depth
        depth += 1

        if depth > budget.max_depth:
            raise ParseRefused(
                "xml_too_deep", "The description inside the file is nested too deep."
            )

        on_start(local_name(name), attributes)

    def end(name: str) -> None:
        nonlocal depth
        depth -= 1

        if on_end is not None:
            on_end(local_name(name))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.StartDoctypeDeclHandler = _refuse_declaration
    parser.EntityDeclHandler = _refuse_declaration
    parser.ExternalEntityRefHandler = _refuse_declaration  # type: ignore[assignment]

    if on_text is not None:
        parser.CharacterDataHandler = on_text

    try:
        while chunk := source.read(64 * 1024):
            budget.count(len(chunk))
            parser.Parse(chunk, False)

        parser.Parse(b"", True)
    except expat.ExpatError, LookupError, UnicodeError:
        raise ParseRefused(
            "damaged_xml", "The file is damaged: a description inside it cannot be read."
        ) from None
