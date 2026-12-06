"""Team membership needs the added account's consent and leaks no account id.

Before the fix ``POST /api/team/invite`` added any account by address at once,
returned that account's id, told apart existing from missing accounts, and a
second team adding the same account made ``GET /api/team/members`` fail with a
500 for the victim.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.schemas import TeamMember

PASSWORD = "correct-horse-battery"
REFUSAL = "You can only add a user who has an accepted friend request with you"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "signup_mode", "public")


async def _account(app_client, username: str) -> dict:
    created = await app_client.post(
        "/api/auth/register", json={"username": username, "password": PASSWORD}
    )
    assert created.status_code == 201, created.text
    headers = {"Authorization": f"Bearer {created.json()['access_token']}"}
    profile = (await app_client.get("/api/auth/me", headers=headers)).json()
    return {"headers": headers, "id": profile["id"], "email": profile["email"]}


async def _befriend(app_client, requester: dict, accepter: dict) -> None:
    sent = await app_client.post(
        "/api/team/friends/request",
        json={"email": accepter["email"]},
        headers=requester["headers"],
    )
    assert sent.status_code == 200, sent.text
    accepted = await app_client.post(
        f"/api/team/friends/{sent.json()['id']}/accept", headers=accepter["headers"]
    )
    assert accepted.status_code == 200, accepted.text


async def _invite(app_client, owner: dict, email: str):
    return await app_client.post(
        "/api/team/invite",
        json={"email": email, "role": "member"},
        headers=owner["headers"],
    )


async def test_stranger_cannot_be_added_and_their_id_is_not_returned(
    app_client, db_session
):
    mallory = await _account(app_client, "mallory")
    victim = await _account(app_client, "victim")

    response = await _invite(app_client, mallory, victim["email"])

    assert response.status_code == 403, response.text
    assert victim["id"] not in response.text
    assert (await db_session.execute(select(TeamMember))).scalars().all() == []
    members = await app_client.get("/api/team/members", headers=victim["headers"])
    assert members.status_code == 200
    assert members.json() == []


async def test_invite_answers_identically_for_missing_and_existing_accounts(
    app_client,
):
    mallory = await _account(app_client, "mallory")
    victim = await _account(app_client, "victim")

    existing = await _invite(app_client, mallory, victim["email"])
    missing = await _invite(app_client, mallory, "nobody@users.standardastro.app")

    assert existing.status_code == missing.status_code == 403
    assert existing.json() == missing.json() == {"detail": REFUSAL}


async def test_pending_friend_request_is_not_consent(app_client, db_session):
    mallory = await _account(app_client, "mallory")
    victim = await _account(app_client, "victim")
    sent = await app_client.post(
        "/api/team/friends/request",
        json={"email": victim["email"]},
        headers=mallory["headers"],
    )
    assert sent.status_code == 200, sent.text

    response = await _invite(app_client, mallory, victim["email"])

    assert response.status_code == 403, response.text
    assert (await db_session.execute(select(TeamMember))).scalars().all() == []


async def test_outgoing_friend_request_does_not_reveal_the_account_id(app_client):
    mallory = await _account(app_client, "mallory")
    victim = await _account(app_client, "victim")

    sent = await app_client.post(
        "/api/team/friends/request",
        json={"email": victim["email"]},
        headers=mallory["headers"],
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["user_id"] == ""
    assert victim["id"] not in sent.text

    listed = await app_client.get("/api/team/friends", headers=mallory["headers"])
    assert victim["id"] not in listed.text

    # The recipient acts on the request, so they do see who sent it.
    inbox = await app_client.get("/api/team/friends", headers=victim["headers"])
    assert [row["user_id"] for row in inbox.json()] == [mallory["id"]]


async def test_accepted_friend_can_be_added_and_listed(app_client):
    owner = await _account(app_client, "team-owner")
    friend = await _account(app_client, "team-friend")
    await _befriend(app_client, owner, friend)

    response = await _invite(app_client, owner, friend["email"])

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] == friend["id"]
    members = await app_client.get("/api/team/members", headers=owner["headers"])
    assert [row["email"] for row in members.json()] == [friend["email"]]
    # Consent given in either request direction counts.
    other = await _account(app_client, "other-friend")
    await _befriend(app_client, other, owner)
    assert (await _invite(app_client, owner, other["email"])).status_code == 200


async def test_member_of_two_teams_can_still_list_members(app_client, db_session):
    member = await _account(app_client, "shared-member")
    first = await _account(app_client, "first-owner")
    second = await _account(app_client, "second-owner")
    for owner in (first, second):
        await _befriend(app_client, owner, member)
        assert (await _invite(app_client, owner, member["email"])).status_code == 200

    response = await app_client.get("/api/team/members", headers=member["headers"])

    assert response.status_code == 200, response.text
    # The earliest team is shown, deterministically.
    assert [row["email"] for row in response.json()] == [member["email"]]
    rows = (
        await db_session.execute(
            select(TeamMember).where(TeamMember.member_id == uuid.UUID(member["id"]))
        )
    ).scalars().all()
    assert len(rows) == 2


async def test_being_added_elsewhere_does_not_replace_an_owners_own_team(app_client):
    owner = await _account(app_client, "busy-owner")
    colleague = await _account(app_client, "colleague")
    outsider = await _account(app_client, "outsider")
    await _befriend(app_client, owner, colleague)
    assert (await _invite(app_client, owner, colleague["email"])).status_code == 200

    await _befriend(app_client, outsider, owner)
    assert (await _invite(app_client, outsider, owner["email"])).status_code == 200

    members = await app_client.get("/api/team/members", headers=owner["headers"])
    assert [row["email"] for row in members.json()] == [colleague["email"]]


async def test_member_can_leave_a_team_but_cannot_remove_others(app_client):
    owner = await _account(app_client, "leave-owner")
    member = await _account(app_client, "leaver")
    bystander = await _account(app_client, "bystander")
    await _befriend(app_client, owner, member)
    membership_id = (await _invite(app_client, owner, member["email"])).json()["id"]

    refused = await app_client.delete(
        f"/api/team/members/{membership_id}", headers=bystander["headers"]
    )
    assert refused.status_code == 404, refused.text

    left = await app_client.delete(
        f"/api/team/members/{membership_id}", headers=member["headers"]
    )
    assert left.status_code == 200, left.text
    members = await app_client.get("/api/team/members", headers=owner["headers"])
    assert members.json() == []
