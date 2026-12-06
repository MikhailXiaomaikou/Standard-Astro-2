"""JWT authentication utilities."""

import asyncio
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import runtime_environment, settings
from app.models.database import get_db
from app.models.schemas import User

security = HTTPBearer(auto_error=False)

_LOCAL_DEV_USERNAME = "local-dev"
_LOCAL_DEV_EMAIL = "local-dev@localhost"
_ACTIVE_ACCOUNT_STATUS = "ACTIVE"
# Token claim binding a login token to the password credential it was issued
# under, so replacing that credential revokes every earlier token.
_CREDENTIAL_CLAIM = "cv"


def _env_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def local_dev_no_auth_enabled() -> bool:
    """Return True when this process explicitly opts into local no-auth mode.

    The flag is intentionally ignored in production.  The desktop launcher sets
    both LOCAL_DEV_NO_AUTH=1 and ENV=dev, while Render should set neither.
    """
    if not _env_truthy(os.getenv("LOCAL_DEV_NO_AUTH")):
        return False
    # An unset ENV deliberately does not count as development here.
    return runtime_environment(default="") in {"dev", "development", "local", "test"}


async def get_or_create_local_dev_user(db: AsyncSession) -> User:
    """Persist and return the deterministic local desktop user."""
    result = await db.execute(select(User).where(User.username == _LOCAL_DEV_USERNAME))
    user = result.scalar_one_or_none()
    if user is not None:
        return user

    user = User(
        username=_LOCAL_DEV_USERNAME,
        email=_LOCAL_DEV_EMAIL,
        password_hash=hash_password(uuid.uuid4().hex),
        subscription_tier="institution",
        display_name="Local Dev",
    )
    db.add(user)
    try:
        await db.commit()
        await db.refresh(user)
        return user
    except Exception:
        await db.rollback()
        result = await db.execute(select(User).where(User.username == _LOCAL_DEV_USERNAME))
        user = result.scalar_one_or_none()
        if user is None:
            raise
        return user


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def credential_fingerprint(user: User) -> str:
    """Keyed digest of the account's current password credential.

    Account deletion and password replacement both rewrite ``password_hash``,
    so a token that carries this value stops verifying the moment either
    happens, without a revocation table or a schema change.
    """

    return hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"{user.id}:{user.password_hash}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def create_access_token(subject: User | uuid.UUID) -> str:
    """Issue a login token for a user.

    Pass the ``User`` row so the token is bound to its current credential.
    A bare id is still accepted for callers that hold no row; such a token is
    only subject to expiry and the per-request account-status check.
    """

    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.jwt_expire_minutes)
    if isinstance(subject, User):
        payload = {
            "sub": str(subject.id),
            "iat": now,
            "exp": expire,
            _CREDENTIAL_CLAIM: credential_fingerprint(subject),
        }
    else:
        payload = {"sub": str(subject), "iat": now, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token_claims(token: str) -> dict:
    """Verify a token's signature and expiry and return its claims."""

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            # Expiry bounds a token's life. An issue time slightly ahead of
            # this host's clock (another instance signed it) is not a reason
            # to reject a correctly signed, unexpired token.
            options={"verify_iat": False},
        )
        uuid.UUID(payload["sub"])
        return payload
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from e


def decode_token(token: str) -> uuid.UUID:
    return uuid.UUID(decode_token_claims(token)["sub"])


def require_current_credential(claims: dict, user: User) -> User:
    """Reject a token issued under a credential the account no longer has.

    Tokens minted before this claim existed carry none and age out within
    ``JWT_EXPIRE_MINUTES``.
    """

    issued_under = claims.get(_CREDENTIAL_CLAIM)
    if issued_under is None:
        return user
    if not hmac.compare_digest(str(issued_under), credential_fingerprint(user)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token is no longer valid",
        )
    return user


def require_active_account(user: User | None) -> User:
    """Reject disabled/deleting accounts even when their JWT is still valid."""

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    if str(user.account_status or "").upper() != _ACTIVE_ACCOUNT_STATUS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is disabled",
        )
    return user


async def require_not_tombstoned(user: User, db: AsyncSession) -> User:
    """Prevent an old database restore from resurrecting a deleted account."""

    from app.services.account_deletion import external_deletion_tombstone_exists

    if await asyncio.to_thread(external_deletion_tombstone_exists, user.id):
        user.account_status = "DELETION_PENDING"
        user.deletion_requested_at = user.deletion_requested_at or datetime.now(timezone.utc)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is disabled",
        )
    return user


async def resolve_token_user(token: str, db: AsyncSession) -> User:
    """Return the active account a login token belongs to, or raise 401.

    This is the single authority for bearer tokens: signature and expiry, an
    existing ``ACTIVE`` account, a still-current credential, and no deletion
    tombstone.  HTTP dependencies and the WebSocket handshake both use it.
    """

    claims = decode_token_claims(token)
    result = await db.execute(select(User).where(User.id == uuid.UUID(claims["sub"])))
    user = require_current_credential(
        claims, require_active_account(result.scalar_one_or_none())
    )
    return await require_not_tombstoned(user, db)


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    if local_dev_no_auth_enabled():
        user = require_active_account(await get_or_create_local_dev_user(db))
        return await require_not_tombstoned(user, db)
    if creds is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return await resolve_token_user(creds.credentials, db)


async def get_optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Returns user if authenticated, None otherwise. For endpoints that work with or without auth."""
    if local_dev_no_auth_enabled():
        try:
            user = require_active_account(await get_or_create_local_dev_user(db))
            return await require_not_tombstoned(user, db)
        except HTTPException:
            return None
    if creds is None:
        return None
    try:
        return await resolve_token_user(creds.credentials, db)
    except HTTPException:
        return None
