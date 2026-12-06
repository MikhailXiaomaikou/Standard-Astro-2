"""Foundry reviewer/admin authority uses the same token authority as HTTP auth.

Foundry decoded the bearer token itself and only loaded the account, so a
token issued before a password change kept reviewer authority after every
other route had started rejecting it.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
import jwt

from app.api import foundry
from app.auth import hash_password
from app.config import settings
from app.models.schemas import User

PASSWORD = "correct-horse-battery"
REVIEWER = "foundry-reviewer"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "signup_mode", "public")


def _request(token: str) -> SimpleNamespace:
    return SimpleNamespace(headers={"Authorization": f"Bearer {token}"})


async def _register_reviewer(app_client, monkeypatch) -> tuple[str, uuid.UUID]:
    # Register first: a listed reviewer name can no longer be claimed afterwards.
    response = await app_client.post(
        "/api/auth/register", json={"username": REVIEWER, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    monkeypatch.setenv("FOUNDRY_HUMAN_REVIEWER_USERNAMES", REVIEWER)
    return token, uuid.UUID(claims["sub"])


async def test_current_token_of_a_listed_reviewer_is_accepted(
    app_client, db_session, monkeypatch
):
    token, user_id = await _register_reviewer(app_client, monkeypatch)

    reviewer = await foundry.require_foundry_human_reviewer(_request(token), db_session)

    assert reviewer.id == user_id
    assert await foundry._admin_actor(_request(token), db_session) == ("HUMAN_ADMIN", user_id)


async def test_token_issued_before_a_password_change_loses_reviewer_authority(
    app_client, db_session, monkeypatch
):
    token, user_id = await _register_reviewer(app_client, monkeypatch)
    user = await db_session.get(User, user_id)
    user.password_hash = hash_password("a-brand-new-password")
    await db_session.commit()

    with pytest.raises(HTTPException) as refused:
        await foundry.require_foundry_human_reviewer(_request(token), db_session)

    assert refused.value.status_code == 403
    assert await foundry._admin_actor(_request(token), db_session) == ("AI_SERVICE", None)
