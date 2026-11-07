"""NFR-S3 / FR-SRC-02: URL validation and normalization."""

import pytest

from app.core.urls import (
    UrlError,
    check_resolved_addresses,
    is_public_ip,
    normalize_source_url,
    validate_url_syntax,
)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a.mp4",
        "javascript:alert(1)",
        "gopher://example.com",
        "//example.com/a.mp4",
        "http://user:pw@example.com/a.mp4",
        "http://user@example.com/a.mp4",
        "https://example.com@evil.com/",
        "http:///nohost",
        "http://example.com:99999/x",
        "",
        "   ",
        "https://example.com/" + "a" * 3000,
    ],
)
def test_rejects_bad_urls(url: str) -> None:
    with pytest.raises(UrlError):
        validate_url_syntax(url)


def test_accepts_http_and_https() -> None:
    assert validate_url_syntax(" https://Example.com/a.mp4 ") == (
        "https://Example.com/a.mp4",
        "example.com",
    )
    assert validate_url_syntax("http://example.com:8080/x")[1] == "example.com"


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "240.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fc00::1",
        "fd12:3456::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "2001:db8::1",
        "not-an-ip",
    ],
)
def test_non_public_ips_blocked(ip: str) -> None:
    assert not is_public_ip(ip)


@pytest.mark.parametrize(
    "ip", ["8.8.8.8", "93.184.216.34", "2606:4700:4700::1111", "::ffff:8.8.8.8"]
)
def test_public_ips_allowed(ip: str) -> None:
    assert is_public_ip(ip)


def test_resolved_addresses() -> None:
    check_resolved_addresses("example.com", ["93.184.216.34", "2606:4700:4700::1111"])
    with pytest.raises(UrlError, match="private"):
        check_resolved_addresses("evil.test", ["93.184.216.34", "127.0.0.1"])
    with pytest.raises(UrlError, match="resolved"):
        check_resolved_addresses("nope.test", [])


def test_dropbox_normalization() -> None:
    assert (
        normalize_source_url("https://www.dropbox.com/s/abc/video.mp4?dl=0")
        == "https://www.dropbox.com/s/abc/video.mp4?dl=1"
    )
    assert (
        normalize_source_url("https://dropbox.com/s/abc/v.mp4")
        == "https://dropbox.com/s/abc/v.mp4?dl=1"
    )
    assert "rlkey=k" in normalize_source_url("https://www.dropbox.com/scl/fi/x/v.mp4?rlkey=k&dl=0")
    assert (
        normalize_source_url("https://example.com/v.mp4?dl=0") == "https://example.com/v.mp4?dl=0"
    )
    assert normalize_source_url("https://notdropbox.com/v.mp4") == "https://notdropbox.com/v.mp4"
