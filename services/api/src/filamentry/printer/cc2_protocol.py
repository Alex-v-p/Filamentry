"""What may be sent to a Centauri Carbon 2, and how its answers are read.

On this printer a status question travels over the same MQTT topic as "start" and "stop"; only a
number differs. ``Cc2Request`` is therefore the complete list of what the app can say. An enum
with members cannot be extended, and only its members can be encoded.

Written from ELEGOO's public elegoo-link source and the community's protocol notes (elegoo-
homeassistant, docs/CC2_PROTOCOL.md). Nothing was tested on a real printer.
"""

import json
import math
import re
from dataclasses import dataclass
from enum import Enum, unique
from typing import Any, assert_never

MAX_MESSAGE_BYTES = 256 * 1024
MAX_TEXT_LENGTH = 200

# ASSUMPTION(cc2-client-id): the printer accepts any number after "1_PC_", as elegoo-link uses.
# Its own numbers run from 1000 to 9999, so this one never takes over a slicer's connection.
# It is fixed: a restart takes back the app's own place instead of occupying another one.
CLIENT_ID = "1_PC_0417"
REGISTRATION_ID = f"{CLIENT_ID}_req"

STATUS_PUSH = 6000

_SERIAL = re.compile(r"[A-Za-z0-9_-]{4,64}")


class ProviderDataError(Exception):
    """The printer's answer did not have the expected shape."""


@unique
class Cc2Request(Enum):
    """Everything the app can say to the printer. None of it carries a parameter."""

    REGISTER = "register"
    PING = "PING"
    ATTRIBUTES = 1001
    STATUS = 1002
    CHANNELS = 2005


@dataclass(frozen=True)
class Topics:
    """The MQTT topics of one printer. ``serial`` is checked, so it cannot name another topic."""

    serial: str

    def __post_init__(self) -> None:
        if not is_serial(self.serial):
            raise ProviderDataError

    @property
    def register(self) -> str:
        return f"elegoo/{self.serial}/api_register"

    @property
    def registered(self) -> str:
        return f"elegoo/{self.serial}/{REGISTRATION_ID}/register_response"

    @property
    def request(self) -> str:
        return f"elegoo/{self.serial}/{CLIENT_ID}/api_request"

    @property
    def response(self) -> str:
        return f"elegoo/{self.serial}/{CLIENT_ID}/api_response"

    @property
    def status(self) -> str:
        return f"elegoo/{self.serial}/api_status"


ANY_STATUS_TOPIC = "elegoo/+/api_status"


def is_serial(text: str) -> bool:
    return _SERIAL.fullmatch(text) is not None


def serial_in(topic: str) -> str | None:
    """The serial number in a status topic, when it is one."""
    parts = topic.split("/")

    if len(parts) != 3 or parts[0] != "elegoo" or parts[2] != "api_status":
        return None

    return parts[1] if is_serial(parts[1]) else None


def encode(request: Cc2Request, topics: Topics, message_id: int) -> tuple[str, str]:
    """The topic and payload of a request. Refuses anything that is not on the list."""
    # Not isinstance or ==: a look-alike must not pass either.
    if type(request) is not Cc2Request:
        raise TypeError("Only a request from the closed list can be sent to a printer.")

    match request:
        case Cc2Request.REGISTER:
            message: dict[str, Any] = {"client_id": CLIENT_ID, "request_id": REGISTRATION_ID}
            return topics.register, json.dumps(message)

        case Cc2Request.PING:
            return topics.request, json.dumps({"type": "PING"})

        case Cc2Request.ATTRIBUTES | Cc2Request.STATUS | Cc2Request.CHANNELS:
            message = {"id": message_id, "method": request.value, "params": {}}
            return topics.request, json.dumps(message)

        case _:
            assert_never(request)


@dataclass(frozen=True)
class Answer:
    """One message from the printer, with only its envelope checked."""

    method: int
    message_id: int | None
    error_code: int | None
    result: dict[str, Any]


def _refuse_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def decode_object(payload: bytes | bytearray) -> dict[str, Any]:
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ProviderDataError

    try:
        message = json.loads(payload, parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as error:
        raise ProviderDataError from error

    if not isinstance(message, dict):
        raise ProviderDataError

    return message


def decode_answer(payload: bytes | bytearray) -> Answer | None:
    """None for a message that answers no question, such as PONG."""
    message = decode_object(payload)
    method = whole_number(message.get("method"))

    if method is None:
        return None

    # Without a result there is no error code either, so this never passes as a good answer.
    received = message.get("result")
    result = received if isinstance(received, dict) else {}

    return Answer(
        method=method,
        message_id=whole_number(message.get("id")),
        error_code=whole_number(result.get("error_code")),
        result=result,
    )


# Strict readers: another type, or a value out of range, is unknown. It is never 0 or "".


def whole_number(value: object, low: int = 0, high: int = 2**31) -> int | None:
    if type(value) is not int or not low <= value <= high:
        return None

    return value


def number(value: object, low: float, high: float) -> float | None:
    # In Python true and false are numbers too; here they are not.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None

    # Compared before converting: a huge whole number does not fit in a float.
    if not low <= value <= high or not math.isfinite(value):
        return None

    return float(value)


def text(value: object) -> str | None:
    """Printable text of a bounded length."""
    if not isinstance(value, str):
        return None

    printable = "".join(character for character in value if character.isprintable()).strip()

    return printable[:MAX_TEXT_LENGTH] or None
