#!/usr/bin/env python3
"""Tier 3 of the screenshot cascade: the sidecar fetches a public image URL for the HUD.

Used by `POST /observations/{id}/screenshot` when the body carries `fetch_url` instead of `png`. Because
the sidecar acts on a URL chosen by a web page, every guard here is mandatory:

* http/https only, no credentials in the URL, no cookies sent (authenticated images are tier 4);
* the host is resolved once, **every** address must be globally routable (no loopback, private,
  link-local or metadata ranges), and the connection is pinned to that address (no DNS rebinding);
* redirects are followed at most 3 times and each hop is validated again;
* `Content-Type` must be `image/*`, the bytes must be PNG/JPEG/GIF/WebP (SVG is rejected), the size and
  total time are capped. Standard library only.
"""

import functools
import http.client
import ipaddress
import socket
import ssl
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

MAX_FETCH_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT = 8.0
MAX_REDIRECTS = 3
MAGIC = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))


class FetchError(Exception):
    """A refused or failed fetch: carries the HTTP status and wire error code to answer with."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


def sniff_ext(data: bytes) -> str | None:
    """Return the file extension for PNG/JPEG/GIF/WebP bytes, else None."""
    for magic, ext in MAGIC:
        if data.startswith(magic):
            return ext
    return "webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def _is_public(ip: str) -> bool:
    return ipaddress.ip_address(ip.split("%", 1)[0]).is_global


def _resolve(host: str, port: int) -> str:
    """Return one address for `host`, refusing the fetch when any resolved address is not public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise FetchError(502, "fetch_failed", "host did not resolve")
    addrs = [str(i[4][0]) for i in infos]
    if not addrs or not all(_is_public(a) for a in addrs):
        raise FetchError(403, "forbidden_target", "fetch_url must resolve to a public address")
    return addrs[0]


@functools.lru_cache(maxsize=1)
def _tls_context() -> ssl.SSLContext:
    """Return the shared TLS context: full chain and hostname checks, without strict RFC 5280 linting.

    Python 3.13+ turns on `VERIFY_X509_STRICT`, which rejects trusted chains whose CA certificate does not
    mark Basic Constraints as critical (curl and browsers accept them).
    """
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


class _Pinned(http.client.HTTPConnection):
    """Connects to a pre-validated IP while keeping the original Host header (and TLS server name)."""

    def __init__(self, host: str, port: int, ip: str, timeout: float, tls: bool) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip, self._tls = ip, tls

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        if self._tls:
            sock = _tls_context().wrap_socket(sock, server_hostname=self.host)
        self.sock = sock


def _check_url(url: str) -> tuple[str, int, str, bool]:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError(400, "invalid_record", "fetch_url must be an absolute http or https URL")
    if parts.username or parts.password:
        raise FetchError(400, "invalid_record", "fetch_url must not carry credentials")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise FetchError(400, "invalid_record", "fetch_url has an invalid port")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.hostname, port, path, parts.scheme == "https"


def _read_body(resp: http.client.HTTPResponse, max_bytes: int, deadline: float) -> bytes:
    try:
        declared = int(resp.getheader("Content-Length") or 0)
    except ValueError:
        declared = 0
    if declared > max_bytes:
        raise FetchError(413, "payload_too_large", f"image exceeds {max_bytes} bytes")
    chunks, total = [], 0
    while chunk := resp.read(65536):
        total += len(chunk)
        if total > max_bytes:
            raise FetchError(413, "payload_too_large", f"image exceeds {max_bytes} bytes")
        if time.monotonic() > deadline:
            raise FetchError(504, "fetch_timeout", "image download took too long")
        chunks.append(chunk)
    return b"".join(chunks)


def _get_once(url: str, timeout: float, max_bytes: int, deadline: float) -> tuple[bytes | None, str | None]:
    """One hop. Returns `(bytes, None)` for an image, or `(None, next_url)` for a redirect."""
    host, port, path, tls = _check_url(url)
    conn = _Pinned(host, port, _resolve(host, port), timeout, tls)
    try:
        conn.request("GET", path, headers={"Accept": "image/*", "Accept-Encoding": "identity", "User-Agent": "frontier-diagnostics/1"})
        resp = conn.getresponse()
        if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
            return None, urljoin(url, str(resp.getheader("Location")))
        if resp.status != 200:
            raise FetchError(502, "fetch_failed", f"upstream answered {resp.status}")
        if not str(resp.getheader("Content-Type") or "").lower().startswith("image/"):
            raise FetchError(415, "unsupported_media_type", "upstream is not an image")
        return _read_body(resp, max_bytes, deadline), None
    except (OSError, http.client.HTTPException) as exc:
        raise FetchError(502, "fetch_failed", f"{type(exc).__name__} while fetching the image")
    finally:
        conn.close()


def fetch_image(url: Any, timeout: float = FETCH_TIMEOUT, max_bytes: int = MAX_FETCH_BYTES) -> tuple[bytes, str]:
    """Download one public image and return `(bytes, extension)`. Raises :class:`FetchError`."""
    if not isinstance(url, str) or not url:
        raise FetchError(400, "invalid_record", "fetch_url must be a non-empty string")
    deadline = time.monotonic() + timeout * 2
    for _ in range(MAX_REDIRECTS + 1):
        data, nxt = _get_once(url, timeout, max_bytes, deadline)
        if data is not None:
            ext = sniff_ext(data)
            if ext is None:
                raise FetchError(415, "unsupported_media_type", "upstream bytes are not PNG, JPEG, GIF or WebP")
            return data, ext
        url = str(nxt)
    raise FetchError(502, "fetch_failed", "too many redirects")
