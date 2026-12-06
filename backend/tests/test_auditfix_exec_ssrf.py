"""Audit-fix regressions for outbound-fetch destination checks.

X4  the shared SSRF validator refuses addresses that only look public
    (NAT64, IPv4-mapped/compatible, 6to4, Teredo, CGNAT, 0.0.0.0/8, ...);
X2  the VO SIA/SSA clients validate a caller-supplied service URL, and
    every redirect hop, with that validator before any request is made.
"""

from __future__ import annotations

import asyncio
import io
import socket

import pytest

from app.services import source_packet_resolver as resolver
from app.services import vo_services
from app.services.source_packet_resolver import SourceResolutionError

# Destinations that must never be reachable, with what each one really is.
NON_PUBLIC_ADDRESSES = [
    ("127.0.0.1", "loopback"),
    ("10.0.0.1", "RFC 1918"),
    ("172.16.0.1", "RFC 1918"),
    ("192.168.1.1", "RFC 1918"),
    ("169.254.169.254", "link-local cloud metadata"),
    ("100.64.0.1", "RFC 6598 carrier-grade NAT"),
    ("0.0.0.0", "unspecified"),
    ("0.1.2.3", "0.0.0.0/8 'this network'"),
    ("224.0.0.1", "multicast"),
    ("240.0.0.1", "reserved"),
    ("255.255.255.255", "broadcast"),
    ("::", "unspecified"),
    ("::1", "loopback"),
    ("::7f00:1", "IPv4-compatible 127.0.0.1"),
    ("::ffff:127.0.0.1", "IPv4-mapped loopback"),
    ("::ffff:10.0.0.1", "IPv4-mapped RFC 1918"),
    ("::ffff:169.254.169.254", "IPv4-mapped metadata"),
    ("64:ff9b::7f00:1", "NAT64 well-known prefix -> 127.0.0.1"),
    ("64:ff9b::a00:1", "NAT64 well-known prefix -> 10.0.0.1"),
    ("64:ff9b::a9fe:a9fe", "NAT64 well-known prefix -> 169.254.169.254"),
    ("64:ff9b:1::a00:1", "RFC 8215 local-use NAT64"),
    ("2002:7f00:1::1", "6to4 -> 127.0.0.1"),
    ("2002:808:808::1", "6to4 tunnel prefix"),
    ("2001:0:4136:e378:8000:63bf:3fff:fdd2", "Teredo"),
    ("fe80::1", "link-local"),
    ("fc00::1", "unique local"),
    ("fec0::1", "deprecated site-local"),
    ("ff02::1", "multicast"),
]

PUBLIC_ADDRESSES = [
    "8.8.8.8",
    "1.1.1.1",
    "2606:4700:4700::1111",
    "2001:4860:4860::8888",
    "::ffff:8.8.8.8",
    # A DNS64 resolver answers with this for a public IPv4-only host.
    "64:ff9b::808:808",
]


def _url_for(address: str) -> str:
    host = f"[{address}]" if ":" in address else address
    return f"https://{host}/service"


def _answer_with(monkeypatch, *addresses: str) -> list[str]:
    """Make every DNS lookup return ``addresses``; record the names asked."""
    asked: list[str] = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        asked.append(host)
        return [
            (
                socket.AF_INET6 if ":" in address else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (address, port),
            )
            for address in addresses
        ]

    monkeypatch.setattr(resolver.socket, "getaddrinfo", fake_getaddrinfo)
    return asked


@pytest.fixture(autouse=True)
def _dev_environment(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    for name in (
        "RENDER_SERVICE_ID",
        "RENDER_SERVICE_NAME",
        "SOURCE_RESOLVER_ALLOW_PROXY_SYNTHETIC_DNS",
    ):
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------- X4


@pytest.mark.parametrize(("address", "what"), NON_PUBLIC_ADDRESSES)
def test_literal_non_public_address_is_refused(address, what):
    with pytest.raises(SourceResolutionError) as excinfo:
        resolver._require_safe_https_url(_url_for(address))
    assert excinfo.value.code == "ssrf_blocked", what


@pytest.mark.parametrize(("address", "what"), NON_PUBLIC_ADDRESSES)
def test_hostname_resolving_to_non_public_address_is_refused(monkeypatch, address, what):
    _answer_with(monkeypatch, "8.8.8.8", address)
    with pytest.raises(SourceResolutionError) as excinfo:
        asyncio.run(resolver._require_public_dns("archive.example.org"))
    assert excinfo.value.code == "ssrf_blocked", what


@pytest.mark.parametrize("address", PUBLIC_ADDRESSES)
def test_public_address_still_passes(monkeypatch, address):
    assert resolver._require_safe_https_url(_url_for(address)) == _url_for(address)
    _answer_with(monkeypatch, address)
    assert asyncio.run(resolver._require_public_dns("archive.example.org"))


@pytest.mark.parametrize("address", ["198.18.0.1", "198.19.255.254"])
def test_benchmark_range_literal_is_always_refused(monkeypatch, address):
    monkeypatch.setenv("SOURCE_RESOLVER_ALLOW_PROXY_SYNTHETIC_DNS", "1")
    with pytest.raises(SourceResolutionError) as excinfo:
        resolver._require_safe_https_url(_url_for(address))
    assert excinfo.value.code == "ssrf_blocked"


@pytest.mark.parametrize(
    "hosted_env",
    [{"ENV": "production"}, {"ENV": "prod"}, {"RENDER_SERVICE_ID": "srv-audit"}],
)
def test_benchmark_range_dns_answer_is_refused_on_hosted_production(
    monkeypatch, hosted_env
):
    for name, value in hosted_env.items():
        monkeypatch.setenv(name, value)
    _answer_with(monkeypatch, "198.18.0.10")

    with pytest.raises(SourceResolutionError) as excinfo:
        asyncio.run(resolver._require_public_dns("archive.example.org"))
    assert excinfo.value.code == "ssrf_blocked"


def test_benchmark_range_dns_answer_needs_dev_or_explicit_opt_in(monkeypatch):
    _answer_with(monkeypatch, "198.18.0.10")
    # Local development behind a managed HTTPS proxy keeps working.
    assert asyncio.run(resolver._require_public_dns("archive.example.org")) == (
        "198.18.0.10",
    )

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("SOURCE_RESOLVER_ALLOW_PROXY_SYNTHETIC_DNS", "1")
    assert asyncio.run(resolver._require_public_dns("archive.example.org")) == (
        "198.18.0.10",
    )

    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("SOURCE_RESOLVER_ALLOW_PROXY_SYNTHETIC_DNS", "0")
    with pytest.raises(SourceResolutionError):
        asyncio.run(resolver._require_public_dns("archive.example.org"))


# ---------------------------------------------------------------- X2


class _RecordingService:
    """Stands in for pyvo's SSAService; records how it was constructed."""

    constructed: list[tuple[str, object]] = []

    def __init__(self, baseurl, *, session=None, **kwargs):
        type(self).constructed.append((baseurl, session))

    def search(self, **kwargs):
        return []


@pytest.fixture
def _fake_pyvo_ssa(monkeypatch):
    import pyvo

    _RecordingService.constructed = []
    monkeypatch.setattr(pyvo.ssa, "SSAService", _RecordingService)
    return _RecordingService.constructed


@pytest.mark.parametrize(
    ("service_url", "error_class"),
    [
        ("https://127.0.0.1/ssa", "ssrf_blocked"),
        ("https://localhost/ssa", "ssrf_blocked"),
        ("https://10.0.0.5/ssa", "ssrf_blocked"),
        ("https://192.168.1.10/ssa", "ssrf_blocked"),
        ("https://169.254.169.254/latest/meta-data/", "ssrf_blocked"),
        ("https://[::1]/ssa", "ssrf_blocked"),
        ("https://[64:ff9b::a9fe:a9fe]/ssa", "ssrf_blocked"),
        ("http://archive.example.org/ssa", "unsafe_url"),
        ("http://127.0.0.1:8000/ssa", "unsafe_url"),
        ("https://archive.example.org:8443/ssa", "unsafe_url"),
        ("https://user:secret@archive.example.org/ssa", "unsafe_url"),
        ("file:///etc/passwd", "unsafe_url"),
        ("gopher://127.0.0.1:6379/_INFO", "unsafe_url"),
        ("", "unsafe_url"),
        (None, "unsafe_url"),
    ],
)
def test_vo_query_refuses_non_public_service_url(
    monkeypatch, _fake_pyvo_ssa, service_url, error_class
):
    asked = _answer_with(monkeypatch, "8.8.8.8")

    for query in (vo_services.query_ssa, vo_services.query_sia):
        result = query(service_url, 10.0, 20.0)
        assert result["success"] is False
        assert result["error_class"] == error_class
        assert "refused" in result["error"]

    assert _fake_pyvo_ssa == [], "a refused URL reached the VO client"
    assert asked == [], "a URL refused on its own text must not be resolved"


@pytest.mark.parametrize(
    "private_answer", ["10.0.0.7", "127.0.0.1", "169.254.169.254", "64:ff9b::a00:7"]
)
def test_vo_query_refuses_hostname_resolving_to_private_address(
    monkeypatch, _fake_pyvo_ssa, private_answer
):
    _answer_with(monkeypatch, private_answer)

    result = vo_services.query_ssa("https://internal.example.org/ssa", 10.0, 20.0)

    assert result["success"] is False
    assert result["error_class"] == "ssrf_blocked"
    assert _fake_pyvo_ssa == []


def test_vo_query_allows_public_hostname_and_guards_its_session(
    monkeypatch, _fake_pyvo_ssa
):
    import requests

    asked = _answer_with(monkeypatch, "93.184.216.34")

    result = vo_services.query_ssa("https://archive.example.org/ssa", 10.0, 20.0)

    assert result == {
        "records": [],
        "total": 0,
        "service_url": "https://archive.example.org/ssa",
    }
    assert asked == ["archive.example.org"]
    (baseurl, session), = _fake_pyvo_ssa
    assert baseurl == "https://archive.example.org/ssa"
    assert isinstance(session, requests.Session)
    assert type(session).send is not requests.Session.send


def test_vo_session_refuses_redirect_to_metadata_address(monkeypatch):
    """A public service must not be able to bounce the client inward."""
    import requests

    class _RedirectingAdapter(requests.adapters.BaseAdapter):
        def __init__(self, location):
            super().__init__()
            self.location = location
            self.seen: list[str] = []

        def send(self, request, **kwargs):
            self.seen.append(request.url)
            response = requests.Response()
            response.status_code = 302
            response.headers["Location"] = self.location
            response.url = request.url
            response.request = request
            response.raw = io.BytesIO(b"")
            return response

        def close(self):
            return None

    _answer_with(monkeypatch, "93.184.216.34")
    session = vo_services._public_only_session()
    adapter = _RedirectingAdapter("https://169.254.169.254/latest/meta-data/")
    session.mount("https://", adapter)

    with pytest.raises(SourceResolutionError) as excinfo:
        session.get("https://archive.example.org/ssa")

    assert excinfo.value.code == "ssrf_blocked"
    assert adapter.seen == ["https://archive.example.org/ssa"]

    # A plain-HTTP downgrade on redirect is refused as well.
    adapter.location = "http://archive.example.org/ssa"
    adapter.seen.clear()
    with pytest.raises(SourceResolutionError) as excinfo:
        session.get("https://archive.example.org/ssa")
    assert excinfo.value.code == "unsafe_url"
    assert adapter.seen == ["https://archive.example.org/ssa"]
