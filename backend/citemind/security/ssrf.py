"""Server-side request forgery protection.

Every outbound fetch of a user-supplied or third-party URL (crawling,
citation verification) goes through :func:`validate_url`, and redirects are
followed one hop at a time so each hop is validated again.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}


class UnsafeURLError(ValueError):
    """Raised when a URL must not be fetched."""


@dataclass(frozen=True)
class ValidatedURL:
    url: str
    scheme: str
    host: str
    port: int
    addresses: tuple[str, ...]


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10"))
    )


def resolve(host: str) -> tuple[str, ...]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"cannot resolve host {host!r}") from exc
    return tuple(sorted({info[4][0] for info in infos}))


def validate_url(url: str, allow_hosts: set[str] | None = None, *, resolver=resolve) -> ValidatedURL:
    """Return a validated URL or raise :class:`UnsafeURLError`.

    Hosts in ``allow_hosts`` may resolve to private addresses; that list is
    meant for local test fixtures, never for production use.
    """
    allow_hosts = {h.lower() for h in (allow_hosts or set())}
    if not isinstance(url, str) or len(url) > 2048:
        raise UnsafeURLError("URL missing or too long")
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"scheme {scheme!r} is not allowed")
    if parts.username or parts.password:
        raise UnsafeURLError("credentials in URLs are not allowed")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError("URL has no host")
    try:
        port = parts.port or DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise UnsafeURLError("invalid port") from exc

    host_allowed = host in allow_hosts or any(
        h.startswith(".") and host.endswith(h) for h in allow_hosts
    )
    if port not in (80, 443) and not host_allowed:
        raise UnsafeURLError(f"port {port} is not allowed")

    try:
        literal = ipaddress.ip_address(host)
        addresses: tuple[str, ...] = (str(literal),)
    except ValueError:
        if host in {"localhost"} and not host_allowed:
            raise UnsafeURLError("localhost is not allowed") from None
        addresses = resolver(host)

    if not host_allowed:
        for addr in addresses:
            if not _is_public(ipaddress.ip_address(addr.split("%")[0])):
                raise UnsafeURLError(f"host {host!r} resolves to a non-public address")
    return ValidatedURL(url=url.strip(), scheme=scheme, host=host, port=port, addresses=addresses)
