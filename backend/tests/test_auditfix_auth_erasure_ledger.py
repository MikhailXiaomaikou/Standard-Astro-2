"""Account erasure anonymises shared ledger rows instead of deleting them.

The Foundry ledger and the workflow registry are shared, append-only records
that only name the account that acted (``ON DELETE SET NULL``).  Before the
fix erasure followed those references like ownership, deleted other people's
ledger history, and left a broken ``previous_event_hash`` chain behind.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.auth import hash_password
from app.models.claim_audit_records import AccountDeletionTombstone
from app.models.foundry_records import (
    FoundryCandidate,
    FoundryCandidateEvent,
    FoundryCandidateVersion,
    FoundryReview,
)
from app.models.schemas import ChatSession, User
from app.services import account_deletion
from app.services.account_deletion import deletion_user_fingerprint, erase_account_data
from app.utils.usernames import internal_email_for_username


def _h(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _user(db_session, name: str) -> User:
    user = User(
        username=name,
        email=internal_email_for_username(name),
        password_hash=hash_password("correct-horse-battery"),
        subscription_tier="starter",
    )
    db_session.add(user)
    await db_session.flush()
    return user


async def _shared_ledger(db_session) -> dict:
    """One shared candidate touched by two requesters and one reviewer."""

    requester_a = await _user(db_session, "requester-a")
    requester_b = await _user(db_session, "requester-b")
    reviewer = await _user(db_session, "reviewer-r")
    candidate = FoundryCandidate(
        gap_fingerprint=_h("gap"),
        gap_code="missing_workflow",
        gap_descriptor={"k": "v"},
    )
    db_session.add(candidate)
    await db_session.flush()
    base = datetime.now(timezone.utc)
    genesis = FoundryCandidateEvent(
        candidate_id=candidate.id,
        event_type="CANDIDATE_CREATED",
        actor_kind="SYSTEM",
        event_payload={},
        previous_event_hash=None,
        event_hash=_h("e0"),
        created_at=base,
    )
    link_a = FoundryCandidateEvent(
        candidate_id=candidate.id,
        event_type="CAPABILITY_REQUEST_LINKED",
        actor_kind="USER",
        actor_user_id=requester_a.id,
        event_payload={"n": 1},
        previous_event_hash=_h("e0"),
        event_hash=_h("e1"),
        created_at=base + timedelta(seconds=1),
    )
    link_b = FoundryCandidateEvent(
        candidate_id=candidate.id,
        event_type="CAPABILITY_REQUEST_LINKED",
        actor_kind="USER",
        actor_user_id=requester_b.id,
        event_payload={"n": 2},
        previous_event_hash=_h("e1"),
        event_hash=_h("e2"),
        created_at=base + timedelta(seconds=2),
    )
    version = FoundryCandidateVersion(
        candidate_id=candidate.id,
        candidate_key="k",
        version_number=1,
        version_hash=_h("v1"),
        workflow_id="wf",
        workflow_version="1",
        candidate_bundle={},
        workflow_spec={},
        workflow_spec_hash=_h("s"),
        code_tree_hash=_h("c"),
        patch_hash=_h("p"),
        dependency_lock_hash=_h("d"),
        sbom_hash=_h("b"),
        ai_model="m",
        validation_runner_image_digest="sha256:" + _h("i"),
        created_by_kind="HUMAN_ADMIN",
        created_by_user_id=reviewer.id,
    )
    db_session.add_all([genesis, link_a, link_b, version])
    await db_session.flush()
    review = FoundryReview(
        candidate_id=candidate.id,
        candidate_version_id=version.id,
        candidate_version_hash=_h("v1"),
        reviewer_user_id=reviewer.id,
        reviewer_pseudonym="reviewer:" + _h("r")[:16],
        review_scope="SCIENTIFIC",
        decision="APPROVE",
    )
    db_session.add(review)
    # Something each account really owns, to show ownership is still erased.
    db_session.add(ChatSession(user_id=requester_a.id, title="private chat"))
    await db_session.commit()
    return {
        "requester_a": requester_a.id,
        "requester_b": requester_b.id,
        "reviewer": reviewer.id,
        "link_a": link_a.id,
        "version": version.id,
        "review": review.id,
    }


async def _erase(db_session, monkeypatch, user_id: uuid.UUID) -> dict:
    now = datetime.now(timezone.utc)
    tombstone = AccountDeletionTombstone(
        id=uuid.uuid4(),
        user_fingerprint=deletion_user_fingerprint(user_id),
        status="PENDING",
        receipt_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        pending_user_id=user_id,
        pending_artifact_refs=[],
        requested_at=now,
        backup_expires_at=now + timedelta(days=30),
    )
    db_session.add(tombstone)
    await db_session.commit()

    async def no_runtime_state(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(account_deletion, "purge_user_runtime_state", no_runtime_state)
    result = await erase_account_data(
        user_id=user_id, tombstone_id=tombstone.id, db=db_session
    )
    await db_session.refresh(tombstone)
    assert tombstone.status == "COMPLETED"
    db_session.expire_all()
    return result


async def _events(db_session) -> list[FoundryCandidateEvent]:
    return list(
        (
            await db_session.execute(
                select(FoundryCandidateEvent).order_by(FoundryCandidateEvent.created_at)
            )
        )
        .scalars()
        .all()
    )


async def test_erasing_a_requester_keeps_the_shared_event_chain_intact(
    db_session, monkeypatch
):
    ids = await _shared_ledger(db_session)

    await _erase(db_session, monkeypatch, ids["requester_a"])

    events = await _events(db_session)
    assert [event.event_hash for event in events] == [_h("e0"), _h("e1"), _h("e2")]
    hashes = {event.event_hash for event in events}
    assert all(
        event.previous_event_hash in hashes
        for event in events
        if event.previous_event_hash is not None
    )
    # The erased account is no longer named; the other requester still is.
    by_hash = {event.event_hash: event for event in events}
    assert by_hash[_h("e1")].actor_user_id is None
    assert by_hash[_h("e1")].actor_kind == "USER"
    assert by_hash[_h("e2")].actor_user_id == ids["requester_b"]


async def test_erasing_a_reviewer_keeps_versions_and_reviews_anonymised(
    db_session, monkeypatch
):
    ids = await _shared_ledger(db_session)

    await _erase(db_session, monkeypatch, ids["reviewer"])

    version = await db_session.get(FoundryCandidateVersion, ids["version"])
    review = await db_session.get(FoundryReview, ids["review"])
    assert version is not None and version.created_by_user_id is None
    assert review is not None and review.reviewer_user_id is None
    assert review.reviewer_pseudonym.startswith("reviewer:")
    assert review.decision == "APPROVE"
    assert len(await _events(db_session)) == 3


async def test_account_owned_rows_and_the_account_itself_are_still_erased(
    db_session, monkeypatch
):
    ids = await _shared_ledger(db_session)

    result = await _erase(db_session, monkeypatch, ids["requester_a"])

    assert await db_session.get(User, ids["requester_a"]) is None
    chats = (await db_session.execute(select(ChatSession))).scalars().all()
    assert chats == []
    assert result["rows_deleted"] >= 2
    # Nobody else is touched.
    assert await db_session.get(User, ids["requester_b"]) is not None
    assert await db_session.get(User, ids["reviewer"]) is not None


async def test_no_surviving_row_still_names_the_erased_account(db_session, monkeypatch):
    from app.models.database import Base

    ids = await _shared_ledger(db_session)

    for key in ("requester_a", "reviewer"):
        await _erase(db_session, monkeypatch, ids[key])

    erased = {ids["requester_a"], ids["reviewer"]}
    for table in Base.metadata.sorted_tables:
        for foreign_key in table.foreign_keys:
            if foreign_key.column.table.name != "users":
                continue
            values = (
                await db_session.execute(
                    select(foreign_key.parent).where(foreign_key.parent.in_(erased))
                )
            ).all()
            assert values == [], f"{table.name}.{foreign_key.parent.name}"


@pytest.mark.parametrize(
    ("ondelete", "survives"),
    [("SET NULL", True), ("set null", True), ("CASCADE", False), (None, False)],
)
def test_only_set_null_references_survive(ondelete, survives):
    from types import SimpleNamespace

    assert (
        account_deletion._survives_parent_deletion(SimpleNamespace(ondelete=ondelete))
        is survives
    )
