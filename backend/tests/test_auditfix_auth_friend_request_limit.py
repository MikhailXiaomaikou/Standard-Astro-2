"""Friend requests are rate limited per account.

``POST /api/team/friends/request`` answers 404 for an address with no account,
so it can be used to test whether an address is registered. The schema has no
request addressed to an e-mail, so the answer cannot be made uniform without a
migration; the endpoint is instead limited to ten requests a minute for each
account. Before the fix only the global 100/minute default applied.
"""

from __future__ import annotations

import uuid

import pytest

from app.config import settings
from app.rate_limit import limiter

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "signup_mode", "public")


@pytest.fixture(autouse=True)
def rate_limiting_on(monkeypatch):
    # The suite runs with RATE_LIMIT_ENABLED=false; this test is about the limit.
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    yield
    limiter.reset()


async def _headers(app_client, username: str) -> dict:
    created = await app_client.post(
        "/api/auth/register", json={"username": username, "password": PASSWORD}
    )
    assert created.status_code == 201, created.text
    return {"Authorization": f"Bearer {created.json()['access_token']}"}


async def test_friend_request_probing_is_limited_per_account(app_client):
    prober = await _headers(app_client, f"prober{uuid.uuid4().hex[:10]}")
    bystander = await _headers(app_client, f"bystander{uuid.uuid4().hex[:10]}")

    statuses = []
    for index in range(11):
        response = await app_client.post(
            "/api/team/friends/request",
            json={"email": f"nobody{index}-{uuid.uuid4().hex[:8]}@example.org"},
            headers=prober,
        )
        statuses.append(response.status_code)

    assert statuses[:10] == [404] * 10
    assert statuses[10] == 429

    # The limit is keyed by account, so another user is not affected.
    other = await app_client.post(
        "/api/team/friends/request",
        json={"email": f"nobody-{uuid.uuid4().hex[:8]}@example.org"},
        headers=bystander,
    )
    assert other.status_code == 404
