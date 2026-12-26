"""What the request headers say about where it came from."""

from urllib.parse import urlsplit

from fastapi import Request

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def client_address(request: Request) -> str:
    """The address used for rate limiting.

    The web proxy and uvicorn already put the real client here, so no header is read.
    """
    return request.client.host if request.client else "unknown"


def _host_and_port(netloc_url: str, default_port: int) -> tuple[str, int] | None:
    try:
        parts = urlsplit(netloc_url)
        port = parts.port
    except ValueError:
        return None

    if not parts.hostname:
        return None

    return parts.hostname, port or default_port


def origin_matches_host(origin: str, host: str) -> bool:
    """The scheme is not compared: TLS usually ends at a proxy in front of the API."""
    default_port = 443 if origin.startswith("https:") else 80
    page = _host_and_port(origin, default_port)

    return page is not None and page == _host_and_port(f"//{host}", default_port)


def is_cross_origin(request: Request, *, require_proof: bool) -> bool:
    """Whether another site could have caused this request.

    ``require_proof``: a request with neither Origin nor Sec-Fetch-Site counts as foreign.
    """
    origin = request.headers.get("origin")

    if origin is not None:
        return not origin_matches_host(origin, request.headers.get("host", ""))

    fetch_site = request.headers.get("sec-fetch-site")

    if fetch_site is not None:
        return fetch_site not in {"same-origin", "none"}

    return require_proof


def _page_scheme(request: Request) -> str:
    """http or https as the browser sees it. TLS may end before the bundled proxy."""
    page = request.headers.get("origin") or request.headers.get("referer")

    if page and page.startswith(("http://", "https://")):
        return page.split(":", 1)[0]

    return request.url.scheme


def is_loopback(request: Request) -> bool:
    """Opened on the server itself, where nothing crosses a network."""
    parts = _host_and_port(f"//{request.headers.get('host', '')}", 80)
    hostname = parts[0] if parts else ""

    return hostname in {"localhost", "127.0.0.1", "::1"} or hostname.endswith(".localhost")


def is_plain_http(request: Request) -> bool:
    """Plain HTTP where a browser drops Secure cookies. Loopback is the exception browsers make."""
    return _page_scheme(request) == "http" and not is_loopback(request)
