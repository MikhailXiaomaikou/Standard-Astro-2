"""Loopback-only surfaces check the Host header, not just the peer address.

With DNS rebinding a page on any site re-points its own name at 127.0.0.1.
Its requests then arrive from a loopback peer, are same-origin (no ``Origin``
header, no CORS preflight) and before the fix were accepted by the local Bot
Console and by local no-auth mode.  Only the ``Host`` header still names the
foreign site.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import local_bot_console as console

PROVIDERS = "/api/automation/bot/providers"


@pytest.fixture
def local_console(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("BOT_CONSOLE_ENABLED", "1")
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.delenv("LOCAL_CONTROL_ORIGINS", raising=False)
    monkeypatch.setattr(console, "_probe_cli", lambda _provider: "cli_disabled")


def _headers(token: str, host: str, origin: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}", "Host": host}
    if origin is not None:
        headers["Origin"] = origin
    return headers


# ── Bot Console ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "host",
    [
        "attacker.example",
        "attacker.example:8020",
        "127.0.0.1.attacker.example",
        "localhost.attacker.example:8020",
        "192.168.1.20:8020",
    ],
)
async def test_console_refuses_a_loopback_peer_with_a_foreign_host(
    app_client, test_user, local_console, host
):
    _user, token = test_user

    response = await app_client.get(PROVIDERS, headers=_headers(token, host))

    assert response.status_code == 403, response.text
    assert response.json() == {"detail": "Local operator access required"}


@pytest.mark.parametrize(
    "host", ["127.0.0.1:8020", "localhost:8020", "localhost", "[::1]:8020", "LOCALHOST:5173"]
)
async def test_console_answers_requests_addressed_to_loopback(
    app_client, test_user, local_console, host
):
    _user, token = test_user

    response = await app_client.get(PROVIDERS, headers=_headers(token, host))

    assert response.status_code == 200, response.text
    assert "providers" in response.json()


async def test_console_accepts_the_host_of_a_configured_local_origin(
    app_client, test_user, local_console, monkeypatch
):
    _user, token = test_user
    monkeypatch.setenv("LOCAL_CONTROL_ORIGINS", "http://astro.internal:5173")

    allowed = await app_client.get(
        PROVIDERS, headers=_headers(token, "astro.internal:8020")
    )
    refused = await app_client.get(
        PROVIDERS, headers=_headers(token, "attacker.example:8020")
    )

    assert allowed.status_code == 200, allowed.text
    assert refused.status_code == 403, refused.text


async def test_console_still_checks_the_origin_header(
    app_client, test_user, local_console
):
    _user, token = test_user

    response = await app_client.get(
        PROVIDERS,
        headers=_headers(token, "127.0.0.1:8020", origin="https://hosted.example"),
    )

    assert response.status_code == 403, response.text


# ── local no-auth mode ──────────────────────────────────────────────────────


@pytest.fixture
def local_no_auth(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("LOCAL_DEV_NO_AUTH", "1")


@pytest.mark.parametrize("host", ["attacker.example:8020", "evil.test", "10.0.0.5:8020"])
async def test_no_auth_mode_refuses_requests_addressed_to_a_foreign_host(
    app_client, local_no_auth, host
):
    response = await app_client.get("/api/auth/me", headers={"Host": host})

    assert response.status_code == 403, response.text
    assert "loopback" in response.json()["detail"]


@pytest.mark.parametrize("host", ["127.0.0.1:8020", "localhost:5173", "[::1]:8020"])
async def test_no_auth_mode_keeps_working_on_loopback(app_client, local_no_auth, host):
    response = await app_client.get("/api/auth/me", headers={"Host": host})

    assert response.status_code == 200, response.text
    assert response.json()["username"] == "local-dev"


async def test_host_guard_is_inactive_without_no_auth_mode(app_client, monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)

    # Ordinary hosted traffic carries the deployment's public name.
    response = await app_client.get("/health", headers={"Host": "api.example.org"})

    assert response.status_code == 200, response.text


def test_no_auth_guard_honours_an_operator_host_allowlist(monkeypatch):
    from app.middleware.host_guard import (
        LocalNoAuthHostGuardMiddleware,
        parse_allowed_hosts,
    )

    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("LOCAL_DEV_NO_AUTH", "1")
    inner = FastAPI()

    @inner.get("/ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    inner.add_middleware(
        LocalNoAuthHostGuardMiddleware,
        allowed_hosts=parse_allowed_hosts("astro.internal, *.lab.example"),
    )
    client = TestClient(inner)

    assert client.get("/ping", headers={"Host": "astro.internal:8020"}).status_code == 200
    assert client.get("/ping", headers={"Host": "node1.lab.example"}).status_code == 200
    assert client.get("/ping", headers={"Host": "attacker.example"}).status_code == 403


# ── optional production allowlist ───────────────────────────────────────────


def test_allowed_hosts_setting_feeds_trusted_host_middleware():
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from app.middleware.host_guard import parse_allowed_hosts

    hosts = parse_allowed_hosts(" API.example.org , *.example.org ,, ")
    assert hosts == ["api.example.org", "*.example.org"]
    assert parse_allowed_hosts("") == []
    assert parse_allowed_hosts(None) == []

    inner = FastAPI()

    @inner.get("/ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    inner.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    client = TestClient(inner)
    assert client.get("/ping", headers={"Host": "api.example.org"}).status_code == 200
    assert client.get("/ping", headers={"Host": "attacker.example"}).status_code == 400


def test_application_installs_the_host_guards():
    from app.config import settings
    from app.main import app
    from app.middleware.host_guard import parse_allowed_hosts

    installed = [middleware.cls.__name__ for middleware in app.user_middleware]

    assert "LocalNoAuthHostGuardMiddleware" in installed
    # The allowlist is opt-in; without ALLOWED_HOSTS no Host is refused.
    assert ("TrustedHostMiddleware" in installed) is bool(
        parse_allowed_hosts(settings.allowed_hosts)
    )


# ── header parsing ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("localhost", True),
        ("LocalHost:8020", True),
        ("localhost.", True),
        ("127.0.0.1", True),
        ("127.0.0.1:8020", True),
        ("127.8.9.10", True),
        ("[::1]", True),
        ("[::1]:8020", True),
        ("", False),
        (None, False),
        ("attacker.example", False),
        ("localhost.attacker.example", False),
        ("127.0.0.1.attacker.example", False),
        ("0.0.0.0:8020", False),
        ("192.168.0.2", False),
        ("[2001:db8::1]:8020", False),
        ("[::1", False),
    ],
)
def test_loopback_host_header_classification(value, expected):
    from app.middleware.host_guard import is_loopback_host_header

    assert is_loopback_host_header(value) is expected


def test_host_header_hostname_strips_port_and_case():
    from app.middleware.host_guard import host_header_hostname

    assert host_header_hostname("Example.ORG:8443") == "example.org"
    assert host_header_hostname("[2001:DB8::1]:443") == "2001:db8::1"
    assert host_header_hostname("") == ""
