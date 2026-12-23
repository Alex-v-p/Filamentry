"""A stand-in for the Centauri Carbon 2: a tiny MQTT broker and camera inside the test process.

It records every message the app publishes and speaks just enough MQTT 3.1.1 for one client.
All values are made up; nothing here was compared with a real printer.
"""

import json
import select
import socket
import struct
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import SecretStr

from filamentry.printer.cc2 import Cc2Observer
from filamentry.printer.cc2_link import Target
from filamentry.printer.cc2_protocol import CLIENT_ID, REGISTRATION_ID
from filamentry.printer.config import PrinterSettings

SERIAL = "SYNTHETIC0001"
ACCESS_CODE = "synthetic-code"

REQUEST_TOPIC = f"elegoo/{SERIAL}/{CLIENT_ID}/api_request"
RESPONSE_TOPIC = f"elegoo/{SERIAL}/{CLIENT_ID}/api_response"
REGISTER_TOPIC = f"elegoo/{SERIAL}/api_register"
REGISTERED_TOPIC = f"elegoo/{SERIAL}/{REGISTRATION_ID}/register_response"
STATUS_TOPIC = f"elegoo/{SERIAL}/api_status"

# Packet types
_CONNECT, _CONNACK, _PUBLISH, _SUBSCRIBE, _SUBACK = 1, 2, 3, 8, 9
_UNSUBSCRIBE, _UNSUBACK, _PINGREQ, _PINGRESP, _DISCONNECT = 10, 11, 12, 13, 14


def printing(**changes: Any) -> dict[str, Any]:
    """A full status in the middle of a print. ``changes`` replace whole sections."""
    return {
        "error_code": 0,
        "machine_status": {
            "status": 2,
            "sub_status": 2075,
            "exception_status": [],
            "progress": 45,
        },
        "print_status": {
            "filename": "bracket.gcode",
            "uuid": "00000000-0000-4000-8000-000000000001",
            "total_duration": 8000,
            "remaining_time_sec": 4400,
        },
        "extruder": {"temperature": 239.5},
        "heater_bed": {"temperature": 70},
    } | changes


def machine(status: Any, phase: Any = 0, progress: Any = 45) -> dict[str, Any]:
    return {"status": status, "sub_status": phase, "progress": progress, "exception_status": []}


def job(number: int) -> dict[str, Any]:
    """The "print_status" of one of several prints. Print 0 has no name yet."""
    return {
        "filename": f"part-{number}.gcode" if number else "",
        "uuid": f"00000000-0000-4000-8000-{number:012}" if number else "",
        "total_duration": 8000,
        "remaining_time_sec": 7900,
    }


def canvas(*statuses: int) -> dict[str, Any]:
    trays = [
        {
            "tray_id": index,
            "brand": "Synthetic",
            "filament_name": "PETG",
            "filament_color": "#112233",
            "status": status,
        }
        for index, status in enumerate(statuses)
    ]

    return {
        "error_code": 0,
        "canvas_info": {"canvas_list": [{"canvas_id": 0, "connected": 1, "tray_list": trays}]},
    }


@dataclass
class Published:
    topic: str
    payload: bytes
    flags: int

    @property
    def message(self) -> Any:
        return json.loads(self.payload)


@dataclass
class FakePrinter:
    """Change its fields to change what it answers. None means that it stays silent."""

    connect_code: int = 0
    registration: str | None = "ok"
    # Result per question; None: no answer.
    results: dict[int, dict[str, Any] | None] = field(
        default_factory=lambda: {
            1001: {"error_code": 0, "machine_model": "Centauri Carbon 2"},
            1002: printing(),
            2005: canvas(1, 2, 0, 7),
        }
    )
    # Said to whoever listens for any status, before a registration.
    announces: list[tuple[str, bool]] = field(default_factory=list)

    # Changes sent just before the next answer to a question, or to "register".
    pushes_before: dict[int | str, dict[str, Any]] = field(default_factory=dict)

    # Recorded
    published: list[Published] = field(default_factory=list)
    logins: list[tuple[str, str, str]] = field(default_factory=list)
    has_will: bool = False
    connections: int = 0
    goodbyes: int = 0
    # Published messages whose answer, if any, has been sent.
    handled: int = 0

    port: int = 0
    _connection: socket.socket | None = None
    _stopping: threading.Event = field(default_factory=threading.Event)

    def methods(self) -> list[int]:
        messages = [item.message for item in self.published if item.topic == REQUEST_TOPIC]

        return [message["method"] for message in messages if "method" in message]

    def wait_until_quiet(self) -> None:
        """Until the question about the channels, the last one of a look, has been answered."""
        deadline = time.monotonic() + 2

        while self.methods()[-1:] != [2005] or self.handled < len(self.published):
            assert time.monotonic() < deadline
            time.sleep(0.005)

    # Sending

    def send(self, topic: str, message: Any, *, retain: bool = False) -> None:
        payload = message if isinstance(message, bytes) else json.dumps(message).encode()
        name = topic.encode()
        body = struct.pack("!H", len(name)) + name + payload
        self.send_packet(_PUBLISH, body, flags=int(retain))

    def push(self, result: dict[str, Any], message_id: int = 1) -> None:
        self.send(STATUS_TOPIC, {"id": message_id, "method": 6000, "result": result})

    def send_packet(self, kind: int, body: bytes, flags: int = 0) -> None:
        self.send_raw(bytes([kind << 4 | flags]) + _length(len(body)) + body)

    def send_raw(self, data: bytes) -> None:
        assert self._connection is not None
        self._connection.sendall(data)

    # Receiving

    def serve(self, listener: socket.socket) -> None:
        while not self._stopping.is_set():
            if not select.select([listener], [], [], 0.05)[0]:
                continue

            connection, _ = listener.accept()

            # Small messages must leave at once, or tests would depend on network buffering.
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            with connection:
                self.connections += 1
                self._connection = connection
                self._talk(connection)

    def _talk(self, connection: socket.socket) -> None:
        while not self._stopping.is_set():
            if not select.select([connection], [], [], 0.05)[0]:
                continue

            try:
                packet = _read_packet(connection)

                if packet is None or not self._handle(*packet):
                    return
            except OSError:
                # The app hung up.
                return

    def _handle(self, kind: int, flags: int, body: bytes) -> bool:
        if kind == _CONNECT:
            self._login(body)
            self.send_packet(_CONNACK, bytes([0, self.connect_code]))
            return self.connect_code == 0

        if kind == _SUBSCRIBE:
            self.send_packet(_SUBACK, body[:2] + b"\x00")
            self._announce(body)
        elif kind == _UNSUBSCRIBE:
            self.send_packet(_UNSUBACK, body[:2])
        elif kind == _PINGREQ:
            self.send_packet(_PINGRESP, b"")
        elif kind == _PUBLISH:
            self._answer(flags, body)
        elif kind == _DISCONNECT:
            self.goodbyes += 1
            return False

        return True

    def _login(self, body: bytes) -> None:
        # Protocol name (6), level (1), flags (1), keep-alive (2), then the strings.
        self.has_will = bool(body[7] & 0b100)
        client_id, rest = _string(body[10:])
        user, rest = _string(rest)
        password, _ = _string(rest)
        self.logins.append((client_id, user, password))

    def _announce(self, body: bytes) -> None:
        if b"elegoo/+/api_status" in body:
            for topic, retain in self.announces:
                self.send(topic, {"id": 1, "method": 6000, "result": {}}, retain=retain)

    def _answer(self, flags: int, body: bytes) -> None:
        topic, payload = _string(body)
        self._reply(topic, payload, flags)
        self.handled += 1

    def _reply(self, topic: str, payload: bytes, flags: int) -> None:
        published = Published(topic, payload, flags)
        self.published.append(published)
        message = published.message
        question = "register" if topic == REGISTER_TOPIC else message.get("method")

        if question in self.pushes_before:
            self.push(self.pushes_before.pop(question))

        if topic == REGISTER_TOPIC and self.registration is not None:
            answer = {"client_id": CLIENT_ID, "error": self.registration}
            self.send(REGISTERED_TOPIC, answer)
        elif message.get("type") == "PING":
            self.send(RESPONSE_TOPIC, {"type": "PONG"})
        elif "method" in message and self.results.get(message["method"]) is not None:
            method = message["method"]
            result = self.results[method]
            self.send(RESPONSE_TOPIC, {"id": message["id"], "method": method, "result": result})

    def stop(self) -> None:
        self._stopping.set()


def _length(size: int) -> bytes:
    encoded = bytearray()

    while True:
        size, digit = divmod(size, 128)
        encoded.append(digit | (128 if size else 0))

        if not size:
            return bytes(encoded)


def _string(data: bytes) -> tuple[str, bytes]:
    size = struct.unpack("!H", data[:2])[0]

    return data[2 : 2 + size].decode(), data[2 + size :]


def _read_exactly(connection: socket.socket, size: int) -> bytes | None:
    data = b""

    while len(data) < size:
        chunk = connection.recv(size - len(data))

        if not chunk:
            return None

        data += chunk

    return data


def _read_packet(connection: socket.socket) -> tuple[int, int, bytes] | None:
    first = _read_exactly(connection, 1)
    size = 0
    shift = 0

    if first is None:
        return None

    while True:
        digit = _read_exactly(connection, 1)

        if digit is None:
            return None

        size |= (digit[0] & 127) << shift
        shift += 7

        if not digit[0] & 128:
            break

    body = _read_exactly(connection, size) if size else b""

    return None if body is None else (first[0] >> 4, first[0] & 15, body)


@contextmanager
def running(printer: FakePrinter) -> Iterator[FakePrinter]:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        printer.port = listener.getsockname()[1]
        thread = threading.Thread(target=printer.serve, args=(listener,), daemon=True)
        thread.start()

        try:
            yield printer
        finally:
            printer.stop()
            thread.join(timeout=5)


@pytest.fixture
def fake_printer() -> Iterator[FakePrinter]:
    with running(FakePrinter()) as printer:
        yield printer


def target_of(port: int, *, serial: str | None = SERIAL, camera_port: int = 9) -> Target:
    return Target(
        host="127.0.0.1",
        access_code=SecretStr(ACCESS_CODE),
        serial=serial,
        mqtt_port=port,
        camera_port=camera_port,
        timeout_s=1,
    )


def observer_of(
    printer: FakePrinter, *, serial: str | None = SERIAL, **settings: Any
) -> Cc2Observer:
    # Every look asks for a full status, unless the test wants to see a change by itself.
    chosen = {"cc2_refresh_s": 0.0001, "poll_s": 1} | settings

    return Cc2Observer(
        target_of(printer.port, serial=serial), PrinterSettings().model_copy(update=chosen)
    )
