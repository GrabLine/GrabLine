"""Plain TCP connections through the user's proxy, for protocols that bring
their own client library (FTP, SFTP). HTTP goes through ``net.build_client``.
"""

from __future__ import annotations

import socket
from urllib.parse import urlsplit, urlunsplit

from app.core.errors import DownloadError

#: How python-socks spells the schemes GrabLine accepts. The names ending in
#: h/a ask the proxy to resolve the host name; that is always done here, so a
#: name never leaks to the local DNS server.
_SCHEMES = {
    "http": "http",
    "socks4": "socks4",
    "socks4a": "socks4",
    "socks5": "socks5",
    "socks5h": "socks5",
}


def open_connection(proxy: str | None, host: str, port: int, *, timeout: float) -> socket.socket:
    """A connected socket to ``host:port``, through ``proxy`` when one is set."""
    if not proxy:
        return socket.create_connection((host, port), timeout=timeout)
    parts = urlsplit(proxy)
    scheme = _SCHEMES.get(parts.scheme.lower())
    if scheme is None:
        raise DownloadError(
            f"{parts.scheme}:// proxies cannot carry this kind of download. "
            "Use an http:// or socks5:// proxy, or let this server connect directly"
        )
    from python_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError
    from python_socks.sync import Proxy

    url = urlunsplit((scheme, parts.netloc, "", "", ""))
    try:
        sock: socket.socket = Proxy.from_url(url, rdns=True).connect(
            dest_host=host, dest_port=port, timeout=timeout
        )
    except (ProxyError, ProxyConnectionError, ProxyTimeoutError) as exc:
        raise DownloadError(f"the proxy could not reach {host} ({exc})") from exc
    sock.settimeout(timeout)
    return sock
