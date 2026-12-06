"""SSRF-safe page fetching for the website crawler and URL ingestion."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import get_settings

MAX_REDIRECTS = 5
MAX_BYTES = 2_000_000
FETCH_TIMEOUT = 10.0
ALLOWED_PORTS = {80, 443}
ALLOWED_TYPES = ("text/html", "text/plain", "text/xml", "application/xml", "application/xhtml+xml")


class UnsafeUrlError(ValueError):
    """The URL is not a public http(s) address we are willing to fetch."""


def _ip_is_public(ip: ipaddress._BaseAddress) -> bool:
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


def _resolve(host: str, port: int) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)]


async def validate_public_url(url: str) -> str:
    """Return the URL if it is safe to fetch, else raise UnsafeUrlError."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrlError("Only http(s) URLs are allowed.")
    if parts.username or parts.password:
        raise UnsafeUrlError("URLs with credentials are not allowed.")
    host = parts.hostname
    if not host:
        raise UnsafeUrlError("URL has no host.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeUrlError("Invalid port.") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeUrlError("Only ports 80 and 443 are allowed.")
    try:
        addrs = [host] if _is_ip_literal(host) else await asyncio.to_thread(_resolve, host, port)
    except OSError as exc:
        raise UnsafeUrlError("Could not resolve host.") from exc
    if not addrs:
        raise UnsafeUrlError("Could not resolve host.")
    for addr in addrs:
        if not _ip_is_public(ipaddress.ip_address(addr.split("%")[0])):
            raise UnsafeUrlError("URL points to a non-public address.")
    return url.strip()


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


async def fetch_page(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    timeout: float = FETCH_TIMEOUT,
    max_bytes: int = MAX_BYTES,
) -> tuple[str, str, str]:
    """Fetch a page safely. Returns (final_url, content_type, text)."""
    own = client is None
    http = client or httpx.AsyncClient(timeout=timeout, follow_redirects=False)
    headers = {"User-Agent": get_settings().crawler_user_agent, "Accept": "text/html,*/*;q=0.5"}
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            await validate_public_url(current)
            async with http.stream("GET", current, headers=headers, timeout=timeout) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        raise UnsafeUrlError("Redirect without location.")
                    current = urljoin(current, loc)
                    continue
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if not ctype.startswith(ALLOWED_TYPES):
                    raise ValueError(f"Unsupported content type: {ctype or 'unknown'}")
                buf = bytearray()
                async for part in resp.aiter_bytes():
                    buf.extend(part)
                    if len(buf) >= max_bytes:
                        break
                encoding = resp.encoding or "utf-8"
                return current, ctype, bytes(buf[:max_bytes]).decode(encoding, errors="replace")
        raise UnsafeUrlError("Too many redirects.")
    finally:
        if own:
            await http.aclose()
