"""Fail-closed request-body limits, including streamed/chunked bodies.

The ASGI server is not required to provide ``Content-Length``.  Checking that
header alone therefore leaves the limit bypassable with chunked transfer
encoding.  Every route has an explicit byte limit: bounded request families
are buffered, counted and replayed to the application after the size gate
passes, while file uploads are counted as they stream so a large upload is
never held in memory by this middleware.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.responses import JSONResponse

from app.auth import decode_token, local_dev_no_auth_enabled
from app.config import settings
from app.services.evidence_pack_v2 import EVIDENCE_PACK_V2_MAX_ARCHIVE_BYTES


DEFAULT_MAX_REQUEST_BODY = 1_048_576  # 1 MiB
FOUNDRY_DEMO_REPORT_MAX_REQUEST_BODY = 4 * 1_048_576
FOUNDRY_REGISTRY_IMPORT_MAX_REQUEST_BODY = 10 * 1_048_576
RESEARCH_EVIDENCE_PACK_VERIFY_MAX_REQUEST_BODY = 32 * 1_048_576
# Chat exports carry the transcript plus base64 figures, so a signed-in caller
# may send more than the default.  Paper drafts are text-only JSON.
EXPORT_MAX_REQUEST_BODY = 16 * 1_048_576
PAPER_MAX_REQUEST_BODY = 4 * 1_048_576
# Multipart framing (boundaries and part headers) around one uploaded file.
UPLOAD_MULTIPART_OVERHEAD = 1_048_576

_FOUNDRY_DEMO_REPORT_PATH_RE = re.compile(
    r"^/api/internal/foundry/validation-runs/"
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/demo-report$"
)
_FOUNDRY_REGISTRY_IMPORT_PATH = "/api/internal/foundry/registry-releases/import"
_RESEARCH_EVIDENCE_PACK_VERIFY_PATH = "/api/research/evidence-packs/verify"
_PUBLIC_EVIDENCE_PACK_VERIFY_PATH = "/api/public/evidence-packs/verify"

# The larger caps below apply only to a caller that presents a valid login
# token (or to local no-auth mode).  Anonymous requests to the same paths keep
# the 1 MiB default, so an unauthenticated client cannot make the server
# buffer or spool a large body.  Do not add ``/api/internal/foundry`` here: the
# two Foundry callbacks above have separate, exact caps and every other
# internal callback stays at the conservative default.
_UPLOAD_PATHS = frozenset(
    {
        "/api/data/fits/upload",
        "/api/data/files/upload",
        "/api/integration/votable/upload",
    }
)
_EXPORT_PREFIX = "/api/export/"
_PAPER_PREFIX = "/api/paper/"


def upload_request_body_limit() -> int:
    """Byte limit for one multipart upload request (file plus framing)."""

    return int(settings.max_upload_size) + UPLOAD_MULTIPART_OVERHEAD


def request_body_is_streamed(path: str) -> bool:
    """Whether the limit for ``path`` is enforced without buffering the body."""

    return path in _UPLOAD_PATHS


def request_body_limit_for_path(path: str, *, authenticated: bool = False) -> int:
    """Return the exact byte limit for a request to ``path``."""

    if _FOUNDRY_DEMO_REPORT_PATH_RE.fullmatch(path):
        return FOUNDRY_DEMO_REPORT_MAX_REQUEST_BODY
    if path == _FOUNDRY_REGISTRY_IMPORT_PATH:
        return FOUNDRY_REGISTRY_IMPORT_MAX_REQUEST_BODY
    if path == _RESEARCH_EVIDENCE_PACK_VERIFY_PATH:
        return RESEARCH_EVIDENCE_PACK_VERIFY_MAX_REQUEST_BODY
    if path == _PUBLIC_EVIDENCE_PACK_VERIFY_PATH:
        return EVIDENCE_PACK_V2_MAX_ARCHIVE_BYTES
    if authenticated:
        if path in _UPLOAD_PATHS:
            return upload_request_body_limit()
        if path.startswith(_EXPORT_PREFIX):
            return EXPORT_MAX_REQUEST_BODY
        if path.startswith(_PAPER_PREFIX):
            return PAPER_MAX_REQUEST_BODY
    return DEFAULT_MAX_REQUEST_BODY


def _has_authenticated_tier(path: str) -> bool:
    return (
        path in _UPLOAD_PATHS
        or path.startswith(_EXPORT_PREFIX)
        or path.startswith(_PAPER_PREFIX)
    )


def _bearer_token(scope: dict[str, Any]) -> str | None:
    for name, value in scope.get("headers", []):
        if bytes(name).lower() != b"authorization":
            continue
        try:
            header = bytes(value).decode("latin-1")
        except UnicodeDecodeError:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        return token.strip()
    return None


async def _token_account_is_current(scope: dict[str, Any], token: str) -> bool:
    """Whether the token still belongs to an active account.

    A correctly signed token outlives the account behind it: the account can
    be disabled, deleted or have its password changed while the token has not
    yet expired.  The larger body caps are for current users, so this asks
    the same authority the routes use (``resolve_token_user``) through the
    application's own database dependency, including any override.
    """

    from app.auth import resolve_token_user
    from app.models.database import get_db

    application = scope.get("app")
    overrides = getattr(application, "dependency_overrides", None) or {}
    provider = overrides.get(get_db, get_db)
    resource = provider()
    if inspect.isasyncgen(resource):
        try:
            session = await resource.__anext__()
            await resolve_token_user(token, session)
        finally:
            await resource.aclose()
        return True
    session = await resource if inspect.isawaitable(resource) else resource
    await resolve_token_user(token, session)
    return True


async def _caller_presents_valid_login(scope: dict[str, Any]) -> bool:
    """Pre-dispatch check that picks the body-size tier.

    The signature and expiry are checked first so a forged or expired token
    costs no database work.  Any failure, including a database error, selects
    the conservative anonymous tier; the route's own dependency still decides
    whether the request is served.
    """

    if local_dev_no_auth_enabled():
        return True
    token = _bearer_token(scope)
    if token is None:
        return False
    try:
        decode_token(token)
        return await _token_account_is_current(scope, token)
    except Exception:
        return False


class RequestBodyLimitMiddleware:
    """Enforce actual request bytes before a bounded request reaches a route."""

    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self.app = app

    @staticmethod
    async def _reject(scope: dict[str, Any], receive: Any, send: Any, *, detail: str) -> None:
        response = JSONResponse(status_code=413, content={"detail": detail})
        await response(scope, receive, send)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        authenticated = _has_authenticated_tier(path) and await _caller_presents_valid_login(scope)
        limit = request_body_limit_for_path(path, authenticated=authenticated)

        content_length_values = [
            value
            for name, value in scope.get("headers", [])
            if bytes(name).lower() == b"content-length"
        ]
        if len(content_length_values) > 1:
            await self._reject(
                scope,
                receive,
                send,
                detail="Ambiguous Content-Length",
            )
            return
        if content_length_values:
            try:
                declared_length = int(bytes(content_length_values[0]).decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                await self._reject(
                    scope,
                    receive,
                    send,
                    detail="Invalid Content-Length",
                )
                return
            if declared_length < 0 or declared_length > limit:
                await self._reject(
                    scope,
                    receive,
                    send,
                    detail="Request body too large",
                )
                return

        if authenticated and request_body_is_streamed(path):
            await self._stream_with_limit(scope, receive, send, limit=limit)
            return

        buffered: list[dict[str, Any]] = []
        observed_bytes = 0
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "http.disconnect":
                buffered.append(message)
                break
            if message_type != "http.request":
                buffered.append(message)
                continue
            body = bytes(message.get("body") or b"")
            observed_bytes += len(body)
            if observed_bytes > limit:
                await self._reject(
                    scope,
                    receive,
                    send,
                    detail="Request body too large",
                )
                return
            buffered.append({**message, "body": body})
            if not message.get("more_body", False):
                break

        position = 0

        async def replay_receive() -> dict[str, Any]:
            nonlocal position
            if position < len(buffered):
                message = buffered[position]
                position += 1
                return message
            # Once the buffered request body has been replayed, hand control
            # back to the real ASGI receive channel.  Streaming responses use
            # it to wait for ``http.disconnect``.  Returning another synthetic
            # ``http.request`` here violates Starlette's consumed-body state
            # machine and breaks otherwise valid SSE/chat responses.
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _stream_with_limit(
        self,
        scope: dict[str, Any],
        receive: Any,
        send: Any,
        *,
        limit: int,
    ) -> None:
        """Count body bytes as the route reads them and stop at ``limit``.

        Nothing is buffered here.  Once the limit is crossed the client gets a
        413, the route sees a disconnect instead of further body bytes, and
        anything the route tries to send afterwards is dropped.
        """

        observed_bytes = 0
        response_started = False
        rejected = False

        async def limited_receive() -> dict[str, Any]:
            nonlocal observed_bytes, rejected
            if rejected:
                return {"type": "http.disconnect"}
            message = await receive()
            if message.get("type") != "http.request":
                return message
            observed_bytes += len(message.get("body") or b"")
            if observed_bytes <= limit:
                return message
            rejected = True
            if not response_started:
                await self._reject(
                    scope,
                    receive,
                    send,
                    detail="Request body too large",
                )
            return {"type": "http.disconnect"}

        async def guarded_send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if rejected:
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        await self.app(scope, limited_receive, guarded_send)


__all__ = [
    "DEFAULT_MAX_REQUEST_BODY",
    "EXPORT_MAX_REQUEST_BODY",
    "FOUNDRY_DEMO_REPORT_MAX_REQUEST_BODY",
    "FOUNDRY_REGISTRY_IMPORT_MAX_REQUEST_BODY",
    "PAPER_MAX_REQUEST_BODY",
    "RESEARCH_EVIDENCE_PACK_VERIFY_MAX_REQUEST_BODY",
    "RequestBodyLimitMiddleware",
    "request_body_is_streamed",
    "request_body_limit_for_path",
    "upload_request_body_limit",
]
