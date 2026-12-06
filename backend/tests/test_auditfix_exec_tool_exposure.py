"""Audit-fix regressions: tool exposure is enforced where tools are dispatched.

X1  the agent-runtime dispatcher refuses any tool name outside the set that
    is offered to the model (hidden-by-focus schemas and schema-less
    dispatcher branches alike);
X3  user-tool macros validate and execute against that same set, at save
    time and again at run time;
X10 a sampler-bound cosmology tool that outlives the interactive deadline
    returns an explicit "submit as a job" result instead of "retry".
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import textwrap

import pytest

from app.config import settings
from app.services import ai_tools
from app.services.agent_runtime.tool_execution import _execute_tool_calls

# Has a schema in TOOLS but is not in the cosmology allowlist.
HIDDEN_SCHEMA_TOOL = "run_pipeline"
# Has a dispatcher branch but no schema at all, so no focus ever offers it.
GHOST_DISPATCH_TOOL = "query_vo_service"
EXPOSED_TOOL = "list_cosmology_datasets"


@pytest.fixture(autouse=True)
def _cosmology_focus(monkeypatch):
    from app.api import chat
    from app.services.prompt_loader import build_allowed_tools

    build_allowed_tools.cache_clear()
    monkeypatch.setenv("ASTRO_RESEARCH_FOCUS", "cosmology")
    monkeypatch.setattr(chat, "_ASTRO_RESEARCH_FOCUS", "cosmology")
    yield
    build_allowed_tools.cache_clear()


def _model_visible_names() -> set[str]:
    """Names chat offers the model: _build_runtime's sandbox rule + focus gate."""
    from app.api import chat

    offered = list(ai_tools.TOOLS)
    if settings.sandbox_backend == "disabled":
        offered = [tool for tool in offered if tool.get("name") != "run_python"]
    return {tool["name"] for tool in chat._filter_tools_by_research_focus(offered)}


def _dispatch(calls: list[dict], **kwargs) -> list[dict]:
    return asyncio.run(
        _execute_tool_calls(
            calls,
            api_key="",
            provider_api_keys={},
            python_session_id="pytest-auditfix-exposure",
            **kwargs,
        )
    )


def _record_execute_tool(monkeypatch) -> list[str]:
    executed: list[str] = []

    async def fake_execute_tool(tool_name, tool_input, *args, **kwargs):
        executed.append(tool_name)
        return {"success": True, "echo": tool_name}

    monkeypatch.setattr(ai_tools, "execute_tool", fake_execute_tool)
    return executed


# ---------------------------------------------------------------- X1


def test_build_runtime_still_applies_the_sandbox_rule_mirrored_here():
    """_model_visible_names() mirrors chat._build_runtime; keep them in step."""
    from app.api import chat

    source = inspect.getsource(chat._build_runtime)
    assert 'settings.sandbox_backend == "disabled"' in source
    assert '"run_python"' in source


@pytest.mark.parametrize("lightweight_verification", [False, True])
@pytest.mark.parametrize("sandbox_backend", ["disabled", "subprocess", "inprocess"])
def test_dispatch_allowed_set_equals_model_visible_list(
    monkeypatch, lightweight_verification, sandbox_backend
):
    monkeypatch.setattr(
        settings, "lightweight_verification_enabled", lightweight_verification
    )
    monkeypatch.setattr(settings, "sandbox_backend", sandbox_backend)

    visible = _model_visible_names()
    allowed = set(ai_tools.exposed_tool_names())

    assert visible, "the cosmology focus must expose tools"
    assert allowed == visible
    assert HIDDEN_SCHEMA_TOOL not in allowed
    assert GHOST_DISPATCH_TOOL not in allowed
    assert ("run_python" in allowed) is (sandbox_backend != "disabled")
    assert ("verify_scalar_derivation" in allowed) is lightweight_verification


def test_every_model_visible_tool_passes_the_dispatch_gate(monkeypatch):
    monkeypatch.setattr(settings, "lightweight_verification_enabled", True)
    monkeypatch.setattr(settings, "sandbox_backend", "inprocess")
    visible = sorted(_model_visible_names())
    executed = _record_execute_tool(monkeypatch)

    results = _dispatch(
        [{"id": f"toolu_{i}", "name": name, "input": {}} for i, name in enumerate(visible)]
    )

    assert sorted(executed) == visible
    assert len(results) == len(visible)
    for entry in results:
        assert entry["result"].get("error_class") != "unknown_tool", entry


def test_every_model_visible_tool_has_a_dispatcher_branch(monkeypatch):
    """Each exposed name resolves to a branch of _execute_tool_inner."""
    monkeypatch.setattr(settings, "lightweight_verification_enabled", True)
    monkeypatch.setattr(settings, "sandbox_backend", "inprocess")

    tree = ast.parse(textwrap.dedent(inspect.getsource(ai_tools._execute_tool_inner)))
    dispatched: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "tool_name"
        ):
            continue
        for comparator in node.comparators:
            if isinstance(comparator, ast.Name):
                collection = getattr(ai_tools, comparator.id, ())
                dispatched.update(str(item) for item in collection)
                continue
            for sub in ast.walk(comparator):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    dispatched.add(sub.value)

    assert not sorted(ai_tools.exposed_tool_names() - dispatched)


@pytest.mark.parametrize("tool_name", [HIDDEN_SCHEMA_TOOL, GHOST_DISPATCH_TOOL])
def test_dispatcher_refuses_tool_outside_the_exposed_set(monkeypatch, tool_name):
    executed = _record_execute_tool(monkeypatch)

    results = _dispatch(
        [{"id": "toolu_hidden", "name": tool_name, "input": {"service_url": "http://127.0.0.1/"}}]
    )

    assert executed == [], "a tool outside the exposed set reached execute_tool"
    result = results[0]["result"]
    assert result["success"] is False
    assert result["error_class"] == "unknown_tool"
    # A registered-but-hidden name is echoed; a name with no schema at all is
    # model-written text and is reported under the fixed label instead.
    assert result["attempted_tool"] == ai_tools.display_tool_name(tool_name)
    assert ai_tools.display_tool_name(HIDDEN_SCHEMA_TOOL) == HIDDEN_SCHEMA_TOOL
    assert ai_tools.display_tool_name(GHOST_DISPATCH_TOOL) == ai_tools.UNREGISTERED_TOOL_LABEL
    exposed = set(ai_tools.exposed_tool_names())
    assert set(result["available_tools"]) == exposed
    assert tool_name not in result["available_tools"]


def test_exposed_tool_still_reaches_execute_tool(monkeypatch):
    executed = _record_execute_tool(monkeypatch)

    results = _dispatch([{"id": "toolu_ok", "name": EXPOSED_TOOL, "input": {}}])

    assert executed == [EXPOSED_TOOL]
    assert results[0]["result"] == {"success": True, "echo": EXPOSED_TOOL}


def test_dispatcher_fails_closed_when_exposure_policy_is_unavailable(monkeypatch):
    executed = _record_execute_tool(monkeypatch)

    def broken_policy():
        raise RuntimeError("manifest unreadable")

    monkeypatch.setattr(ai_tools, "exposed_tool_names", broken_policy)

    results = _dispatch([{"id": "toolu_ok", "name": EXPOSED_TOOL, "input": {}}])

    assert executed == []
    assert results[0]["result"]["error_class"] == "unknown_tool"
    assert results[0]["result"]["available_tools"] == []


@pytest.mark.asyncio
async def test_unknown_tool_reply_lists_only_exposed_tools():
    result = await ai_tools.execute_tool("tool_that_does_not_exist", {})

    assert result["error_class"] == "unknown_tool"
    exposed = _model_visible_names()
    assert set(result["available_tools"]) == exposed
    hidden = {tool["name"] for tool in ai_tools.TOOLS} - exposed
    assert HIDDEN_SCHEMA_TOOL in hidden
    listed = set(str(result["error"]).split("Available tools:", 1)[1].replace(" ", "").split(","))
    assert not (listed & hidden), sorted(listed & hidden)


def test_focus_all_is_the_only_escape_hatch(monkeypatch):
    from app.api import chat

    monkeypatch.setenv("ASTRO_RESEARCH_FOCUS", "all")
    monkeypatch.setattr(chat, "_ASTRO_RESEARCH_FOCUS", "all")
    assert HIDDEN_SCHEMA_TOOL in ai_tools.exposed_tool_names()
    assert set(ai_tools.exposed_tool_names()) == _model_visible_names()
    # No schema, so no focus offers it and no focus dispatches it.
    assert GHOST_DISPATCH_TOOL not in ai_tools.exposed_tool_names()

    for stale in ("", "exoplanet", "cosmolgy"):
        monkeypatch.setenv("ASTRO_RESEARCH_FOCUS", stale)
        monkeypatch.setattr(chat, "_ASTRO_RESEARCH_FOCUS", stale)
        assert HIDDEN_SCHEMA_TOOL not in ai_tools.exposed_tool_names()
        assert set(ai_tools.exposed_tool_names()) == _model_visible_names()


# ---------------------------------------------------------------- X3


@pytest.fixture
def _empty_user_tool_store():
    from app.services._kv_store import use_memory_backend_for_testing
    from app.services.user_tools import _STORE

    use_memory_backend_for_testing()
    _STORE.clear_namespace()
    yield
    _STORE.clear_namespace()


def _create_macro(tool_id: str, step_tool: str) -> dict:
    from app.services.user_tools import create_user_tool

    return create_user_tool(
        scope="user:auditfix",
        tool_id=tool_id,
        display_name="Audit macro",
        description="A saved macro used by the exposure regression tests.",
        input_schema={"type": "object", "properties": {}},
        steps=[{"tool_name": step_tool, "input": {}}],
    )


@pytest.mark.parametrize("step_tool", [HIDDEN_SCHEMA_TOOL, GHOST_DISPATCH_TOOL])
def test_macro_save_rejects_step_outside_the_exposed_set(
    _empty_user_tool_store, step_tool
):
    from app.services.user_tools import UserToolError, list_user_tools

    with pytest.raises(UserToolError, match="unknown platform tool"):
        _create_macro("hidden_step", step_tool)

    assert list_user_tools("user:auditfix") == []


@pytest.mark.asyncio
async def test_stored_macro_with_hidden_step_is_refused_at_run_time(
    monkeypatch, _empty_user_tool_store
):
    """A definition saved under a wider configuration must not run later."""
    from app.services.user_tools import execute_user_tool

    monkeypatch.setenv("ASTRO_RESEARCH_FOCUS", "all")
    _create_macro("saved_when_wide", HIDDEN_SCHEMA_TOOL)
    monkeypatch.setenv("ASTRO_RESEARCH_FOCUS", "cosmology")
    executed = _record_execute_tool(monkeypatch)

    result = await execute_user_tool(
        scope="user:auditfix", tool_id="saved_when_wide", arguments={}
    )

    assert executed == []
    assert result["success"] is False
    assert result["__tool_status__"] == "FAILED"
    assert result["error_class"] == "user_tool_step_not_allowed"
    assert HIDDEN_SCHEMA_TOOL in result["error"]
    assert result["steps_run"] == 0


@pytest.mark.asyncio
async def test_macro_with_exposed_step_still_saves_and_runs(
    monkeypatch, _empty_user_tool_store
):
    from app.services.user_tools import execute_user_tool

    _create_macro("exposed_step", EXPOSED_TOOL)
    executed = _record_execute_tool(monkeypatch)

    result = await execute_user_tool(
        scope="user:auditfix", tool_id="exposed_step", arguments={}
    )

    assert executed == [EXPOSED_TOOL]
    assert result["success"] is True


# ---------------------------------------------------------------- X10


def test_sampler_tool_past_deadline_returns_job_guidance_not_retry(monkeypatch):
    """Both calls hang; only the sampler-bound tool gets the job-path result."""
    import time

    async def never_returns(tool_name, tool_input, *args, **kwargs):
        await asyncio.sleep(3600)

    monkeypatch.setattr(ai_tools, "execute_tool", never_returns)
    sampler_tool, ordinary_tool = "run_cosmology_likelihood_chain", "search_literature"
    assert {sampler_tool, ordinary_tool, "fit_cosmology_mcmc"} <= _model_visible_names()

    results = _dispatch(
        [
            {"id": "toolu_chain", "name": sampler_tool, "input": {}},
            {"id": "toolu_mcmc", "name": "fit_cosmology_mcmc", "input": {}},
            {"id": "toolu_lit", "name": ordinary_tool, "input": {}},
        ],
        # Shrinks every per-tool deadline to just above the 8 s minimum window.
        loop_deadline=time.monotonic() + 10.0,
        summary_reserve_s=1.0,
    )
    by_tool = {entry["name"]: entry["result"] for entry in results}

    chain = by_tool[sampler_tool]
    assert chain["success"] is False
    assert chain["error_class"] == "exceeds_interactive_deadline"
    assert chain["__tool_status__"] == "FAILED"
    assert chain["__do_not_claim__"] is True
    assert chain["retry_same_call"] is False
    assert chain["background_job_path"] is None
    assert "exceeds the interactive deadline" in chain["error"]
    assert "start_registered_workflow" in chain["error"]
    assert "Retry with narrower parameters" not in chain["error"]
    assert chain["base_deadline_seconds"] == 45

    mcmc = by_tool["fit_cosmology_mcmc"]
    assert mcmc["error_class"] == "exceeds_interactive_deadline"
    assert "background=true" in mcmc["background_job_path"]
    assert "get_cosmology_run_status" in mcmc["error"]

    ordinary = by_tool[ordinary_tool]
    assert ordinary["error_class"] == "tool_timeout"
    assert "Retry with narrower parameters" in ordinary["error"]
