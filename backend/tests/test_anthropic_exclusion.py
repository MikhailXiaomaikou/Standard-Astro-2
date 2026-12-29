"""Section 2(f) application controls. Never contact external services here."""
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.ai.access_policy import ROBOTS
from app.ai.inference_router import InferenceError, OpenAIBackend
from app.api.chat import ChatRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", [
    "ClaudeBot/1.0", "Mozilla/5.0 (compatible; CLAUDE-USER/1.0)",
    "Claude-SearchBot", "anthropic-ai", "Claude-Web", "claude-cli/2.0", "Claude-Code/1",
])
async def test_identified_clients_denied_before_route(app_client, agent):
    response = await app_client.get("/health", headers={"User-Agent": agent})
    assert response.status_code == 403
    robots = await app_client.get("/robots.txt", headers={"User-Agent": agent})
    assert robots.status_code == 200
    assert robots.text == ROBOTS
    assert robots.text == (Path(__file__).resolve().parents[2] / "frontend/public/robots.txt").read_text()


@pytest.mark.asyncio
async def test_ordinary_clients_can_read_health(app_client):
    assert (await app_client.get("/health", headers={"User-Agent": "Mozilla/5.0"})).status_code == 200


@pytest.mark.parametrize("field,value", [
    ("api_provider", "Anthropic"), ("model_profile", "local:claude-cli"),
    ("ai_model_profile", "us.anthropic.claude-3"), ("model", "anthropic%2Fclaude"),
])
def test_chat_rejects_excluded_selection_before_fallback(field, value):
    with pytest.raises(HTTPException) as exc:
        ChatRequest(messages=[{"role": "user", "content": "hello"}], context={field: value})
    assert exc.value.status_code == 403
    assert "excluded" in exc.value.detail


@pytest.mark.asyncio
@pytest.mark.parametrize("name,value", [
    ("OPENAI_BASE_URL", "https://api.anthropic.com./v1"),
    ("OPENAI_BASE_URL", "https://claude.ai/v1"),
    ("OPENAI_MODEL", "anthropic/claude-opus-4"),
    ("OPENAI_API_KEY", "sk-ant-test"),
])
async def test_no_compatible_request_sent(monkeypatch, name, value):
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    monkeypatch.setenv(name, value)
    monkeypatch.setattr("httpx.AsyncClient", lambda **kw: pytest.fail("network client created"))
    with pytest.raises(InferenceError, match="excluded|Unsupported API key"):
        await OpenAIBackend().complete([])


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "anthropic", "custom"])
async def test_refuse_new_keys_even_if_mislabeled(app_client, test_user, provider):
    headers = {"Authorization": f"Bearer {test_user[1]}"}
    result = await app_client.put("/api/settings/api-keys", headers=headers,
                                  json={"provider": provider, "key": "sk-ant-secret"})
    assert result.status_code == 403
    assert "sk-ant-secret" not in result.text
    keys = await app_client.get("/api/settings/api-keys", headers=headers)
    assert "anthropic" not in keys.json()["providers"]


@pytest.mark.asyncio
async def test_excluded_endpoint_does_not_fall_back_to_another_provider(monkeypatch):
    from app.ai.inference_router import InferenceRouter
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.anthropic.com/v1")
    router = InferenceRouter()
    monkeypatch.setattr(router.backends["deepseek"], "complete",
                        lambda *a, **kw: pytest.fail("unexpected fallback"))
    with pytest.raises(InferenceError, match="excluded"):
        await router.route("test", [], preferred_backend="openai",
                           provider_api_keys={"openai": "fake", "deepseek": "fake"})


@pytest.mark.asyncio
@pytest.mark.parametrize("suffix", ["", "/stream"])
async def test_rejected_chat_does_not_echo_credentials(app_client, test_user, suffix):
    headers = {"Authorization": f"Bearer {test_user[1]}"}
    response = await app_client.post("/api/chat/message" + suffix, headers=headers, json={
        "messages": [{"role": "user", "content": "hello"}],
        "context": {"api_provider": "anthropic", "api_key": "sk-ant-secret"},
    })
    assert response.status_code == 403
    assert "sk-ant-secret" not in response.text
