"""Serves the handover replay inside a container.

The handover's own server binds to loopback, which other containers cannot reach. This wrapper
reuses its read-only request handler unchanged and listens on the container's internal address.
"""

import signal
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path("/app/docs/handover/mock")))

import adapter
from server import Handler


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", adapter.PORT), Handler)
    server.testing = True  # no request log: the worker polls it every few seconds
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(adapter.NAME, "SIMULATION: read-only replay on port", adapter.PORT, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
