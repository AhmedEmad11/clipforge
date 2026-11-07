"""Network helpers: DNS resolution and the public-URL check (NFR-S3)."""

import socket

from app.core.urls import UrlError, check_resolved_addresses, validate_url_syntax


def resolve_host(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return []
    return sorted({str(info[4][0]) for info in infos})


def validate_public_url(url: str, *, allow_private: bool = False) -> str:
    """Return the cleaned URL or raise UrlError. Resolves DNS to reject internal hosts."""
    cleaned, host = validate_url_syntax(url)
    if allow_private:
        return cleaned
    check_resolved_addresses(host, resolve_host(host))
    return cleaned


__all__ = ["UrlError", "resolve_host", "validate_public_url"]
