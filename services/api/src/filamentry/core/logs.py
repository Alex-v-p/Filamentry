"""Plain logs with the correlation ID. Never log request bodies, headers, cookies or prompts."""

import logging

from filamentry.core.correlation import current_correlation_id
from filamentry.core.settings import get_settings


class _CorrelationFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = current_correlation_id() or "-"
        return True


class _AccessPathFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn supplies (client, method, request target, HTTP version, status).
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            client, method, target, version, status = args
            if isinstance(target, str):
                record.args = (client, method, target.partition("?")[0], version, status)

        return True


_access_path = _AccessPathFilter()


def configure_logging() -> None:
    logging.getLogger("uvicorn.access").addFilter(_access_path)

    handler = logging.StreamHandler()
    handler.addFilter(_CorrelationFilter())
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(correlation_id)s] %(message)s")
    )
    logging.basicConfig(level=get_settings().log_level, handlers=[handler], force=True)

    # These log full URLs, which can hold a private address.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
