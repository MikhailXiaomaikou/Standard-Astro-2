"""Shipped configuration must name this deployment, not a predecessor's.

Covers three audit findings in static files: the admin page defaulted its
backend URL (where the admin secret is sent) to a fixed third-party host; the
signed-worker preflight trusted the predecessor repository's signing identity;
and several gate-like environment switches were undocumented.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
ADMIN_PAGE = BACKEND_DIR / "app" / "static" / "astro_admin.html"
ENV_EXAMPLE = BACKEND_DIR / ".env.example"
PREFLIGHT = REPO_ROOT / "deploy" / "start-signed-worker.sh"
REPOSITORY = "MikhailXiaomaikou/Standard-Astro-2"


# ── admin page ──────────────────────────────────────────────────────────────


def test_admin_page_names_no_fixed_remote_backend():
    html = ADMIN_PAGE.read_text(encoding="utf-8")

    assert "onrender.com" not in html
    # Every absolute URL left in the page is a local backend, the plotting
    # CDN, or a placeholder; none is a hosted API the secret could be sent to.
    remote_hosts = {
        re.match(r"https?://([^/:]+)", url).group(1)
        for url in re.findall(r"https?://[^\s\"'<>;)]+", html)
    } - {"localhost", "127.0.0.1"}
    assert remote_hosts <= {"cdn.plot.ly", "your-backend.example"}, remote_hosts


def test_admin_page_defaults_to_its_own_origin():
    html = ADMIN_PAGE.read_text(encoding="utf-8")

    field = re.search(r'<input id="cfg-url"[^>]*>', html).group(0)
    assert 'value=""' in field
    default = re.search(r"const _DEFAULT_URL = \((.*?)\);", html, re.S).group(1)
    assert "window.location.origin" in default
    assert re.search(r":\s*''\s*$", default), default
    # Opened from file:// there is no origin: the operator must type the URL.
    assert "if (!CONFIG.url)" in html


def test_admin_page_discards_backend_urls_saved_by_older_copies():
    html = ADMIN_PAGE.read_text(encoding="utf-8")

    assert "const LEGACY_LS_URL = 'astro_admin_url';" in html
    assert "localStorage.removeItem(LEGACY_LS_URL)" in html
    assert "const LS_URL = 'astro_admin_backend_url';" in html


def test_admin_page_csp_allows_only_same_origin_and_local_backends():
    html = ADMIN_PAGE.read_text(encoding="utf-8")

    connect_src = re.search(r"connect-src ([^;]*);", html).group(1).split()
    assert connect_src == ["'self'", "http://localhost:8000", "http://127.0.0.1:8000"]


# ── signed worker preflight ─────────────────────────────────────────────────


def test_preflight_trusts_only_this_repositorys_signing_workflows():
    script = PREFLIGHT.read_text(encoding="utf-8")

    identities = re.findall(r"CERTIFICATE_IDENTITY='([^']+)'", script)
    assert identities == [
        f"^https://github.com/{REPOSITORY}/.github/workflows/worker-image.yml@refs/tags/v[^/]+$",
        f"^https://github.com/{REPOSITORY}/.github/workflows/foundry-formal-worker.yml@refs/heads/main$",
    ]


def test_preflight_identities_match_what_the_workflows_sign_as():
    workflows = REPO_ROOT / ".github" / "workflows"
    if not workflows.is_dir():
        pytest.skip("workflow definitions are not part of this checkout")
    script = PREFLIGHT.read_text(encoding="utf-8")
    stable, foundry = (
        re.compile(pattern)
        for pattern in re.findall(r"CERTIFICATE_IDENTITY='([^']+)'", script)
    )
    # Both workflows sign with the GitHub OIDC subject of their own repository
    # (``github.repository``), so the trusted identity is this repository's.
    assert "github.repository" in (workflows / "worker-image.yml").read_text(
        encoding="utf-8"
    )
    assert "https://github.com/${GITHUB_REPOSITORY}/.github/workflows/foundry-formal-worker.yml@${GITHUB_REF}" in (
        workflows / "foundry-formal-worker.yml"
    ).read_text(encoding="utf-8")

    base = f"https://github.com/{REPOSITORY}/.github/workflows"
    assert stable.search(f"{base}/worker-image.yml@refs/tags/v2.1.1")
    assert foundry.search(f"{base}/foundry-formal-worker.yml@refs/heads/main")
    # The predecessor repository and unreleased refs are not trusted.
    old = "https://github.com/MikhailXiaomaikou/Standard-Astro/.github/workflows"
    assert not stable.search(f"{old}/worker-image.yml@refs/tags/v2.1.1")
    assert not foundry.search(f"{old}/foundry-formal-worker.yml@refs/heads/main")
    assert not stable.search(f"{base}/worker-image.yml@refs/heads/main")


def test_worker_guide_names_this_repositorys_image():
    guide = (REPO_ROOT / "deploy" / "LOCAL_WORKER.zh-CN.md").read_text(encoding="utf-8")

    assert "ghcr.io/mikhailxiaomaikou/standard-astro-2/science-worker@sha256:" in guide
    assert "standard-astro/science-worker" not in guide
    assert f"`{REPOSITORY}`" in guide


# ── documented environment switches ─────────────────────────────────────────


def _example_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(#\s?)?([A-Z][A-Z0-9_]+)=(.*)$", line)
        if match:
            values.setdefault(match.group(2), match.group(3).strip())
    return values


@pytest.mark.parametrize(
    ("name", "safe_values"),
    [
        ("LOCAL_DEV_NO_AUTH", {"0", "false"}),
        ("KIMI_CLI_ENABLED", {"0", "false"}),
        ("LOCAL_MODEL_ENABLED", {"0", "false"}),
        # Enabled by any non-empty value, so the only safe default is empty.
        ("DEBUG_LAST_PROMPT", {""}),
        ("ALLOW_STREAM_DEBUG_ENDPOINT", {""}),
        ("PANTHEON_PLUS_FULL_CHI2_ENABLED", {"0", "false"}),
        ("PANTHEON18_FULL_CHI2_ENABLED", {"0", "false"}),
        ("DES_SN5YR_FULL_CHI2_ENABLED", {"0", "false"}),
        ("EXTERNAL_COBAYA_ENABLED", {"0", "false"}),
        ("POSTGRES_BACKUP_ENABLED", {"0", "false"}),
        ("REDIS_TLS_INSECURE", {"0", "false"}),
        ("API_DOCS_ENABLED", {"0", "false"}),
        # The citation hard block is a defence: its safe default is on.
        ("PROVENANCE_VALIDATOR_HARDBLOCK", {"1", "true"}),
        ("BOT_CONSOLE_ENABLED", {"0", "1"}),
        ("ADMIN_USERNAMES", {""}),
        ("FOUNDRY_HUMAN_REVIEWER_USERNAMES", {""}),
        ("ALLOWED_HOSTS", {""}),
    ],
)
def test_gate_switch_is_documented_with_a_safe_default(name, safe_values):
    values = _example_values()

    assert name in values, f"{name} is read by the backend but not documented"
    assert values[name].lower() in safe_values, (name, values[name])


def test_env_example_documents_admin_bootstrap_and_the_env_accessor():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")

    assert "X-Admin-Secret" in text
    assert "/api/auth/register" in text
    assert "app.config.is_production()" in text


def test_every_gate_like_variable_the_backend_reads_is_documented():
    """A switch that changes what the service exposes must not be invisible."""

    read = re.compile(
        r"""(?:getenv|environ\.get|_env_truthy|_env_flag|_local_cli_enabled|"""
        r"""_subscription_cli_enabled|_strict_boolean_env)\(\s*["']([A-Z][A-Z0-9_]+)["']"""
    )
    gate = re.compile(
        r"(_ENABLED$|^ALLOW_|^DEBUG_|NO_AUTH|INSECURE|HARDBLOCK|_USERNAMES$)"
    )
    names: set[str] = set()
    sources = list((BACKEND_DIR / "app").rglob("*.py"))
    sources.append(BACKEND_DIR / "celery_worker.py")
    for path in sources:
        names.update(read.findall(path.read_text(encoding="utf-8", errors="ignore")))

    documented = set(_example_values())
    missing = sorted(name for name in names if gate.search(name) and name not in documented)

    assert missing == []


def test_admin_page_only_offers_backends_its_connection_policy_allows():
    # The page's CSP limits where it may send the admin secret. Its own
    # instructions used to suggest entering a hosted backend URL, which the
    # same policy refuses, so the page could not work as described.
    html = ADMIN_PAGE.read_text(encoding="utf-8")
    policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    connect = next(
        part.split()[1:] for part in policy.split(";") if part.strip().startswith("connect-src")
    )
    reachable = {source for source in connect if source.startswith("http")}

    declared = re.search(r"const _LOCAL_BACKENDS = \[([^\]]+)\];", html).group(1)
    local_backends = set(re.findall(r"'([^']+)'", declared))
    assert local_backends and local_backends == reachable

    placeholder = re.search(r'<input id="cfg-url"[^>]*placeholder="([^"]+)"', html).group(1)
    assert placeholder in reachable
    # A URL the policy would refuse is explained before any request is made.
    assert "allowedBackends.includes(CONFIG.url)" in html
