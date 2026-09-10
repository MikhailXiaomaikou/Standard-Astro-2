"""Runtime injection preserves the public chat and evaluation call paths."""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path

from app.api import chat
from app.config import settings
from app.services.agent_runtime import loop
from app.services.agent_runtime.dependencies import RuntimeDependencies


def _loop_kwargs() -> dict:
    return {
        "system": "Test system",
        "messages": [{"role": "user", "content": "Fetch the archive row."}],
        "tools": [{"name": "run_adql", "input_schema": {}}],
        "provider_api_keys": {},
        "agent_name": "orchestrator",
        "python_session_id": "runtime-dependencies-test",
    }


def test_public_wrapper_preserves_signature_and_binds_current_collaborators(monkeypatch):
    expected_parameters = (
        "system", "messages", "tools", "provider_api_keys", "agent_name",
        "python_session_id", "preferred_backend", "model_profile", "user_id",
        "chat_session_id", "on_event", "workflow_budget",
    )
    signature = inspect.signature(chat._run_agent_loop)
    assert tuple(signature.parameters) == expected_parameters
    assert all(
        param.kind is inspect.Parameter.KEYWORD_ONLY
        for param in signature.parameters.values()
    )
    assert all(
        signature.parameters[name].default is inspect.Parameter.empty
        for name in expected_parameters[:6]
    )
    assert all(signature.parameters[name].default is None for name in expected_parameters[6:])

    captured = []
    sentinel_result = {"reply": "Forwarded result"}

    async def capture(**kwargs):
        captured.append(kwargs)
        return sentinel_result

    async def fake_llm(**kwargs):
        raise AssertionError("The capture stub should not call the LLM")

    async def fake_executor(*args, **kwargs):
        raise AssertionError("The capture stub should not execute tools")

    def fake_filter(tools):
        return tools

    async def on_event(event):
        pass

    monkeypatch.setattr(chat, "_run_agent_loop_impl", capture)
    monkeypatch.setattr(chat, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat, "_execute_tool_calls", fake_executor)
    monkeypatch.setattr(chat, "_filter_tools_by_research_focus", fake_filter)
    monkeypatch.setattr(chat, "_ASTRO_RESEARCH_FOCUS", "cosmology")
    kwargs = {
        **_loop_kwargs(),
        "preferred_backend": "local",
        "model_profile": object(),
        "user_id": "test-user",
        "chat_session_id": "test-chat",
        "on_event": on_event,
        "workflow_budget": {"mode": "long"},
    }
    assert asyncio.run(chat._run_agent_loop(**kwargs)) is sentinel_result
    dependencies = captured[0].pop("dependencies")
    assert captured[0] == kwargs
    assert all(captured[0][name] is value for name, value in kwargs.items())
    assert dependencies.llm_messages_create is fake_llm
    assert dependencies.execute_tool_calls is fake_executor
    assert dependencies.filter_tools is fake_filter
    assert dependencies.research_focus == "cosmology"

    async def replacement_llm(**kwargs):
        raise AssertionError("The capture stub should not call the replacement")

    monkeypatch.setattr(chat, "_llm_messages_create", replacement_llm)
    monkeypatch.setattr(chat, "_ASTRO_RESEARCH_FOCUS", "all")
    asyncio.run(chat._run_agent_loop(**kwargs))
    assert captured[1]["dependencies"].llm_messages_create is replacement_llm
    assert captured[1]["dependencies"].research_focus == "all"
    assert dependencies.llm_messages_create is fake_llm
    assert dependencies.research_focus == "cosmology"


def test_core_uses_injected_model_executor_and_filter_without_chat_globals(monkeypatch):
    monkeypatch.setattr(settings, "lightweight_verification_enabled", False)
    model_calls = []
    execution_calls = []
    offered_tools = []

    def forbidden(*args, **kwargs):
        raise AssertionError("Core must use its supplied collaborators")

    monkeypatch.setattr(chat, "_llm_messages_create", forbidden)
    monkeypatch.setattr(chat, "_execute_tool_calls", forbidden)
    monkeypatch.setattr(chat, "_filter_tools_by_research_focus", forbidden)

    async def model(**kwargs):
        model_calls.append(kwargs)
        if len(model_calls) == 1:
            return {
                "content": "Retrieving the archive row.",
                "stop_reason": "tool_use",
                "tool_calls": [{"id": "injected-call", "name": "run_adql", "input": {"query": "SELECT parallax FROM archive"}}],
            }
        return {"content": "The archive row is available in the tool results.", "stop_reason": "end_turn", "tool_calls": []}

    async def execute(tool_calls, *args, **kwargs):
        execution_calls.append((tool_calls, args, kwargs))
        return [{
            **tool_calls[0],
            "result": {
                "success": True,
                "rows": [{"parallax": 5.0}],
                "row_count": 1,
                "analysis_status": "COMPLETED",
                "data_origin": "archive",
            },
        }]

    def filter_tools(tools):
        offered_tools.append([tool["name"] for tool in tools])
        return [tool for tool in tools if tool["name"] == "run_adql"]

    kwargs = _loop_kwargs()
    kwargs["tools"].append({"name": "not_offered", "input_schema": {}})
    result = asyncio.run(loop._run_agent_loop(
        **kwargs,
        dependencies=RuntimeDependencies(model, execute, filter_tools, "all"),
    ))
    assert len(model_calls) == 2
    assert len(execution_calls) == 1
    assert len(offered_tools) == 2
    assert all([tool["name"] for tool in call["tools"]] == ["run_adql"] for call in model_calls)
    assert execution_calls[0][1][2] == kwargs["python_session_id"]
    assert result["tool_results"][0]["tool"] == "run_adql"
    assert result["reply"] == (
        "Retrieving the archive row.\n\n"
        "The archive row is available in the tool results."
    )
    assert result["validation_summary"]["blocked"] is False


def test_existing_evaluator_counter_counts_public_loop_and_regeneration(monkeypatch):
    from scripts import evaluate_standard_astro_v02 as evaluator

    monkeypatch.setattr(settings, "lightweight_verification_enabled", False)
    monkeypatch.setattr(evaluator, "_LLM_CALL_COUNT", 0)
    monkeypatch.setattr(evaluator, "_VISIBLE_TOOLS_LOG", [])
    replies = iter([
        "The parallax is 7.36 mas.",
        "No archive measurements were retrieved, so a parallax measurement cannot be reported.",
    ])

    async def fake_llm(**kwargs):
        return {"content": next(replies), "stop_reason": "end_turn", "tool_calls": []}

    monkeypatch.setattr(chat, "_llm_messages_create", fake_llm)
    evaluator._install_llm_call_counter()
    result = asyncio.run(chat._run_agent_loop(**_loop_kwargs()))

    assert evaluator._LLM_CALL_COUNT == 2
    assert evaluator._VISIBLE_TOOLS_LOG == [["run_adql"], []]
    assert result["validation_summary"]["regen_count"] == 1
    assert result["validation_summary"]["blocked"] is False
    assert "7.36" not in result["reply"]


def test_interleaved_core_loops_keep_their_dependencies_and_sessions(monkeypatch):
    monkeypatch.setattr(settings, "lightweight_verification_enabled", False)

    async def exercise():
        started = {name: asyncio.Event() for name in ("alpha", "beta")}
        traces = {name: [] for name in started}

        def dependencies_for(name):
            other = "beta" if name == "alpha" else "alpha"
            model_call_count = 0

            async def model(**kwargs):
                nonlocal model_call_count
                model_call_count += 1
                traces[name].append(f"model:{model_call_count}")
                assert [tool["name"] for tool in kwargs["tools"]] == ["run_adql"]
                if model_call_count == 1:
                    started[name].set()
                    await started[other].wait()
                    return {
                        "content": "",
                        "stop_reason": "tool_use",
                        "tool_calls": [{
                            "id": f"{name}-call",
                            "name": "run_adql",
                            "input": {"query": f"SELECT parallax FROM {name}"},
                        }],
                    }
                assert model_call_count == 2
                return {
                    "content": f"The {name} archive row is available.",
                    "stop_reason": "end_turn",
                    "tool_calls": [],
                }

            async def execute(tool_calls, api_key, provider_keys, python_session_id, **kwargs):
                traces[name].append("execute")
                assert all(event.is_set() for event in started.values())
                assert python_session_id == f"python-{name}"
                assert kwargs["chat_session_id"] == f"chat-{name}"
                assert kwargs["user_id"] == f"user-{name}"
                assert tool_calls[0]["id"] == f"{name}-call"
                assert tool_calls[0]["input"]["query"] == f"SELECT parallax FROM {name}"
                return [{
                    **tool_calls[0],
                    "result": {
                        "success": True,
                        "rows": [{"target": name, "parallax": 5.0}],
                        "row_count": 1,
                        "analysis_status": "COMPLETED",
                        "data_origin": "archive",
                    },
                }]

            def filter_tools(tools):
                traces[name].append("filter")
                return [tool for tool in tools if tool["name"] == "run_adql"]

            return RuntimeDependencies(model, execute, filter_tools, "all")

        async def run(name):
            return await loop._run_agent_loop(
                **{
                    **_loop_kwargs(),
                    "python_session_id": f"python-{name}",
                    "chat_session_id": f"chat-{name}",
                    "user_id": f"user-{name}",
                },
                dependencies=dependencies_for(name),
            )

        results = await asyncio.wait_for(
            asyncio.gather(run("alpha"), run("beta")), timeout=5,
        )
        for name, result in zip(started, results):
            assert traces[name] == ["filter", "model:1", "execute", "filter", "model:2"]
            assert result["reply"] == f"The {name} archive row is available."
            assert result["tool_results"][0]["result"]["rows"][0]["target"] == name
            assert result["validation_summary"]["blocked"] is False

    asyncio.run(exercise())


def test_runtime_loop_and_dependencies_do_not_import_api_modules():
    runtime_dir = Path(loop.__file__).parent
    for path in (runtime_dir / "loop.py", runtime_dir / "dependencies.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported_modules = [node.module or ""]
                if node.module == "app":
                    imported_modules.extend(f"app.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                imported_modules = [alias.name for alias in node.names]
            else:
                continue
            assert not any(name == "app.api" or name.startswith("app.api.") for name in imported_modules), f"{path.name}:{node.lineno} imports an API module"
