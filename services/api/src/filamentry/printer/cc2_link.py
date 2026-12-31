"""One MQTT connection to a Centauri Carbon 2, without a thread of its own.

The observation loop holds the database lock and calls in every few seconds; everything that
arrived in between is read then. Nothing here retries: the caller decides when to try again.
"""

import re
import select
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NoReturn

import httpx
from paho.mqtt.client import (
    Client,
    ConnectFlags,
    MQTTMessage,
)
from paho.mqtt.enums import CallbackAPIVersion, MQTTErrorCode
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode
from pydantic import SecretStr

from filamentry.core.signals import SignalState
from filamentry.printer.cc2_protocol import (
    ANY_STATUS_TOPIC,
    CLIENT_ID,
    MAX_MESSAGE_BYTES,
    Answer,
    Cc2Request,
    Topics,
    decode_answer,
    decode_object,
    encode,
    serial_in,
)
from filamentry.printer.contracts import ConnectionProblem, ProviderDataError

# ASSUMPTION(cc2-login): the user name is always "elegoo", the password is the access code.
_USER_NAME = "elegoo"

# ASSUMPTION(cc2-heartbeat): one PING per 10 s; the printer drops a client after 65 s without.
_HEARTBEAT_S = 10

# Room for the topic and header around the largest accepted message.
_MAX_PACKET_BYTES = MAX_MESSAGE_BYTES + 1024
# A printer that keeps talking must not hold up the loop.
_MAX_PACKETS_PER_READ = 500

_BAD_LOGIN = {"Bad user name or password", "Not authorized"}

_HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


class LinkError(httpx.TransportError):
    """The connection failed. An httpx error, because the observation loop knows how to name it."""


class LinkTimeout(httpx.TimeoutException):
    """The printer did not answer in time."""


class Refused(Exception):
    """The printer, or the installation, says no. ``reason`` is shown: no address or code in it."""

    def __init__(
        self,
        state: SignalState,
        reason: str,
        problem: ConnectionProblem = ConnectionProblem.REFUSED,
    ) -> None:
        super().__init__(reason)
        self.state = state
        self.reason = reason
        self.problem = problem


@dataclass(frozen=True)
class Target:
    """Where the printer is. Address, code and serial stay out of every representation."""

    host: str = field(repr=False)
    access_code: SecretStr = field(repr=False)
    serial: str | None = field(repr=False)
    mqtt_port: int
    camera_port: int
    timeout_s: float


def is_host(host: str) -> bool:
    """A bare host name or IPv4 address: no scheme, port, path or credentials."""
    return _HOST.fullmatch(host) is not None


class _ObservingClient(Client):
    """The MQTT library with its general send functions closed. ``ask`` is the only way out."""

    def __init__(self) -> None:
        super().__init__(
            CallbackAPIVersion.VERSION2, client_id=CLIENT_ID, reconnect_on_failure=False
        )

    def publish(self, *_: Any, **__: Any) -> NoReturn:
        raise PermissionError("Only listed requests can be sent to a printer.")

    def will_set(self, *_: Any, **__: Any) -> NoReturn:
        # A will is a message that the printer's broker would send for the app later on.
        raise PermissionError("Only listed requests can be sent to a printer.")

    def ask(self, request: Cc2Request, topics: Topics, message_id: int) -> None:
        topic, payload = encode(request, topics, message_id)

        if (
            super().publish(topic, payload, qos=0, retain=False).rc
            != MQTTErrorCode.MQTT_ERR_SUCCESS
        ):
            raise LinkError("Sending failed.")

    def _handle_publish(self) -> MQTTErrorCode:
        """Every subscription asks for delivery without receipts. The library would keep a message
        that wants one until the printer releases it, without a limit: end the connection."""
        quality_of_service = (self._in_packet["command"] & 0b0110) >> 1

        if quality_of_service > 0:
            return MQTTErrorCode.MQTT_ERR_PROTOCOL

        return super()._handle_publish()

    def _sock_recv(self, bufsize: int) -> bytes:
        """The library asks for the announced packet size here: refuse before it is collected."""
        if bufsize > _MAX_PACKET_BYTES:
            raise ConnectionAbortedError("The announced message is too large.")

        return super()._sock_recv(bufsize)


class Cc2Link:
    """Registered with the printer between ``open`` and ``close``."""

    def __init__(self, target: Target, on_answer: Callable[[Answer], None]) -> None:
        self._target = target
        self._on_answer = on_answer
        self._topics = Topics(target.serial) if target.serial else None
        self._client = _ObservingClient()
        self._client.username_pw_set(_USER_NAME, target.access_code.get_secret_value())
        self._client.connect_timeout = target.timeout_s
        self._client.on_connect = self._note_connected
        self._client.on_message = self._note_message
        self._login: ReasonCode | None = None
        self._registration: str | None = None
        self._inbox: list[MQTTMessage] = []
        self._last_message_id = 0
        self._last_ping: float | None = None
        self._has_unreadable_answer = False
        # The printer sent something unreadable since this connection was made.
        self.has_skipped = False

    def open(self) -> None:
        try:
            self._connect()
            topics = self._find_topics()
            self._register(topics)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        """Says goodbye, so that the printer frees the place at once."""
        self._last_ping = None
        self._client.disconnect()

    def ask(self, request: Cc2Request) -> int:
        """Sends one listed request and returns the number its answer will carry."""
        if self._topics is None:
            raise LinkError("Not connected.")

        if request is Cc2Request.STATUS:
            self._has_unreadable_answer = False

        self._last_message_id += 1
        self._client.ask(request, self._topics, self._last_message_id)

        return self._last_message_id

    def read(self) -> None:
        """Handles what has arrived, without waiting, and keeps the connection alive."""
        for _ in range(_MAX_PACKETS_PER_READ):
            if not self._has_data():
                break

            self._step(0)

        # Also when nothing arrived: this keeps the MQTT connection itself alive.
        self._step(0)
        now = time.monotonic()

        if self._last_ping is None or now - self._last_ping >= _HEARTBEAT_S:
            self.ask(Cc2Request.PING)
            self._last_ping = now

    def wait_for[T](self, find: Callable[[], T | None]) -> T:
        """Keeps reading until ``find`` finds something."""
        deadline = time.monotonic() + self._target.timeout_s

        while (found := find()) is None:
            remaining_s = deadline - time.monotonic()

            if remaining_s <= 0:
                # Which question it answered cannot be read, but this one got no other answer.
                if self._has_unreadable_answer:
                    raise ProviderDataError

                raise LinkTimeout("No answer in time.")

            self._step(min(remaining_s, 0.5))

        return found

    # Opening

    def _connect(self) -> None:
        try:
            self._client.connect(self._target.host, self._target.mqtt_port)
        except TimeoutError:
            # Without the original error: its text can hold the address.
            raise LinkTimeout("No connection in time.") from None
        except OSError, ValueError:
            raise LinkError("No connection.") from None

        login = self.wait_for(lambda: self._login)

        if login.getName() in _BAD_LOGIN:
            raise Refused(SignalState.PERMISSION_DENIED, "The printer refused the access code.")

        if login.is_failure:
            raise Refused(SignalState.UNAVAILABLE, "The printer refused the connection.")

    def _find_topics(self) -> Topics:
        """The serial number is part of every topic. Without one in the settings: listen for it.

        ASSUMPTION(cc2-serial): the printer lets a client listen to "elegoo/+/api_status" and
        sends status there before a registration.
        """
        if self._topics is not None:
            return self._topics

        self._client.subscribe(ANY_STATUS_TOPIC)

        try:
            topics = self.wait_for(lambda: self._topics)
        except LinkTimeout:
            raise Refused(
                SignalState.UNAVAILABLE,
                "The printer did not tell its serial number. Set it in the installation settings.",
            ) from None

        self._client.unsubscribe(ANY_STATUS_TOPIC)

        return topics

    def _register(self, topics: Topics) -> None:
        for topic in (topics.registered, topics.response, topics.status):
            self._client.subscribe(topic)

        self.ask(Cc2Request.REGISTER)
        outcome = self.wait_for(lambda: self._registration)

        if outcome == "ok":
            return

        if "too many clients" in outcome:
            raise Refused(
                SignalState.UNAVAILABLE,
                "All connection places of the printer are in use. The app tries again later.",
                ConnectionProblem.NO_FREE_CONNECTION,
            )

        raise Refused(SignalState.UNAVAILABLE, "The printer refused the registration.")

    # Receiving

    def _has_data(self) -> bool:
        connection = self._client.socket()

        return connection is not None and bool(select.select([connection], [], [], 0)[0])

    def _step(self, timeout_s: float) -> None:
        result = self._client.loop(timeout_s)
        # Handled here and not in the library's callback, which holds its lock.
        messages, self._inbox = self._inbox, []

        for message in messages:
            self._receive(message)

        # A refused login also ends the connection; that is not a lost one.
        login_refused = self._login is not None and self._login.is_failure

        if result != MQTTErrorCode.MQTT_ERR_SUCCESS and not login_refused:
            raise LinkError("The connection was lost.")

    def _note_connected(
        self,
        client: Client,
        userdata: Any,
        flags: ConnectFlags,
        reason: ReasonCode,
        properties: Properties | None,
    ) -> None:
        self._login = reason

    def _note_message(self, client: Client, userdata: Any, message: MQTTMessage) -> None:
        self._inbox.append(message)

    def _receive(self, message: MQTTMessage) -> None:
        try:
            topic = message.topic
        except UnicodeDecodeError:
            self.has_skipped = True
            return

        if self._topics is None:
            serial = serial_in(topic)
            self._topics = Topics(serial) if serial else None
            return

        # A retained message can be of any age, so it says nothing about now.
        if message.retain:
            return

        if topic == self._topics.registered:
            self._read_registration(message.payload)
        elif topic in (self._topics.response, self._topics.status):
            self._read_answer(message.payload, is_reply=topic == self._topics.response)

    def _read_answer(self, payload: bytes | bytearray, *, is_reply: bool) -> None:
        try:
            answer = decode_answer(payload)
        except ProviderDataError:
            # One odd message must not cost the connection, or the app would keep registering.
            self.has_skipped = True
            self._has_unreadable_answer = self._has_unreadable_answer or is_reply
            return

        if answer is not None:
            self._on_answer(answer)

    def _read_registration(self, payload: bytes | bytearray) -> None:
        response = decode_object(payload)

        if response.get("client_id") == CLIENT_ID:
            self._registration = str(response.get("error", "fail"))
