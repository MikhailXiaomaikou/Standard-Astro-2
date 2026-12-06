"""Login tokens are signed and verified with PyJWT.

python-jose pulled in ``ecdsa``, whose timing side channel (CVE-2024-23342)
has no fixed release. The application only ever used HMAC tokens, so the
library was replaced; these tests pin the verification rules that must not
change with the library.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi import HTTPException

from app.auth import create_access_token, decode_token, decode_token_claims
from app.config import settings

BACKEND = Path(__file__).resolve().parents[1]


def _sign(claims: dict, *, secret: str | None = None, algorithm: str | None = None) -> str:
    return jwt.encode(
        claims,
        settings.jwt_secret if secret is None else secret,
        algorithm=algorithm or settings.jwt_algorithm,
    )


def _claims(**overrides) -> dict:
    now = datetime.now(timezone.utc)
    claims = {"sub": str(uuid.uuid4()), "iat": now, "exp": now + timedelta(minutes=5)}
    claims.update(overrides)
    return claims


def test_issued_token_round_trips():
    user_id = uuid.uuid4()

    assert decode_token(create_access_token(user_id)) == user_id


def test_expired_token_is_rejected():
    past = datetime.now(timezone.utc) - timedelta(minutes=1)

    with pytest.raises(HTTPException) as refused:
        decode_token_claims(_sign(_claims(exp=past)))

    assert refused.value.status_code == 401


def test_token_signed_with_another_secret_is_rejected():
    with pytest.raises(HTTPException) as refused:
        decode_token_claims(_sign(_claims(), secret="x" * 48))

    assert refused.value.status_code == 401


def test_unsigned_token_is_rejected():
    unsigned = jwt.encode(_claims(), key=None, algorithm="none")

    with pytest.raises(HTTPException) as refused:
        decode_token_claims(unsigned)

    assert refused.value.status_code == 401


@pytest.mark.parametrize("subject", ["not-a-uuid", "", 12345])
def test_token_without_an_account_id_subject_is_rejected(subject):
    with pytest.raises(HTTPException) as refused:
        decode_token_claims(_sign(_claims(sub=subject)))

    assert refused.value.status_code == 401


def test_issue_time_slightly_ahead_of_this_clock_is_accepted():
    # Another instance with a faster clock signed it; expiry still bounds it.
    ahead = datetime.now(timezone.utc) + timedelta(seconds=90)
    token = _sign(_claims(iat=ahead, exp=ahead + timedelta(minutes=5)))

    assert uuid.UUID(decode_token_claims(token)["sub"])


def test_application_code_no_longer_imports_python_jose():
    pattern = re.compile(r"^\s*(?:from|import)\s+jose\b", re.MULTILINE)
    offenders = [
        str(path.relative_to(BACKEND))
        for path in sorted((BACKEND / "app").rglob("*.py"))
        if pattern.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
    requirements = (BACKEND / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "python-jose" not in requirements
    assert re.search(r"^pyjwt\b", requirements, re.MULTILINE)
