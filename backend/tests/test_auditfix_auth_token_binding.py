"""Login tokens are bound to the account's current credential, on every transport.

Before the fix a token carried only ``sub`` and ``exp``: it stayed valid after
the password was replaced, and the WebSocket handshake checked the signature
alone, so a disabled or deleted account could keep a socket open.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth import create_access_token, hash_password
from app.config import settings
from app.models.schemas import User

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "signup_mode", "public")


def _claims(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _register(app_client, username: str = "token-owner") -> tuple[str, str]:
    response = await app_client.post(
        "/api/auth/register", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    return token, _claims(token)["sub"]


async def _load(db_session, user_id: str) -> User:
    return await db_session.get(User, uuid.UUID(user_id))


# ── S7: token contents and revocation ───────────────────────────────────────


async def test_issued_token_carries_issue_time_and_credential_binding(app_client):
    token, _user_id = await _register(app_client)

    claims = _claims(token)

    assert isinstance(claims["iat"], int)
    assert claims["exp"] > claims["iat"]
    assert isinstance(claims["cv"], str) and len(claims["cv"]) == 32
    # The binding is a keyed digest, never the stored hash itself.
    assert "$2" not in claims["cv"]


async def test_token_issued_before_a_password_change_is_rejected(
    app_client, db_session
):
    old_token, user_id = await _register(app_client)
    assert (
        await app_client.get("/api/auth/me", headers=_bearer(old_token))
    ).status_code == 200

    user = await _load(db_session, user_id)
    user.password_hash = hash_password("a-brand-new-password")
    await db_session.commit()

    stale = await app_client.get("/api/auth/me", headers=_bearer(old_token))
    assert stale.status_code == 401, stale.text

    # A token issued under the new credential works.
    login = await app_client.post(
        "/api/auth/login",
        json={"username": "token-owner", "password": "a-brand-new-password"},
    )
    assert login.status_code == 200, login.text
    fresh = await app_client.get(
        "/api/auth/me", headers=_bearer(login.json()["access_token"])
    )
    assert fresh.status_code == 200, fresh.text


async def test_token_from_one_account_does_not_verify_for_another(
    app_client, db_session
):
    token_a, _id_a = await _register(app_client, "owner-a")
    _token_b, id_b = await _register(app_client, "owner-b")

    # The binding covers the account id as well as the credential, so A's
    # binding is not valid under B's subject.
    forged = jwt.encode(
        {**_claims(token_a), "sub": id_b},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = await app_client.get("/api/auth/me", headers=_bearer(forged))
    assert response.status_code == 401, response.text


async def test_optional_auth_treats_a_stale_token_as_anonymous(
    app_client, db_session
):
    from app.auth import get_optional_user
    from fastapi.security import HTTPAuthorizationCredentials

    old_token, user_id = await _register(app_client)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=old_token)
    assert (await get_optional_user(creds, db_session)).id == uuid.UUID(user_id)

    user = await _load(db_session, user_id)
    user.password_hash = hash_password("a-brand-new-password")
    await db_session.commit()

    assert await get_optional_user(creds, db_session) is None


async def test_admin_check_rejects_a_stale_token(app_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "admin_secret", "admin-secret-for-tests")
    monkeypatch.delenv("ENV", raising=False)
    token, user_id = await _register(app_client)
    user = await _load(db_session, user_id)
    user.subscription_tier = "admin"
    await db_session.commit()
    probe = "/api/chat/_debug_last_prompt"
    assert (await app_client.get(probe, headers=_bearer(token))).status_code == 200

    user.password_hash = hash_password("a-brand-new-password")
    await db_session.commit()

    assert (await app_client.get(probe, headers=_bearer(token))).status_code == 403


async def test_token_without_binding_still_works_until_it_expires(
    app_client, test_user
):
    # Tokens minted before the claim existed (and service-minted tokens that
    # hold no row) carry no binding; they age out with JWT_EXPIRE_MINUTES.
    user, token = test_user
    assert "cv" not in _claims(token)

    response = await app_client.get("/api/auth/me", headers=_bearer(token))

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(user.id)


# ── S6: the WebSocket handshake applies the same account checks ─────────────


class _FakeWebSocket:
    def __init__(self, token: str):
        self.query_params = {"token": token}
        self.headers: dict[str, str] = {}
        self.closed: SimpleNamespace | None = None

    async def close(self, code: int, reason: str = "") -> None:
        self.closed = SimpleNamespace(code=code, reason=reason)


@pytest.fixture
def ws_on_test_database(monkeypatch, db_session):
    from app.api import ws

    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setattr(
        ws,
        "async_session",
        async_sessionmaker(db_session.bind, class_=AsyncSession, expire_on_commit=False),
    )
    return ws


async def test_websocket_accepts_an_active_account(
    app_client, db_session, ws_on_test_database
):
    token, user_id = await _register(app_client)
    socket = _FakeWebSocket(token)

    resolved = await ws_on_test_database._authenticate_ws(socket)

    assert str(resolved) == user_id
    assert socket.closed is None


@pytest.mark.parametrize("status", ["DISABLED", "DELETION_PENDING"])
async def test_websocket_rejects_a_disabled_or_deleting_account(
    app_client, db_session, ws_on_test_database, status
):
    token, user_id = await _register(app_client)
    user = await _load(db_session, user_id)
    user.account_status = status
    await db_session.commit()
    socket = _FakeWebSocket(token)

    resolved = await ws_on_test_database._authenticate_ws(socket)

    assert resolved is None
    assert socket.closed is not None and socket.closed.code == 4401


async def test_websocket_rejects_a_deleted_account(
    app_client, db_session, ws_on_test_database
):
    token, user_id = await _register(app_client)
    await db_session.delete(await _load(db_session, user_id))
    await db_session.commit()
    socket = _FakeWebSocket(token)

    assert await ws_on_test_database._authenticate_ws(socket) is None
    assert socket.closed is not None and socket.closed.code == 4401


async def test_websocket_rejects_a_token_issued_before_a_password_change(
    app_client, db_session, ws_on_test_database
):
    token, user_id = await _register(app_client)
    user = await _load(db_session, user_id)
    user.password_hash = hash_password("a-brand-new-password")
    await db_session.commit()
    socket = _FakeWebSocket(token)

    assert await ws_on_test_database._authenticate_ws(socket) is None
    assert socket.closed is not None and socket.closed.code == 4401


async def test_websocket_rejects_a_token_for_an_unknown_account(ws_on_test_database):
    socket = _FakeWebSocket(create_access_token(uuid.uuid4()))

    assert await ws_on_test_database._authenticate_ws(socket) is None
    assert socket.closed is not None and socket.closed.code == 4401
