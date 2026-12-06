"""Usernames named in an operator allowlist cannot be claimed by self-service.

``ADMIN_USERNAMES`` (and the reviewer allowlists) grant rights to whoever
holds a listed username, and usernames are chosen at registration.  Before
the fix anyone could register a listed name that happened to be free and pass
the JWT admin check.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.api import auth as auth_api
from app.config import settings
from app.models.schemas import User

ADMIN_SECRET = "bootstrap-secret-for-tests-0123456789"
# An admin-only route that needs no further setup.
ADMIN_PROBE = "/api/chat/_debug_last_prompt"


@pytest.fixture(autouse=True)
def operator_allowlists(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "ops-admin, Root")
    monkeypatch.setenv("SCIENTIFIC_REVIEWER_USERNAMES", "reviewer-one")
    monkeypatch.setenv("FOUNDRY_HUMAN_REVIEWER_USERNAMES", "foundry-reviewer")
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "admin_secret", ADMIN_SECRET)
    monkeypatch.setattr(settings, "signup_mode", "public")


async def _register(app_client, username: str, **headers):
    return await app_client.post(
        "/api/auth/register",
        json={"username": username, "password": "correct-horse-battery"},
        headers=headers,
    )


def _bearer(response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.parametrize(
    "username", ["ops-admin", "Ops-Admin", "root", "reviewer-one", "foundry-reviewer"]
)
async def test_listed_username_cannot_be_self_registered(
    app_client, db_session, username
):
    response = await _register(app_client, username)

    # Same answer as a taken name: the allowlist is not disclosed.
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "Username already registered"
    assert (await db_session.execute(select(User))).scalars().all() == []


async def test_wrong_bootstrap_secret_does_not_unlock_listed_username(app_client):
    response = await _register(
        app_client, "ops-admin", **{"X-Admin-Secret": "not-the-secret"}
    )

    assert response.status_code == 400, response.text


async def test_operator_bootstraps_listed_admin_with_the_admin_secret(app_client):
    created = await _register(
        app_client, "ops-admin", **{"X-Admin-Secret": ADMIN_SECRET}
    )
    assert created.status_code == 201, created.text

    # The bootstrapped account is an admin through its ordinary login token.
    probe = await app_client.get(ADMIN_PROBE, headers=_bearer(created))
    assert probe.status_code == 200, probe.text


async def test_ordinary_registration_is_unaffected_and_not_admin(app_client):
    created = await _register(app_client, "ordinary-user")
    assert created.status_code == 201, created.text

    probe = await app_client.get(ADMIN_PROBE, headers=_bearer(created))
    assert probe.status_code == 403, probe.text


async def _new_invitation(app_client) -> str:
    response = await app_client.post(
        "/api/auth/invitations",
        json={"count": 1, "label": "test"},
        headers={"X-Admin-Secret": ADMIN_SECRET},
    )
    assert response.status_code == 201, response.text
    return response.json()["invitations"][0]


async def test_invitation_cannot_be_redeemed_into_a_listed_username(
    app_client, monkeypatch
):
    monkeypatch.setattr(settings, "signup_mode", "invite_only")
    key = await _new_invitation(app_client)
    body = {
        "invitation_key": key,
        "username": "Ops-Admin",
        "password": "correct-horse-battery",
    }

    refused = await app_client.post("/api/auth/invitations/redeem", json=body)
    assert refused.status_code == 400, refused.text

    # The invitation is still usable: for another name, or by the operator.
    bootstrapped = await app_client.post(
        "/api/auth/invitations/redeem",
        json=body,
        headers={"X-Admin-Secret": ADMIN_SECRET},
    )
    assert bootstrapped.status_code == 200, bootstrapped.text
    probe = await app_client.get(ADMIN_PROBE, headers=_bearer(bootstrapped))
    assert probe.status_code == 200, probe.text


async def test_invited_user_with_ordinary_name_is_not_admin(app_client, monkeypatch):
    monkeypatch.setattr(settings, "signup_mode", "invite_only")
    key = await _new_invitation(app_client)

    redeemed = await app_client.post(
        "/api/auth/invitations/redeem",
        json={
            "invitation_key": key,
            "username": "invited-user",
            "password": "correct-horse-battery",
        },
    )

    assert redeemed.status_code == 200, redeemed.text
    probe = await app_client.get(ADMIN_PROBE, headers=_bearer(redeemed))
    assert probe.status_code == 403, probe.text


async def test_google_created_account_never_receives_a_listed_username(
    app_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "google_client_id", "test-client-id")

    async def fake_verify(_credential: str) -> dict:
        # The display name is caller-controlled profile data.
        return {
            "sub": "google-sub-admin-squat",
            "email": "mallory@example.org",
            "email_verified": "true",
            "name": "Ops-Admin",
        }

    monkeypatch.setattr(auth_api, "_verify_google_token", fake_verify)

    response = await app_client.post("/api/auth/google", json={"credential": "x"})
    assert response.status_code == 200, response.text

    user = (await db_session.execute(select(User))).scalar_one()
    assert user.username != "ops-admin"
    probe = await app_client.get(ADMIN_PROBE, headers=_bearer(response))
    assert probe.status_code == 403, probe.text


def test_privileged_username_helper_reads_every_allowlist():
    from app.utils.usernames import is_privileged_username

    assert is_privileged_username("ops-admin")
    assert is_privileged_username("ROOT")
    assert is_privileged_username("reviewer-one")
    assert is_privileged_username("foundry-reviewer")
    assert not is_privileged_username("ordinary-user")
    assert not is_privileged_username("")
