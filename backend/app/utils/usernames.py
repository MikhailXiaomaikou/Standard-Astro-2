"""Helpers for normalizing and deriving usernames."""

from __future__ import annotations

import os
import re
import unicodedata

_USERNAME_CLEAN_RE = re.compile(r"[^a-z0-9._-]+")
_EDGE_SEPARATOR_RE = re.compile(r"^[._-]+|[._-]+$")
_MULTI_SEPARATOR_RE = re.compile(r"[._-]{2,}")

INTERNAL_EMAIL_DOMAIN = "users.standardastro.app"
# Hosts that only ever appear in placeholder addresses this application
# generates itself; nobody proves ownership of a mailbox there.
_PLACEHOLDER_EMAIL_HOSTS = frozenset({INTERNAL_EMAIL_DOMAIN, "localhost"})

# Operator allowlists that grant elevated rights to whoever holds a listed
# username (JWT admin, scientific review, Foundry human review).
PRIVILEGED_USERNAME_ENV_VARS = (
    "ADMIN_USERNAMES",
    "SCIENTIFIC_REVIEWER_USERNAMES",
    "FOUNDRY_HUMAN_REVIEWER_USERNAMES",
)


def normalize_username(value: str) -> str:
    """Return a lowercase ASCII username candidate."""
    if not value:
        return ""

    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_value = ascii_value.strip().lower().replace("@", " ")
    ascii_value = re.sub(r"\s+", "_", ascii_value)
    ascii_value = _USERNAME_CLEAN_RE.sub("", ascii_value)
    ascii_value = _MULTI_SEPARATOR_RE.sub("_", ascii_value)
    ascii_value = _EDGE_SEPARATOR_RE.sub("", ascii_value)
    return ascii_value[:32]


def username_from_email(email: str) -> str:
    """Derive a username candidate from an email address."""
    local_part = email.split("@", 1)[0]
    return normalize_username(local_part)


def internal_email_for_username(username: str) -> str:
    """Generate an internal email address for username-based accounts."""
    return f"{username}@{INTERNAL_EMAIL_DOMAIN}"


def is_placeholder_email(email: str) -> bool:
    """Whether an address is a generated placeholder rather than a mailbox.

    Username accounts store ``<username>@users.standardastro.app`` only to
    satisfy the unique e-mail column.  Such an address identifies nobody, so
    it must never be accepted as proof of identity from an external provider.
    """

    _local, separator, host = str(email or "").strip().lower().rpartition("@")
    if not separator:
        return True
    host = host.rstrip(".")
    return host in _PLACEHOLDER_EMAIL_HOSTS or host.endswith(
        f".{INTERNAL_EMAIL_DOMAIN}"
    )


def privileged_usernames() -> frozenset[str]:
    """Usernames an operator allowlist currently grants elevated rights to."""

    names: set[str] = set()
    for env_name in PRIVILEGED_USERNAME_ENV_VARS:
        for raw in os.getenv(env_name, "").split(","):
            value = raw.strip().lower()
            if not value:
                continue
            names.add(value)
            normalized = normalize_username(value)
            if normalized:
                names.add(normalized)
    return frozenset(names)


def is_privileged_username(username: str) -> bool:
    """Whether holding this username would confer allowlisted privileges."""

    return str(username or "").strip().lower() in privileged_usernames()


def preferred_username(*candidates: str, fallback: str = "user") -> str:
    """Pick the first usable normalized username candidate."""
    for candidate in candidates:
        normalized = normalize_username(candidate or "")
        if normalized:
            return normalized
    return normalize_username(fallback) or "user"
