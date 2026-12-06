"""Explicit per-route body limits replace the blanket export/paper exemptions.

Before the fix ``/api/export/`` and ``/api/paper/`` had no limit at all, so an
anonymous client could post tens of MiB that the server buffered, while the
exemption written for uploads named a path (``/api/data/upload``) that matches
no route: the real upload route was capped at 1 MiB although 100 MB uploads
are advertised.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.auth import create_access_token
from app.config import settings
from app.middleware import request_body_limit as body_limit
from app.middleware.request_body_limit import (
    DEFAULT_MAX_REQUEST_BODY,
    RequestBodyLimitMiddleware,
    request_body_limit_for_path,
)

MIB = 1_048_576
UPLOAD_PATH = "/api/data/files/upload"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ── anonymous callers keep the default cap ──────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "/api/export/report/markdown",
        "/api/export/report/from-chat",
        "/api/export/report/bibtex",
        "/api/export/workflow/python",
        "/api/paper/generate",
        "/api/data/files/upload",
        "/api/data/fits/upload",
    ],
)
async def test_anonymous_large_body_is_rejected_before_the_route(app_client, path):
    response = await app_client.post(
        path,
        content=b"x" * (2 * MIB),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413, response.text


@pytest.mark.parametrize(
    "authorization",
    ["Bearer not-a-token", "Basic dXNlcjpwYXNz", "Bearer "],
)
async def test_invalid_credentials_do_not_unlock_the_larger_cap(
    app_client, authorization
):
    response = await app_client.post(
        "/api/export/report/markdown",
        content=b"x" * (2 * MIB),
        headers={"Content-Type": "application/json", "Authorization": authorization},
    )

    assert response.status_code == 413, response.text


async def test_anonymous_small_export_still_works(app_client):
    response = await app_client.post(
        "/api/export/report/from-chat",
        json={"messages": [{"role": "user", "content": "hello"}], "title": "t"},
    )

    assert response.status_code == 200, response.text


# ── signed-in callers get an explicit, finite cap ───────────────────────────


async def test_signed_in_export_accepts_multi_mib_but_not_unbounded(
    app_client, test_user
):
    _user, token = test_user
    accepted = await app_client.post(
        "/api/export/report/from-chat",
        json={"messages": [{"role": "user", "content": "x" * (2 * MIB)}], "title": "t"},
        headers=_bearer(token),
    )
    assert accepted.status_code == 200, accepted.text[:200]

    rejected = await app_client.post(
        "/api/export/report/from-chat",
        content=b"x" * (body_limit.EXPORT_MAX_REQUEST_BODY + 1),
        headers={"Content-Type": "application/json", **_bearer(token)},
    )
    assert rejected.status_code == 413, rejected.text[:200]


async def test_signed_in_paper_request_has_its_own_cap(app_client, test_user):
    _user, token = test_user
    rejected = await app_client.post(
        "/api/paper/generate",
        content=b"x" * (body_limit.PAPER_MAX_REQUEST_BODY + 1),
        headers={"Content-Type": "application/json", **_bearer(token)},
    )

    assert rejected.status_code == 413, rejected.text[:200]


def test_limits_are_explicit_for_every_path():
    upload_limit = settings.max_upload_size + body_limit.UPLOAD_MULTIPART_OVERHEAD

    for path in (
        "/api/data/files/upload",
        "/api/data/fits/upload",
        "/api/integration/votable/upload",
    ):
        assert request_body_limit_for_path(path, authenticated=True) == upload_limit
        assert request_body_limit_for_path(path) == DEFAULT_MAX_REQUEST_BODY

    assert (
        request_body_limit_for_path("/api/export/report/latex", authenticated=True)
        == body_limit.EXPORT_MAX_REQUEST_BODY
    )
    assert (
        request_body_limit_for_path("/api/paper/generate", authenticated=True)
        == body_limit.PAPER_MAX_REQUEST_BODY
    )
    # No path is unlimited, and paths that match no upload route get nothing.
    for path in (
        "/api/export/report/latex",
        "/api/paper/generate",
        "/api/data/upload",
        "/api/data/upload/anything",
        "/api/integration/jupyter/export",
        "/api/workspace/batch-upload",
        "/api/chat/message",
    ):
        assert request_body_limit_for_path(path) == DEFAULT_MAX_REQUEST_BODY
    for path in ("/api/data/upload", "/api/chat/message"):
        assert (
            request_body_limit_for_path(path, authenticated=True)
            == DEFAULT_MAX_REQUEST_BODY
        )


# ── the real upload route gets the advertised limit ─────────────────────────


async def test_signed_in_upload_above_one_mib_reaches_the_route(
    app_client, test_user, monkeypatch
):
    _user, token = test_user
    seen: dict[str, Any] = {}

    def stop_after_size_checks(storage_path, **_kwargs):
        # The route reads and size-checks the whole file before this call.
        seen["storage_path"] = storage_path
        raise RuntimeError("stop before touching storage")

    monkeypatch.setattr(
        "app.services.artifact_cleanup.stage_artifact_cleanup_sync",
        stop_after_size_checks,
    )

    response = await app_client.post(
        UPLOAD_PATH,
        files={"file": ("table.csv", b"a,b\n" + b"1,2\n" * 400_000, "text/csv")},
        headers=_bearer(token),
    )

    assert response.status_code != 413, response.text
    assert "storage_path" in seen, response.text
    assert seen["storage_path"].endswith("_table.csv")


# ── uploads are counted while they stream, not after buffering ──────────────


def _upload_scope(token: str | None, *, content_length: int | None = None) -> dict:
    headers = [(b"content-type", b"multipart/form-data; boundary=x")]
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode("ascii")))
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode("ascii")))
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": UPLOAD_PATH,
        "raw_path": UPLOAD_PATH.encode("ascii"),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("203.0.113.9", 12345),
        "server": ("test", 443),
    }


async def _run_upload(
    token: str | None,
    chunks: list[bytes],
    *,
    content_length: int | None = None,
) -> dict[str, Any]:
    """Drive the middleware with a chunked upload and record the interleaving."""

    events: list[str] = []
    downstream_bytes = 0
    saw_disconnect = False
    pending = list(chunks)

    async def receive() -> dict[str, Any]:
        if pending:
            chunk = pending.pop(0)
            events.append("client-chunk")
            return {"type": "http.request", "body": chunk, "more_body": bool(pending)}
        return {"type": "http.disconnect"}

    async def downstream(scope, receive, send) -> None:
        nonlocal downstream_bytes, saw_disconnect
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                saw_disconnect = True
                break
            events.append("route-chunk")
            downstream_bytes += len(message.get("body") or b"")
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await RequestBodyLimitMiddleware(downstream)(
        _upload_scope(token, content_length=content_length), receive, send
    )
    statuses = [m["status"] for m in sent if m["type"] == "http.response.start"]
    return {
        "statuses": statuses,
        "events": events,
        "downstream_bytes": downstream_bytes,
        "saw_disconnect": saw_disconnect,
        "unread_chunks": len(pending),
    }


def _treat_token_account_as_current(monkeypatch) -> None:
    """These tests drive the middleware alone, with no application database."""

    async def _current(_scope, _token) -> bool:
        return True

    monkeypatch.setattr(body_limit, "_token_account_is_current", _current)


async def test_streamed_upload_is_passed_through_without_buffering(monkeypatch):
    _treat_token_account_as_current(monkeypatch)
    monkeypatch.setattr(settings, "max_upload_size", 4 * MIB)
    token = create_access_token(uuid.uuid4())

    result = await _run_upload(token, [b"x" * MIB] * 3)

    assert result["statuses"] == [204]
    assert result["downstream_bytes"] == 3 * MIB
    # Each chunk reaches the route before the next one is read from the
    # client; a buffering limiter would read all three first.
    assert result["events"] == ["client-chunk", "route-chunk"] * 3


async def test_streamed_upload_is_cut_off_at_the_limit(monkeypatch):
    _treat_token_account_as_current(monkeypatch)
    monkeypatch.setattr(settings, "max_upload_size", MIB)
    token = create_access_token(uuid.uuid4())
    limit = MIB + body_limit.UPLOAD_MULTIPART_OVERHEAD

    # No Content-Length: only counting actual bytes can stop this upload.
    result = await _run_upload(token, [b"x" * MIB] * 6)

    assert result["statuses"] == [413]
    assert result["downstream_bytes"] <= limit
    assert result["saw_disconnect"] is True
    # The middleware stops reading as soon as the limit is crossed.
    assert result["unread_chunks"] == 3


async def test_declared_oversize_upload_is_rejected_before_reading(monkeypatch):
    _treat_token_account_as_current(monkeypatch)
    monkeypatch.setattr(settings, "max_upload_size", MIB)
    token = create_access_token(uuid.uuid4())

    result = await _run_upload(token, [b"x" * MIB] * 6, content_length=6 * MIB)

    assert result["statuses"] == [413]
    assert result["events"] == []


async def test_anonymous_streamed_upload_keeps_the_default_cap(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_size", 4 * MIB)

    result = await _run_upload(None, [b"x" * MIB] * 3)

    assert result["statuses"] == [413]
    assert result["downstream_bytes"] == 0


# ── the larger cap follows the account, not just the signature ──────────────


async def test_token_without_an_account_keeps_the_default_cap(app_client):
    # Correctly signed and unexpired, but no such account (deleted, or never
    # existed).  The route would answer 401 only after the body was read.
    ghost = create_access_token(uuid.uuid4())

    response = await app_client.post(
        "/api/export/report/markdown",
        content=b"{" + b" " * (2 * MIB) + b"}",
        headers={"Content-Type": "application/json", **_bearer(ghost)},
    )

    assert response.status_code == 413


async def test_token_without_an_account_cannot_stream_an_upload(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_size", 4 * MIB)
    ghost = create_access_token(uuid.uuid4())

    result = await _run_upload(ghost, [b"x" * MIB] * 3)

    assert result["statuses"] == [413]
    assert result["downstream_bytes"] == 0


async def test_account_lookup_failure_selects_the_default_cap(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_size", 4 * MIB)

    async def _broken(_scope, _token) -> bool:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(body_limit, "_token_account_is_current", _broken)

    result = await _run_upload(create_access_token(uuid.uuid4()), [b"x" * MIB] * 3)

    assert result["statuses"] == [413]
    assert result["downstream_bytes"] == 0
