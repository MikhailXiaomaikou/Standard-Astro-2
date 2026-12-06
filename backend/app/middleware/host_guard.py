"""Host-header checks for surfaces that must only be reached locally.

A page on any website can point its own DNS name at 127.0.0.1 after it has
loaded (DNS rebinding).  The browser then treats requests to the local backend
as same-origin, so neither CORS nor an ``Origin`` check applies, and the
transport peer is the loopback interface.  The ``Host`` header still carries
the attacker's name, which is what these checks reject.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from starlette.responses import JSONResponse

from app.auth import local_dev_no_auth_enabled

_LOOPBACK_HOSTNAMES = frozenset({"localhost"})


def host_header_hostname(value: str | None) -> str:
    """Return the lowercase host part of a ``Host`` header, without the port."""

    host = str(value or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        # Bracketed IPv6 literal, optionally followed by ":port".
        end = host.find("]")
        return host[1:end] if end > 0 else ""
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def is_loopback_host_header(value: str | None) -> bool:
    """Whether a ``Host`` header names this machine's loopback interface."""

    hostname = host_header_hostname(value)
    if not hostname:
        return False
    if hostname in _LOOPBACK_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def parse_allowed_hosts(raw: str | None) -> list[str]:
    """Split the ``ALLOWED_HOSTS`` setting into TrustedHostMiddleware patterns."""

    return [item.strip().lower() for item in str(raw or "").split(",") if item.strip()]


def _host_matches(hostname: str, patterns: Iterable[str]) -> bool:
    for pattern in patterns:
        if pattern == "*" or hostname == pattern:
            return True
        if pattern.startswith("*.") and hostname.endswith(pattern[1:]):
            return True
    return False


class LocalNoAuthHostGuardMiddleware:
    """Require a loopback ``Host`` while local no-auth mode is active.

    Local no-auth mode signs every request in as the local developer, so a
    rebinding page would otherwise act with that identity.  Hosts listed in
    ``ALLOWED_HOSTS`` stay reachable for self-hosters who name their machine.
    """

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        allowed_hosts: Iterable[str] = (),
    ) -> None:
        self.app = app
        self.allowed_hosts = [str(item).strip().lower() for item in allowed_hosts]

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or not local_dev_no_auth_enabled():
            await self.app(scope, receive, send)
            return

        host_values = [
            bytes(value).decode("latin-1")
            for name, value in scope.get("headers", [])
            if bytes(name).lower() == b"host"
        ]
        host = host_values[0] if len(host_values) == 1 else ""
        if is_loopback_host_header(host) or _host_matches(
            host_header_hostname(host), self.allowed_hosts
        ):
            await self.app(scope, receive, send)
            return

        response = JSONResponse(
            status_code=403,
            content={
                "detail": (
                    "Local no-auth mode only accepts requests addressed to a "
                    "loopback host (localhost, 127.0.0.1, ::1)"
                )
            },
        )
        await response(scope, receive, send)


__all__ = [
    "LocalNoAuthHostGuardMiddleware",
    "host_header_hostname",
    "is_loopback_host_header",
    "parse_allowed_hosts",
]
