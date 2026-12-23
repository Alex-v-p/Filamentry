"""Only an address on this machine or the private network may receive data (H42a)."""

import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor

from filamentry.ai.providers.base import Refused, Unreachable

ALLOWED_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)


LOOKUP_TIMEOUT_S = 1.0
# The system lookup has no timeout of its own, so it is waited for from outside.
_lookups = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-lookup")


def private_address(host: str, port: int) -> str:
    """The address to connect to. Every address the name resolves to must be private.

    The caller connects to this exact address, so a second lookup cannot send data elsewhere.
    """
    try:
        lookup = _lookups.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
        found = lookup.result(timeout=LOOKUP_TIMEOUT_S)
    except (OSError, TimeoutError) as error:
        raise Unreachable("The AI address could not be looked up.") from error

    addresses = [ipaddress.ip_address(str(entry[4][0]).split("%")[0]) for entry in found]

    for address in addresses:
        effective = getattr(address, "ipv4_mapped", None) or address

        if not any(effective in network for network in ALLOWED_NETWORKS):
            raise Refused("The AI address is not on this machine or the private network.")

    if not addresses:
        raise Unreachable("The AI address could not be looked up.")

    return str(addresses[0])
