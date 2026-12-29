"""Verify provider payloads disable in-turn parallel tool calls.

A repeated-tool-call case exposed that a model can issue many identical tool
calls in one response before the circuit breaker gets a chance to disable that
tool. These tests exercise the actual provider payloads instead of grepping the
router source.
"""
from __future__ import annotations

import pytest


def _tool_spec() -> dict:
    return {
        "name": "fit_cosmology_mcmc",
        "description": "Run a cosmology likelihood fit.",
        "input_schema": {
            "type": "object",
            "properties": {"target": {"type": "string"}},
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["claude", "anthropic", "Anthropic/Claude-4"])
@pytest.mark.parametrize("tools", [None, [_tool_spec()]])
async def test_excluded_provider_cannot_use_any_fallback(monkeypatch, backend, tools):
    from app.ai.inference_router import InferenceRouter, InferenceError
    router = InferenceRouter()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    assert "claude" not in router.backends
    for target in router.backends.values():
        monkeypatch.setattr(target, "complete", lambda *a, **kw: pytest.fail("fallback invoked"))
    with pytest.raises(InferenceError, match="excluded"):
        await router.route("test", [], preferred_backend=backend, tools=tools)


@pytest.mark.asyncio
async def test_openai_chat_payload_disables_parallel_tool_calls(monkeypatch):
    from app.ai.inference_router import OpenAIBackend

    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "ok"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.ai.inference_router.httpx.AsyncClient", FakeClient)

    result = await OpenAIBackend().complete(
        [{"role": "user", "content": "Run a cosmology fit"}],
        tools=[_tool_spec()],
        provider_api_keys={"openai": "sk-openai-test"},
    )

    payload = captured["json"]
    assert result["content"] == "ok"
    assert payload["tools"][0]["function"]["name"] == "fit_cosmology_mcmc"
    assert payload["tool_choice"] == "auto"
    assert payload["parallel_tool_calls"] is False


@pytest.mark.asyncio
async def test_openai_chat_payload_omits_tool_controls_without_tools(monkeypatch):
    from app.ai.inference_router import OpenAIBackend

    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "ok"},
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.ai.inference_router.httpx.AsyncClient", FakeClient)

    await OpenAIBackend().complete(
        [{"role": "user", "content": "No tools"}],
        tools=[],
        provider_api_keys={"openai": "sk-openai-test"},
    )

    payload = captured["json"]
    assert "tools" not in payload
    assert "tool_choice" not in payload
    assert "parallel_tool_calls" not in payload


@pytest.mark.asyncio
async def test_explicit_provider_map_prevents_generic_key_cross_provider_leak(
    monkeypatch,
):
    from app.ai.inference_router import DeepSeekBackend

    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                "usage": {},
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, **kwargs):
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.ai.inference_router.httpx.AsyncClient", FakeClient)

    await DeepSeekBackend().complete(
        [{"role": "user", "content": "Summarize"}],
        api_key="sk-ant-must-not-cross-provider",
        provider_api_keys={"deepseek": "sk-deepseek-correct"},
    )

    assert captured["headers"]["Authorization"] == "Bearer sk-deepseek-correct"
