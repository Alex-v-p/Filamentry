"""One picture at a time from the printer's camera. GET only, and no access code is sent.

Each picture uses its own short connection, so the printer's few camera places are free in
between. Every viewer sees the picture that the app stored; none of them reaches the printer.

ASSUMPTION(cc2-camera): any GET on the camera port answers with an endless multipart JPEG stream,
without a password.
"""

import hashlib
import logging
import re
import time

import httpx

from filamentry.core.clock import utc_now
from filamentry.printer.cc2_link import LinkTimeout, Target
from filamentry.printer.cc2_protocol import ProviderDataError
from filamentry.printer.contracts import CameraFrame

_JPEG_START = b"\xff\xd8\xff"
_JPEG_END = b"\xff\xd9"
# Part headers around the picture itself.
_MAX_OVERHEAD_BYTES = 4096
_BOUNDARY = re.compile(r'boundary="?([^";\s]{1,70})')

# These log the address of each request; a printer address does not belong in a log.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


def _part_end(content_type: str) -> re.Pattern[bytes]:
    media_type = content_type.partition(";")[0].strip().lower()
    boundary = _BOUNDARY.search(content_type)

    if media_type != "multipart/x-mixed-replace" or boundary is None:
        raise ProviderDataError

    # Cameras disagree on whether the dashes belong to the name.
    name = re.escape(boundary[1].strip("-").encode())

    return re.compile(rb"\r?\n-*" + name)


def _first_picture(response: httpx.Response, max_bytes: int, deadline: float) -> bytes:
    part_end = _part_end(response.headers.get("content-type", ""))
    received = bytearray()
    searched = 0

    for chunk in response.iter_raw():
        received += chunk

        # The library's timeout is per read; a slow trickle must end as well.
        if time.monotonic() > deadline:
            raise LinkTimeout("No whole picture in time.")

        if len(received) > max_bytes + _MAX_OVERHEAD_BYTES:
            raise ProviderDataError

        start = received.find(_JPEG_START)

        if start < 0:
            continue

        end = part_end.search(received, max(start, searched))

        if end is not None:
            return bytes(received[start : end.start()])

        # The next chunk may complete a boundary that began in this one.
        searched = max(len(received) - 100, 0)

    raise ProviderDataError


def fetch_picture(target: Target, max_bytes: int) -> CameraFrame:
    # No proxy from the environment and no redirects: only the configured address is asked.
    with httpx.Client(timeout=target.timeout_s, trust_env=False, follow_redirects=False) as client:
        # Counted from here: setting up the client can be slow the first time.
        deadline = time.monotonic() + target.timeout_s

        with client.stream(
            "GET", f"http://{target.host}:{target.camera_port}/", params={"action": "stream"}
        ) as response:
            response.raise_for_status()
            data = _first_picture(response, max_bytes, deadline)

    if not data.endswith(_JPEG_END):
        raise ProviderDataError

    return CameraFrame(
        received_at=utc_now(),
        device_time=None,
        media_type="image/jpeg",
        data=data,
        frame_key=hashlib.sha256(data).hexdigest(),
        simulated=False,
    )
