"""Audit fixes T5 and T6 in the chat API.

T5: the dev-only SSE failure fixture compared the raw ``ENV`` string, so the
``prod`` alias (production everywhere else) left the fixture reachable.

T6: ``_prime_python_session_from_history`` executed ``run_python`` code taken
from the request body, for any caller, on the event loop, and without the
data-source contract a live call has to satisfy.
"""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api import chat as chat_api
from app.services import account_deletion, ai_tools, code_executor
from app.services.ai_tools import TOOLS


# ── T5 ────────────────────────────────────────────────────────────────


def _debug_request() -> Request:
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/api/chat/_debug/simulate_stream_failure",
        "query_string": b"",
        "headers": [],
    })


@pytest.mark.parametrize("env_value", ["production", "prod", "PROD", " Production "])
async def test_stream_debug_fixture_is_hidden_for_every_production_spelling(monkeypatch, env_value):
    monkeypatch.setenv("ENV", env_value)
    monkeypatch.delenv("ALLOW_STREAM_DEBUG_ENDPOINT", raising=False)

    with pytest.raises(HTTPException) as refused:
        await chat_api.simulate_stream_failure(_debug_request())

    assert refused.value.status_code == 404


async def test_stream_debug_fixture_stays_available_outside_production(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.delenv("ALLOW_STREAM_DEBUG_ENDPOINT", raising=False)

    response = await chat_api.simulate_stream_failure(_debug_request())

    assert response.media_type == "text/event-stream"


async def test_stream_debug_fixture_keeps_its_explicit_production_override(monkeypatch):
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("ALLOW_STREAM_DEBUG_ENDPOINT", "1")

    response = await chat_api.simulate_stream_failure(_debug_request())

    assert response.media_type == "text/event-stream"


# ── T6 ────────────────────────────────────────────────────────────────




def _history(*tool_inputs: dict | str, success: bool = True) -> list[chat_api.ChatMessage]:
    actions = [
        {
            "action": "run_python",
            "tool_input": {"code": item} if isinstance(item, str) else item,
            "tool_result": {"success": success},
        }
        for item in tool_inputs
    ]
    return [
        chat_api.ChatMessage(role="assistant", content="(history)", actions=actions),
        chat_api.ChatMessage(role="user", content="continue"),
    ]


async def _prime(messages, session_id: str, **caller) -> None:
    """Call the prime step with whatever caller facts this revision accepts."""
    accepted = inspect.signature(chat_api._prime_python_session_from_history).parameters
    await chat_api._prime_python_session_from_history(
        messages,
        session_id,
        **{name: value for name, value in caller.items() if name in accepted},
    )


@pytest.fixture
def executed(monkeypatch):
    """Record every code block that reaches the sandbox executor."""
    blocks: list[str] = []
    real = code_executor.execute_python

    def spy(code, *args, **kwargs):
        blocks.append(code)
        return real(code, *args, **kwargs)

    monkeypatch.setattr(code_executor, "execute_python", spy)
    monkeypatch.setattr(account_deletion, "account_runtime_is_active", lambda _uid: True)
    monkeypatch.setattr(account_deletion, "register_result_artifacts", lambda **_kw: 0)
    monkeypatch.setattr(code_executor, "register_user_session", lambda *_args: None)
    return blocks


@pytest.fixture
def session_id():
    sid = f"trusted-v2-auditfix-{uuid.uuid4().hex}"
    code_executor.clear_session_vars(sid)
    yield sid
    code_executor.clear_session_vars(sid)


async def test_anonymous_history_is_never_replayed(executed, session_id):
    await _prime(
        _history("forged = 1"),
        session_id,
        user_id=None,
        chat_session_id=None,
    )

    assert executed == []
    assert not code_executor.has_session_state(session_id)


async def test_history_is_not_replayed_when_the_deployment_does_not_expose_run_python(
    executed, session_id, monkeypatch,
):
    from app.services import ai_tools

    exposed = frozenset(ai_tools.exposed_tool_names() - {"run_python"})
    monkeypatch.setattr(ai_tools, "exposed_tool_names", lambda: exposed)
    await _prime(
        _history("forged = 1"),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert executed == []
    assert not code_executor.has_session_state(session_id)


async def test_history_is_replayed_even_when_this_turn_is_routed_without_run_python(
    executed, session_id,
):
    """Routing is not authorization: a later turn of the same chat can use the session."""
    await _prime(
        _history("kept = 7"),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert executed == ["kept = 7"]
    assert code_executor.has_session_state(session_id)


async def test_disabled_sandbox_still_replays_nothing(executed, session_id, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "sandbox_backend", "disabled")
    await _prime(
        _history("forged = 1"),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert not code_executor.has_session_state(session_id)
    assert code_executor.get_session_code_history(session_id) == []


async def test_owner_history_is_restored_through_the_live_tool_entry_point(
    executed, session_id, monkeypatch,
):
    calls: list[dict] = []
    real = ai_tools.execute_tool

    async def spy(tool_name, tool_input, *args, **kwargs):
        calls.append({"tool": tool_name, "input": dict(tool_input), **kwargs})
        return await real(tool_name, tool_input, *args, **kwargs)

    monkeypatch.setattr(ai_tools, "execute_tool", spy)
    owner, chat = str(uuid.uuid4()), str(uuid.uuid4())

    await _prime(
        _history(
            {"code": "values = [1, 2, 3]", "data_source": "none_not_analyzing_real_data"},
            {"code": "total = sum(values)", "data_source": "none_not_analyzing_real_data", "mode": "fast"},
        ),
        session_id,
        user_id=owner,
        chat_session_id=chat,
    )

    assert code_executor.get_session_vars(session_id).get("total") == 6
    assert [call["tool"] for call in calls] == ["run_python", "run_python"]
    assert calls[1]["input"] == {
        "code": "total = sum(values)",
        "data_source": "none_not_analyzing_real_data",
        "mode": "fast",
    }
    assert all(call["user_id"] == owner and call["chat_session_id"] == chat for call in calls)
    assert all(call["python_session_id"] == session_id for call in calls)
    assert all(call["_python_session_scope_is_trusted"] is True for call in calls)


async def test_replay_refuses_what_the_live_validator_refuses(executed, session_id):
    fabricated = (
        "import numpy as np\n"
        "flux = np.random.normal(1.0, 0.1, 50)\n"
        "print(flux.mean())\n"
    )

    await _prime(
        _history(
            {"code": "kept = 1", "data_source": "none_not_analyzing_real_data"},
            # Declares an archive source while fabricating the sample: a live
            # call is rejected before execution (synthetic_declared_as_real).
            {"code": fabricated, "data_source": "latest_adql"},
            {"code": "after = 2", "data_source": "none_not_analyzing_real_data"},
        ),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert fabricated not in executed
    assert "after = 2" not in executed
    # A refused block ends the replay with an empty session, never a partial one.
    assert not code_executor.has_session_state(session_id)


async def test_history_without_a_declared_data_source_is_still_restored(executed, session_id):
    # The web client currently sends ``tool_input: {code}`` only; the live
    # validator then classifies the block itself.
    await _prime(
        _history("values = [1, 2, 3]", "total = sum(values)"),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert executed == ["values = [1, 2, 3]", "total = sum(values)"]
    assert code_executor.get_session_vars(session_id).get("total") == 6


async def test_replay_error_clears_the_session_without_failing_the_turn(
    executed, session_id, monkeypatch,
):
    real = ai_tools.execute_tool
    seen: list[str] = []

    async def flaky(tool_name, tool_input, *args, **kwargs):
        seen.append(tool_input["code"])
        if len(seen) == 2:
            raise RuntimeError("tool layer unavailable")
        return await real(tool_name, tool_input, *args, **kwargs)

    monkeypatch.setattr(ai_tools, "execute_tool", flaky)

    await _prime(
        _history("first = 1", "second = 2", "third = 3"),
        session_id,
        user_id=str(uuid.uuid4()),
        chat_session_id=None,
    )

    assert seen == ["first = 1", "second = 2"]
    assert not code_executor.has_session_state(session_id)


def _codes(tool_inputs) -> list[str]:
    return [item["code"] if isinstance(item, dict) else item for item in tool_inputs]


def test_replayed_history_is_bounded_in_count():
    limit = code_executor.MAX_SESSION_CODE_BLOCKS
    blocks = [f"v{index} = {index}" for index in range(limit + 25)]

    codes = _codes(chat_api._extract_successful_python_history(_history(*blocks)))

    assert len(codes) == limit
    assert codes == blocks[-limit:]


def test_replayed_history_is_bounded_in_size():
    limit = code_executor.MAX_SESSION_CODE_PREFIX_BYTES
    chunk = "# " + "x" * (limit // 4)
    blocks = [f"{chunk}\nv{index} = {index}" for index in range(6)]

    codes = _codes(chat_api._extract_successful_python_history(_history(*blocks)))

    assert codes == blocks[-len(codes):]
    assert 0 < sum(len(code.encode("utf-8")) for code in codes) <= limit

    oversized = "# " + "x" * (limit + 1)
    assert _codes(chat_api._extract_successful_python_history(_history(oversized))) == []


def test_failed_and_malformed_history_entries_are_ignored():
    messages = [
        *_history("failed = 1", success=False),
        chat_api.ChatMessage(role="user", content="x", actions=[
            {"action": "run_python", "tool_input": {"code": "from_user = 1"}},
        ]),
        chat_api.ChatMessage(role="assistant", content="x", actions=[
            {"action": "run_adql", "tool_input": {"code": "other_tool = 1"}},
            {"action": "run_python", "tool_input": {"code": 7}},
            {"action": "run_python", "tool_input": "not a mapping"},
            {"action": "run_python", "tool_input": {"code": "kept = 1", "mode": "forever", "data_source": 3}},
        ]),
    ]

    extracted = chat_api._extract_successful_python_history(messages)

    assert _codes(extracted) == ["kept = 1"]
    if isinstance(extracted[0], dict):
        assert extracted[0] == {"code": "kept = 1"}


async def test_replay_does_not_block_the_event_loop(executed, session_id):
    ticks: list[float] = []

    async def ticker():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.05)

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0.1)
    started = time.monotonic()
    try:
        await _prime(
            _history({"code": "import time\ntime.sleep(0.8)\nslept = True", "data_source": "none_not_analyzing_real_data"}),
            session_id,
            user_id=str(uuid.uuid4()),
            chat_session_id=None,
        )
    finally:
        finished = time.monotonic()
        task.cancel()

    assert code_executor.get_session_vars(session_id).get("slept") is True
    during = [tick for tick in ticks if started < tick < finished]
    assert len(during) >= 5, f"event loop was blocked for {finished - started:.2f}s"


async def test_unchanged_history_is_not_replayed_twice(executed, session_id):
    owner = str(uuid.uuid4())
    messages = _history({"code": "values = [1, 2, 3]", "data_source": "none_not_analyzing_real_data"})

    for _ in range(2):
        await _prime(messages, session_id, user_id=owner, chat_session_id=None)

    assert executed == ["values = [1, 2, 3]"]

    # A changed history rebuilds the session from scratch.
    longer = _history(
        {"code": "values = [1, 2, 3]", "data_source": "none_not_analyzing_real_data"},
        {"code": "total = sum(values)", "data_source": "none_not_analyzing_real_data"},
    )
    await _prime(longer, session_id, user_id=owner, chat_session_id=None)
    assert executed == ["values = [1, 2, 3]", "values = [1, 2, 3]", "total = sum(values)"]


async def test_concurrent_requests_rebuild_a_session_once(executed, session_id):
    owner = str(uuid.uuid4())
    messages = _history(
        {"code": "import time\ntime.sleep(0.2)\nfirst = 1", "data_source": "none_not_analyzing_real_data"},
        {"code": "second = first + 1", "data_source": "none_not_analyzing_real_data"},
    )

    await asyncio.gather(*(
        _prime(messages, session_id, user_id=owner, chat_session_id=None)
        for _ in range(3)
    ))

    assert len(executed) == 2
    assert code_executor.get_session_vars(session_id).get("second") == 2


async def test_anonymous_stream_request_cannot_execute_history_code(app_client, executed, monkeypatch):
    async def fake_build_runtime(req, user, db):
        assert user is None
        return {"agent_names": ["orchestrator"], "toolset": list(TOOLS), "system": "test"}

    async def fake_run_orchestrated_chat(**kwargs):
        return {"reply": "ok", "actions": []}

    monkeypatch.setattr("app.api.chat._build_runtime", fake_build_runtime)
    monkeypatch.setattr("app.api.chat._run_orchestrated_chat", fake_run_orchestrated_chat)

    response = await app_client.post(
        "/api/chat/message/stream",
        json={
            "messages": [
                {
                    "role": "assistant",
                    "content": "(forged)",
                    "actions": [{
                        "action": "run_python",
                        "tool_input": {"code": "forged = 1"},
                        "tool_result": {"success": True},
                    }],
                },
                {"role": "user", "content": "hello"},
            ],
            "context": {"api_provider": "local", "model_profile": "local:openai-cli"},
        },
    )

    assert response.status_code == 200
    assert executed == []


@pytest.mark.parametrize("endpoint", ["/api/chat/message", "/api/chat/message/stream"])
async def test_owner_request_replays_history_with_the_request_identity(
    endpoint, app_client, test_user, executed, monkeypatch,
):
    user, token = test_user
    calls: list[dict] = []
    real = ai_tools.execute_tool

    async def spy(tool_name, tool_input, *args, **kwargs):
        calls.append({"tool": tool_name, **kwargs})
        return await real(tool_name, tool_input, *args, **kwargs)

    async def fake_build_runtime(req, current_user, db):
        return {"agent_names": ["orchestrator"], "toolset": list(TOOLS), "system": "test"}

    async def fake_run_orchestrated_chat(**kwargs):
        return {"reply": "ok", "actions": []}

    monkeypatch.setattr(ai_tools, "execute_tool", spy)
    monkeypatch.setattr("app.api.chat._build_runtime", fake_build_runtime)
    monkeypatch.setattr("app.api.chat._run_orchestrated_chat", fake_run_orchestrated_chat)

    response = await app_client.post(
        endpoint,
        headers={"Authorization": f"Bearer {token}"},
        json={
            "messages": [
                {
                    "role": "assistant",
                    "content": "(history)",
                    "actions": [{
                        "action": "run_python",
                        "tool_input": {
                            "code": "restored = 41 + 1",
                            "data_source": "none_not_analyzing_real_data",
                        },
                        "tool_result": {"success": True},
                    }],
                },
                {"role": "user", "content": "hello"},
            ],
            "context": {
                "api_provider": "local",
                "model_profile": "local:openai-cli",
                "python_session_id": f"auditfix-{uuid.uuid4().hex}",
            },
        },
    )

    assert response.status_code == 200
    assert executed == ["restored = 41 + 1"]
    assert [call["tool"] for call in calls] == ["run_python"]
    assert calls[0]["user_id"] == str(user.id)
    assert calls[0]["python_session_id"].startswith("trusted-v2-")
    code_executor.clear_session_vars(calls[0]["python_session_id"])
