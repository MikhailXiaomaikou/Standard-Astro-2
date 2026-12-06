"""One normalised ENV accessor, fail-closed startup, and production API docs.

Before the fix several guards compared the raw ``ENV`` string with
``"production"``, so ``ENV=prod`` or ``ENV= Production `` skipped them; an
unrecognised or missing value started the service with development defaults;
``/docs`` and ``/openapi.json`` were always served; and several local-only
debug switches were accepted in production.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
_SCRUBBED = {
    "ENV",
    "RENDER",
    "RENDER_SERVICE_ID",
    "RENDER_SERVICE_NAME",
    "LOCAL_DEV_NO_AUTH",
    "KIMI_CLI_ENABLED",
    "DEBUG_LAST_PROMPT",
    "ALLOW_STREAM_DEBUG_ENDPOINT",
    "API_DOCS_ENABLED",
    "SANDBOX_BACKEND",
    "APP_ROLE",
}


def _boot(tmp_path: Path, extra: dict[str, str], code: str | None = None):
    """Import app.config in a fresh interpreter with a controlled environment."""

    env = {key: value for key, value in os.environ.items() if key not in _SCRUBBED}
    env.update(
        {
            "HOME": str(tmp_path),
            "PYTHONPATH": str(BACKEND_DIR),
            "ASTRO_SETTINGS_FILE": str(tmp_path / "absent.env"),
        }
    )
    env.update(extra)
    return subprocess.run(
        [sys.executable, "-c", code or "import app.config; print('BOOT_OK')"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _production_api_env() -> dict[str, str]:
    return {
        "ENV": "production",
        "APP_ROLE": "api",
        "TOOL_VERSION": "a" * 40,
        "SCIENCE_EXECUTION_BACKEND": "celery",
        "DATABASE_URL": "postgresql+asyncpg://astro:astro@db/astro",
        "REDIS_URL": "rediss://redis.example.invalid/0",
        "ADMIN_SECRET": "admin-secret",
        "DELETION_TOMBSTONE_KEY": "deletion-key-that-is-at-least-32-bytes",
        "DELETION_TOMBSTONE_KEY_ID": "deletion-v1",
        "EVIDENCE_SIGNING_KEY": "evidence-key-that-is-at-least-32-bytes",
        "EVIDENCE_SIGNING_KEY_ID": "evidence-v1",
        "FERNET_KEY": "fernet-key-that-is-at-least-32-bytes",
        "JWT_SECRET": "jwt-key-that-is-at-least-32-bytes",
        "PRIVACY_CONTACT": "privacy@example.invalid",
        "PRIVACY_JURISDICTION": "Test Jurisdiction",
        "PRIVACY_OPERATOR_NAME": "Test Operator",
        "SANDBOX_BACKEND": "disabled",
        "SIGNUP_MODE": "invite_only",
    }


# ── the accessor ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw", ["production", "prod", "PROD", " Production ", " prod "]
)
def test_every_production_spelling_is_production(monkeypatch, raw):
    from app.config import is_production, runtime_environment

    monkeypatch.setenv("ENV", raw)

    assert runtime_environment() == "production"
    assert is_production() is True


@pytest.mark.parametrize("raw", ["dev", " DEV ", "development", "local", "test"])
def test_development_spellings_are_not_production(monkeypatch, raw):
    from app.config import is_production, runtime_environment

    monkeypatch.setenv("ENV", raw)

    assert runtime_environment() == raw.strip().lower()
    assert is_production() is False


def test_unset_env_uses_the_callers_default(monkeypatch):
    from app.config import runtime_environment

    monkeypatch.delenv("ENV", raising=False)

    assert runtime_environment() == "dev"
    assert runtime_environment(default="") == ""


# ── guards that used the raw string ─────────────────────────────────────────


@pytest.mark.parametrize("raw", ["prod", " Production ", "PRODUCTION"])
def test_samp_guard_applies_to_every_production_spelling(monkeypatch, raw):
    from app.api import integration

    monkeypatch.setenv("ENV", raw)

    with pytest.raises(HTTPException) as excinfo:
        integration._require_local_samp()
    assert excinfo.value.status_code == 503


@pytest.mark.parametrize("raw", ["prod", " Production "])
def test_result_provenance_sees_every_production_spelling(monkeypatch, raw):
    from app.services import result_provenance

    monkeypatch.delenv("RENDER_SERVICE_ID", raising=False)
    monkeypatch.delenv("RENDER_SERVICE_NAME", raising=False)
    monkeypatch.setenv("ENV", raw)

    assert result_provenance._runtime_is_production() is True


@pytest.mark.parametrize("raw", ["prod", " PROD ", "production"])
def test_websocket_transport_rule_uses_the_accessor(monkeypatch, raw):
    from app.api import ws

    monkeypatch.setenv("ENV", raw)

    assert ws._is_production() is True


@pytest.mark.parametrize("raw", ["prod", "production", " Production "])
def test_local_no_auth_stays_off_for_every_production_spelling(monkeypatch, raw):
    from app.auth import local_dev_no_auth_enabled

    monkeypatch.setenv("LOCAL_DEV_NO_AUTH", "1")
    monkeypatch.setenv("ENV", raw)

    assert local_dev_no_auth_enabled() is False


def test_local_no_auth_still_works_in_development(monkeypatch):
    from app.auth import local_dev_no_auth_enabled

    monkeypatch.setenv("LOCAL_DEV_NO_AUTH", "1")
    monkeypatch.setenv("ENV", " Dev ")
    assert local_dev_no_auth_enabled() is True

    # An unset ENV deliberately does not count as development here.
    monkeypatch.delenv("ENV", raising=False)
    assert local_dev_no_auth_enabled() is False


# ── startup validation ──────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["staging", "", "prodution", "live"])
def test_unknown_environment_name_is_refused(name):
    from app.config import validate_runtime_environment

    with pytest.raises(ValueError, match="ENV must be one of"):
        validate_runtime_environment(name, {})


@pytest.mark.parametrize(
    "marker", ["RENDER", "RENDER_SERVICE_ID", "RENDER_SERVICE_NAME"]
)
def test_hosted_platform_without_production_env_is_refused(marker):
    from app.config import validate_runtime_environment

    with pytest.raises(ValueError, match="hosted platform"):
        validate_runtime_environment("dev", {marker: "srv-123"})

    validate_runtime_environment("production", {marker: "srv-123"})
    validate_runtime_environment("dev", {})


@pytest.mark.parametrize(
    ("flag", "value"),
    [
        ("LOCAL_DEV_NO_AUTH", "1"),
        ("LOCAL_DEV_NO_AUTH", "true"),
        ("KIMI_CLI_ENABLED", "1"),
        ("DEBUG_LAST_PROMPT", "1"),
        # These two are enabled by any non-empty value at their point of use.
        ("DEBUG_LAST_PROMPT", "0"),
        ("ALLOW_STREAM_DEBUG_ENDPOINT", "yes"),
    ],
)
def test_local_only_switches_are_refused_in_production(flag, value):
    from app.config import validate_runtime_environment

    with pytest.raises(ValueError, match=flag):
        validate_runtime_environment("production", {flag: value})

    # Development keeps them.
    validate_runtime_environment("dev", {flag: value})


@pytest.mark.parametrize(
    ("flag", "value"),
    [("LOCAL_DEV_NO_AUTH", "0"), ("KIMI_CLI_ENABLED", "false"), ("DEBUG_LAST_PROMPT", "")],
)
def test_disabled_local_only_switches_do_not_block_production(flag, value):
    from app.config import validate_runtime_environment

    validate_runtime_environment("production", {flag: value})


def test_process_refuses_to_start_with_unknown_env(tmp_path):
    result = _boot(tmp_path, {"ENV": "staging"})

    assert result.returncode != 0
    assert "ENV must be one of" in result.stderr


def test_process_refuses_development_defaults_on_a_hosted_platform(tmp_path):
    # The production image sets no ENV; a platform that forgot it must not
    # get the development fallbacks.
    result = _boot(tmp_path, {"RENDER": "true", "RENDER_SERVICE_ID": "srv-1"})

    assert result.returncode != 0
    assert "ENV must be 'production' on a hosted platform" in result.stderr


def test_local_development_start_is_unchanged(tmp_path):
    for extra in ({}, {"ENV": "dev"}, {"ENV": "dev", "LOCAL_DEV_NO_AUTH": "1"}):
        result = _boot(tmp_path, extra)
        assert result.returncode == 0, result.stderr
        assert "BOOT_OK" in result.stdout


@pytest.mark.parametrize(
    "flag",
    ["LOCAL_DEV_NO_AUTH", "KIMI_CLI_ENABLED", "DEBUG_LAST_PROMPT", "ALLOW_STREAM_DEBUG_ENDPOINT"],
)
def test_production_process_refuses_local_only_switches(tmp_path, flag):
    result = _boot(tmp_path, {**_production_api_env(), flag: "1"})

    assert result.returncode != 0
    assert f"{flag} must not be set in production" in result.stderr


# ── API documentation routes ────────────────────────────────────────────────


def test_production_serves_no_api_docs_unless_explicitly_enabled(tmp_path):
    code = (
        "import json; from app.config import settings; "
        "print(json.dumps({'docs': settings.api_docs_enabled}))"
    )

    default = _boot(tmp_path, _production_api_env(), code)
    assert default.returncode == 0, default.stderr
    assert json.loads(default.stdout.strip().splitlines()[-1]) == {"docs": False}

    for spelling in ("prod", " Production "):
        aliased = _boot(tmp_path, {**_production_api_env(), "ENV": spelling}, code)
        assert aliased.returncode == 0, aliased.stderr
        assert json.loads(aliased.stdout.strip().splitlines()[-1]) == {"docs": False}

    opted_in = _boot(
        tmp_path, {**_production_api_env(), "API_DOCS_ENABLED": "true"}, code
    )
    assert opted_in.returncode == 0, opted_in.stderr
    assert json.loads(opted_in.stdout.strip().splitlines()[-1]) == {"docs": True}


def test_development_keeps_api_docs(tmp_path):
    code = (
        "import json; from app.config import settings; "
        "print(json.dumps({'docs': settings.api_docs_enabled}))"
    )

    result = _boot(tmp_path, {"ENV": "dev"}, code)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"docs": True}


def test_disabled_api_docs_remove_all_three_routes():
    from app.main import api_docs_urls

    hidden = TestClient(FastAPI(**api_docs_urls(False)))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert hidden.get(path).status_code == 404, path

    shown = TestClient(FastAPI(**api_docs_urls(True)))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert shown.get(path).status_code == 200, path


def test_application_wires_the_docs_setting():
    from app.config import settings
    from app.main import app

    # The test process is a development process.
    assert settings.api_docs_enabled is True
    assert app.openapi_url == "/openapi.json"
    assert app.docs_url == "/docs"
