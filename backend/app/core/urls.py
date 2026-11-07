"""URL validation rules for remote sources (NFR-S3). Pure: DNS lookups happen elsewhere."""

import ipaddress
from collections.abc import Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL_LENGTH = 2048


class UrlError(ValueError):
    """The URL is not acceptable as a source."""


def validate_url_syntax(url: str) -> tuple[str, str]:
    """Check scheme, credentials and host. Returns (cleaned_url, hostname)."""
    cleaned = url.strip()
    if not cleaned:
        raise UrlError("URL is empty")
    if len(cleaned) > MAX_URL_LENGTH:
        raise UrlError(f"URL is longer than {MAX_URL_LENGTH} characters")
    try:
        parts = urlsplit(cleaned)
        hostname = parts.hostname
        _ = parts.port  # raises ValueError on a bad port
    except ValueError as exc:
        raise UrlError("URL is malformed") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise UrlError("only http and https URLs are allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlError("URLs with embedded credentials are not allowed")
    if not hostname:
        raise UrlError("URL has no host")
    return cleaned, hostname


def is_public_ip(address: str) -> bool:
    """True only for globally routable unicast addresses (IPv4 and IPv6)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_link_local:
        return False
    return ip.is_global


def check_resolved_addresses(host: str, addresses: Sequence[str]) -> None:
    if not addresses:
        raise UrlError(f"host '{host}' could not be resolved")
    blocked = [a for a in addresses if not is_public_ip(a)]
    if blocked:
        raise UrlError(f"host '{host}' resolves to a private or reserved address ({blocked[0]})")


def normalize_source_url(url: str) -> str:
    """Rewrite share links so they download the file itself (Dropbox dl=0 -> dl=1)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "dropbox.com" or host.endswith(".dropbox.com"):
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "dl"]
        query.append(("dl", "1"))
        return urlunsplit(parts._replace(query=urlencode(query)))
    return url
