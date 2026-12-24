"""A cheap "is the internet reachable?" probe for the wait-for-network
setting: a TCP handshake to well-known public servers, no data sent.

Several addresses and ports, all tried at once: plenty of company, school and
hotel networks block outside DNS servers, and with those as the only test the
app looked offline there and never started a download.
"""

from __future__ import annotations

import queue
import socket
import threading
from urllib.parse import urlsplit

_PROBES = (
    ("1.1.1.1", 53),
    ("8.8.8.8", 53),
    ("1.1.1.1", 443),
    ("8.8.8.8", 443),
    ("9.9.9.9", 443),
    ("2606:4700:4700::1111", 443),
    ("www.msftconnecttest.com", 80),
    ("github.com", 443),
)


def is_online(timeout: float = 1.5, *, proxy: str | None = None) -> bool:
    """Can anything outside be reached? ``proxy`` counts too: behind a strict
    company proxy it is the only thing that answers."""
    targets = list(_PROBES)
    if proxy:
        parts = urlsplit(proxy)
        if parts.hostname:
            targets.append((parts.hostname, parts.port or 1080))
    results: queue.Queue[bool] = queue.Queue()

    def probe(address: tuple[str, int]) -> None:
        try:
            with socket.create_connection(address, timeout=timeout):
                results.put(True)
        except (OSError, UnicodeError):
            results.put(False)

    for target in targets:
        threading.Thread(target=probe, args=(target,), name="gl-online", daemon=True).start()
    try:
        # A name lookup can hang far past the connect timeout; don't wait on it.
        return any(results.get(timeout=timeout + 1) for _ in targets)
    except queue.Empty:
        return False
