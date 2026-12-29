"""Recognizable product identifiers only. Ownership cannot be inferred from HTTP."""
import re
from urllib.parse import unquote, urlsplit

_PRODUCT = re.compile(r"(?<![a-z0-9])(?:anthropic|claude)(?![a-z])", re.I)
_CLIENT = re.compile(
    r"(?<![a-z0-9])(?:claudebot|claude-user|claude-searchbot|claude-web|"
    r"claude-code|claude-cli|anthropic-ai|anthropic|claude)(?![a-z0-9])", re.I
)
ROBOTS = """User-agent: ClaudeBot
User-agent: Claude-User
User-agent: Claude-SearchBot
User-agent: anthropic-ai
User-agent: Claude-Web
Disallow: /
"""


def excluded_client(agent: str) -> bool:
    return bool(_CLIENT.search(agent))


def excluded_product(*identifiers: object) -> bool:
    return any(_PRODUCT.search(unquote(str(value))) for value in identifiers if value)


def excluded_endpoint(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return excluded_product(url) or any(
        host == domain or host.endswith("." + domain)
        for domain in ("anthropic.com", "claude.ai", "claude.com")
    )
