"""Google sign-in must never bind an identity to an account by e-mail match.

Username accounts store a generated ``<username>@users.standardastro.app``
address.  Before the fix, a Google token asserting that address was linked to
the matching password account and logged the caller in as its owner.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.api import auth as auth_api
from app.auth import hash_password
from app.config import settings
from app.models.schemas import User
from app.utils.usernames import internal_email_for_username


def _google_payload(**overrides) -> dict:
    # Google's tokeninfo endpoint returns booleans as strings.
    payload = {
        "sub": "google-sub-0001",
        "email": "astronomer@example.org",
        "email_verified": "true",
        "name": "Ada Astronomer",
        "picture": "https://example.org/a.png",
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def google_identity(monkeypatch):
    """Configure Google login and let a test choose the verified token payload."""

    monkeypatch.setattr(settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(settings, "signup_mode", "public")
    current: dict = {}

    async def fake_verify(_credential: str) -> dict:
        return dict(current)

    monkeypatch.setattr(auth_api, "_verify_google_token", fake_verify)

    def set_payload(**overrides) -> None:
        current.clear()
        current.update(_google_payload(**overrides))

    return set_payload


async def _password_account(db_session, username: str) -> User:
    user = User(
        username=username,
        email=internal_email_for_username(username),
        password_hash=hash_password("correct-horse-battery"),
        subscription_tier="starter",
        display_name=username,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _profile(app_client, token: str) -> dict:
    response = await app_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_google_token_with_synthetic_email_cannot_take_over_password_account(
    app_client, db_session, google_identity
):
    victim = await _password_account(db_session, "alice")
    google_identity(sub="attacker-sub", email=victim.email, name="alice")

    response = await app_client.post("/api/auth/google", json={"credential": "x"})

    assert response.status_code == 400, response.text
    assert "access_token" not in response.json()
    await db_session.refresh(victim)
    assert victim.google_id is None


async def test_synthetic_email_is_refused_even_without_a_matching_account(
    app_client, db_session, google_identity
):
    google_identity(email="nobody-yet@users.standardastro.app")

    response = await app_client.post("/api/auth/google", json={"credential": "x"})

    assert response.status_code == 400, response.text
    rows = (await db_session.execute(select(User))).scalars().all()
    assert rows == []


@pytest.mark.parametrize("flag", ["false", "False", False, None, "0", ""])
async def test_unverified_google_email_is_refused(
    app_client, db_session, google_identity, flag
):
    # The string "false" is truthy; a truthiness test accepted it.
    google_identity(email_verified=flag)

    response = await app_client.post("/api/auth/google", json={"credential": "x"})

    assert response.status_code == 400, response.text
    assert (await db_session.execute(select(User))).scalars().all() == []


async def test_existing_account_with_same_real_email_is_not_linked(
    app_client, db_session, google_identity
):
    # The model records no proof that this account's owner controls the
    # mailbox, so a matching Google address must not be bound to it.
    existing = User(
        username="legacy",
        email="Astronomer@Example.org",
        password_hash=hash_password("correct-horse-battery"),
        subscription_tier="solo",
    )
    db_session.add(existing)
    await db_session.commit()
    google_identity(email="astronomer@example.org")

    response = await app_client.post("/api/auth/google", json={"credential": "x"})

    assert response.status_code == 409, response.text
    await db_session.refresh(existing)
    assert existing.google_id is None


async def test_new_google_user_is_created_and_can_sign_in_again(
    app_client, db_session, google_identity
):
    google_identity()

    first = await app_client.post("/api/auth/google", json={"credential": "x"})
    assert first.status_code == 200, first.text
    created = await _profile(app_client, first.json()["access_token"])
    assert created["email"] == "astronomer@example.org"
    assert created["google_linked"] is True
    assert created["subscription_tier"] == "starter"

    # Returning user: same Google subject, even if the address changed case.
    google_identity(email="Astronomer@Example.org", name="Ada A.")
    second = await app_client.post("/api/auth/google", json={"credential": "x"})
    assert second.status_code == 200, second.text
    returning = await _profile(app_client, second.json()["access_token"])
    assert returning["id"] == created["id"]
    assert returning["display_name"] == "Ada A."

    rows = (await db_session.execute(select(User))).scalars().all()
    assert len(rows) == 1


async def test_returning_google_user_is_matched_by_subject_not_by_email(
    app_client, db_session, google_identity
):
    google_identity(sub="sub-a", email="first@example.org")
    first = await app_client.post("/api/auth/google", json={"credential": "x"})
    assert first.status_code == 200, first.text
    owner = await _profile(app_client, first.json()["access_token"])

    # A different Google identity that now asserts the same address is a
    # different person as far as this application can tell.
    google_identity(sub="sub-b", email="first@example.org")
    other = await app_client.post("/api/auth/google", json={"credential": "x"})
    assert other.status_code == 409, other.text

    stored = (
        await db_session.execute(select(User).where(User.google_id == "sub-a"))
    ).scalar_one()
    assert str(stored.id) == owner["id"]


async def test_password_login_is_unaffected(app_client, db_session, google_identity):
    await _password_account(db_session, "alice")

    response = await app_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "correct-horse-battery"},
    )

    assert response.status_code == 200, response.text
    profile = await _profile(app_client, response.json()["access_token"])
    assert profile["username"] == "alice"
    assert profile["google_linked"] is False


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("alice@users.standardastro.app", True),
        ("ALICE@Users.StandardAstro.App.", True),
        ("x@sub.users.standardastro.app", True),
        ("local-dev@localhost", True),
        ("not-an-address", True),
        ("", True),
        ("astronomer@example.org", False),
        ("someone@standardastro.app", False),
    ],
)
def test_placeholder_email_classification(email, expected):
    from app.utils.usernames import is_placeholder_email

    assert is_placeholder_email(email) is expected
