"""Audit fix T10: an Evidence Pack asserts its own signing time.

``finalized_at`` sits inside the signed manifest, so only the key holder vouches
for it. The verifier's clock is the one independent bound: a signing time that
has not happened yet cannot be genuine.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services.evidence_pack_v2 import build_evidence_pack_v2, verify_evidence_pack_v2
from tests.test_evidence_pack_v2 import _files, _key_record, _manifest_fields, _private_text

_KEY_ID = "windowed"


def _pack(key: Ed25519PrivateKey, finalized_at: datetime) -> bytes:
    pack, _manifest, _pack_hash = build_evidence_pack_v2(
        manifest_fields={**_manifest_fields(), "finalized_at": finalized_at.isoformat()},
        files=_files(),
        signing_private_key=_private_text(key),
        key_id=_KEY_ID,
    )
    return pack


def _keyring(
    key: Ed25519PrivateKey,
    *,
    not_before: datetime | None = None,
    not_after: datetime | None = None,
    status: str = "active",
) -> list[dict]:
    record = _key_record(key, key_id=_KEY_ID, status=status)
    record["not_before"] = not_before.isoformat() if not_before else None
    record["not_after"] = not_after.isoformat() if not_after else None
    return [record]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def test_key_is_not_accepted_ahead_of_its_validity_window():
    key = Ed25519PrivateKey.generate()
    opens = _now() + timedelta(days=30)

    # The pack simply claims a signing time inside the window that has not opened.
    result = verify_evidence_pack_v2(
        _pack(key, opens + timedelta(days=1)),
        trusted_keyring=_keyring(key, not_before=opens),
    )

    assert result.valid is False
    assert result.code == "evidence_v2_signing_time_in_future"


def test_future_dated_pack_is_rejected_for_a_windowed_key():
    key = Ed25519PrivateKey.generate()

    result = verify_evidence_pack_v2(
        _pack(key, _now() + timedelta(hours=1)),
        trusted_keyring=_keyring(
            key,
            not_before=_now() - timedelta(days=1),
            not_after=_now() + timedelta(days=1),
        ),
    )

    assert result.valid is False
    assert result.code == "evidence_v2_signing_time_in_future"


def test_small_clock_skew_between_signer_and_verifier_is_tolerated():
    key = Ed25519PrivateKey.generate()

    result = verify_evidence_pack_v2(
        _pack(key, _now() + timedelta(seconds=60)),
        trusted_keyring=_keyring(key, not_before=_now() - timedelta(days=1)),
    )

    assert result.valid is True
    assert result.code == "ok"


def test_pack_signed_inside_the_window_still_verifies():
    key = Ed25519PrivateKey.generate()

    result = verify_evidence_pack_v2(
        _pack(key, _now() - timedelta(hours=1)),
        trusted_keyring=_keyring(
            key,
            not_before=_now() - timedelta(days=1),
            not_after=_now() + timedelta(days=1),
        ),
    )

    assert result.valid is True
    assert result.key_status == "active"


def test_verification_time_can_be_supplied_by_the_caller():
    key = Ed25519PrivateKey.generate()
    signed = datetime(2026, 7, 20, tzinfo=timezone.utc)
    pack = _pack(key, signed)
    keyring = _keyring(key, not_before=datetime(2026, 7, 1, tzinfo=timezone.utc))

    early = verify_evidence_pack_v2(pack, trusted_keyring=keyring, now=signed - timedelta(days=10))
    later = verify_evidence_pack_v2(pack, trusted_keyring=keyring, now=signed + timedelta(days=1))

    assert (early.valid, early.code) == (False, "evidence_v2_signing_time_in_future")
    assert (later.valid, later.code) == (True, "ok")


def test_key_without_a_window_is_not_time_checked():
    key = Ed25519PrivateKey.generate()

    result = verify_evidence_pack_v2(
        _pack(key, _now() + timedelta(days=365)),
        trusted_keyring=_keyring(key),
    )

    assert result.valid is True


def test_backdating_into_a_retired_window_is_only_stopped_by_revocation():
    """Known limit: no independent timestamp exists for an offline pack.

    Whoever holds a retired key can claim a signing time inside its window.
    Marking the key ``revoked`` is the control that rejects such a pack.
    """
    key = Ed25519PrivateKey.generate()
    window = {
        "not_before": _now() - timedelta(days=400),
        "not_after": _now() - timedelta(days=30),
    }
    backdated = _pack(key, _now() - timedelta(days=200))

    retired = verify_evidence_pack_v2(
        backdated, trusted_keyring=_keyring(key, status="retired", **window)
    )
    revoked = verify_evidence_pack_v2(
        backdated, trusted_keyring=_keyring(key, status="revoked", **window)
    )

    assert (retired.valid, retired.key_status) == (True, "retired")
    assert (revoked.valid, revoked.code) == (False, "evidence_v2_key_revoked")
