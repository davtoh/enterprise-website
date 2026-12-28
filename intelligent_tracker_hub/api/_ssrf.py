"""Shared outbound SSRF validation helpers for Intelligent Tracker Hub HTTP clients."""

import ipaddress
import socket
from typing import Iterable, Union
from urllib.parse import urlsplit

from django.conf import settings

_MOCK_SCHEMES = ("mock://", "simulated://")
_METADATA_HOSTNAMES = frozenset({"metadata.google.internal", "metadata"})
_BLOCKED_LOCAL_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})
_BLOCKED_METADATA_HOSTS = _METADATA_HOSTNAMES
_BLOCKED_METADATA_SUFFIXES = (".internal",)
_BLOCKED_LOCAL_SUFFIXES = (".localhost",)

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]


def _unwrap_ip(ip: IPAddress) -> IPAddress:
    """Unwrap IPv4-mapped IPv6 addresses so checks apply uniformly to the underlying IPv4."""
    mapped = getattr(ip, "ipv4_mapped", None)
    return mapped if mapped is not None else ip


def _is_disallowed_ip(ip: IPAddress) -> bool:
    """Return True for private, loopback, link-local, multicast, reserved, or non-global IPs."""
    target = _unwrap_ip(ip)
    return (
        not target.is_global
        or target.is_private
        or target.is_loopback
        or target.is_link_local
        or target.is_multicast
        or target.is_reserved
        or target.is_unspecified
    )


def _get_allowed_hosts() -> tuple[str, ...]:
    """Read optional INTELLIGENT_TRACKER_ALLOWED_HOSTS allowlist from Django settings."""
    raw = getattr(settings, "INTELLIGENT_TRACKER_ALLOWED_HOSTS", ())
    if isinstance(raw, str):
        items: Iterable[str] = raw.split(",")
    else:
        items = raw or ()
    return tuple(str(entry).strip().rstrip(".").lower() for entry in items if str(entry).strip())


def _is_ip_allowlisted(ip: IPAddress, allowed_entries: tuple[str, ...]) -> bool:
    """Return True if an IP matches an explicit host IP or CIDR entry in the allowlist."""
    target = _unwrap_ip(ip)
    for entry in allowed_entries:
        try:
            if _unwrap_ip(ipaddress.ip_address(entry)) == target:
                return True
            continue
        except ValueError:
            pass
        try:
            network = ipaddress.ip_network(entry, strict=False)
            if target.version == network.version and target in network:
                return True
        except ValueError:
            continue
    return False


def _is_host_allowlisted(
    host: str,
    port: int | None,
    ip_literal: IPAddress | None,
    allowed_entries: tuple[str, ...],
) -> bool:
    """Return True when the target host, host:port, or IP/CIDR is explicitly allowlisted."""
    if not allowed_entries:
        return False
    if host in allowed_entries:
        return True
    if port is not None and f"{host}:{port}" in allowed_entries:
        return True
    if ip_literal is not None:
        return _is_ip_allowlisted(ip_literal, allowed_entries)
    return False


def _is_metadata_host(host: str) -> bool:
    """Return True for cloud instance metadata hostnames that must never be contacted."""
    return host in _METADATA_HOSTNAMES or host.endswith(_BLOCKED_METADATA_SUFFIXES)


def _validate_resolved_ips(
    host: str,
    port: int,
    host_allowlisted: bool,
    allowed_entries: tuple[str, ...],
) -> bool:
    """Resolve DNS entries and reject disallowed IPs unless explicitly allowlisted."""
    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return True
    for _, _, _, _, sockaddr in addr_infos:
        try:
            resolved_ip = _unwrap_ip(ipaddress.ip_address(sockaddr[0].split("%", 1)[0]))
        except ValueError:
            return False
        if resolved_ip.is_link_local:
            return False
        if not host_allowlisted and not _is_ip_allowlisted(resolved_ip, allowed_entries):
            if _is_disallowed_ip(resolved_ip):
                return False
    return True


def is_safe_outbound_url(url: str) -> bool:
    """Validate an HTTP(S) target URL against SSRF rules with optional allowlist opt-in."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or cleaned.startswith(_MOCK_SCHEMES):
        return False
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if scheme not in ("http", "https") or not host or "%" in host:
        return False
    if parsed.username or parsed.password:
        return False
    if _is_metadata_host(host):
        return False

    allowed_entries = _get_allowed_hosts()
    try:
        ip_literal: IPAddress | None = _unwrap_ip(ipaddress.ip_address(host))
    except ValueError:
        ip_literal = None

    host_allowlisted = _is_host_allowlisted(host, parsed.port, ip_literal, allowed_entries)
    if ip_literal is not None:
        if ip_literal.is_link_local:
            return False
        if host_allowlisted:
            return True
        return not _is_disallowed_ip(ip_literal)

    if not host_allowlisted and any(entry.startswith(f"{host}:") for entry in allowed_entries):
        return False

    if (host in _BLOCKED_LOCAL_HOSTNAMES or host.endswith(_BLOCKED_LOCAL_SUFFIXES)) and not host_allowlisted:
        return False

    default_port = 443 if scheme == "https" else 80
    return _validate_resolved_ips(host, parsed.port or default_port, host_allowlisted, allowed_entries)


def is_redirect_status(status_code: int) -> bool:
    """Return True for HTTP 3xx redirect status codes that outbound clients must not follow."""
    return 300 <= int(status_code) < 400
