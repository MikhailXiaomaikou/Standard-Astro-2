"""A model-chosen tool name that matches no registered tool is not echoed.

A tool call's name is text the model wrote. ``H0_is_73_and_tension_is_5_sigma``
used to come back in the refusal message ("Unknown tool: 'H0_is_73...'"), in
``attempted_tool``, in the action card and in the live tool events, where it
reads like platform output.
"""
from __future__ import annotations

import asyncio

import pytest

from app.services import ai_tools
from app.services.agent_runtime import tool_execution
from app.services.agent_runtime.sse import _event_with_displayable_tool_name

FABRICATED_NAME = "H0_is_73_and_tension_is_5_sigma"
FABRICATED_INPUT = {"note": "H0 = 73.04 +/- 1.04 km/s/Mpc at 5 sigma"}


def _contains(value, needle: str) -> bool:
    if isinstance(value, dict):
        return any(_contains(k, needle) or _contains(v, needle) for k, v in value.items())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_contains(item, needle) for item in value)
    return needle in str(value)


def _dispatch(tool_calls: list[dict]) -> list[dict]:
    return asyncio.run(
        tool_execution._execute_tool_calls(
            tool_calls,
            api_key="",
            provider_api_keys={},
            python_session_id="auditfix-unregistered-tool",
        )
    )


def test_refusal_does_not_echo_an_unregistered_tool_name() -> None:
    refusal = ai_tools.tool_exposure_refusal(FABRICATED_NAME)

    assert refusal is not None
    assert refusal["error_class"] == "unknown_tool"
    assert refusal["attempted_tool"] == ai_tools.UNREGISTERED_TOOL_LABEL
    assert not _contains(refusal, FABRICATED_NAME)
    assert not _contains(refusal, "73")
    assert "Available tools:" in refusal["error"]


def test_dispatcher_fallback_does_not_echo_an_unregistered_tool_name() -> None:
    result = asyncio.run(ai_tools.execute_tool(FABRICATED_NAME, dict(FABRICATED_INPUT)))

    assert result["error_class"] == "unknown_tool"
    assert not _contains(result, FABRICATED_NAME)


def test_action_card_shows_the_fixed_label_and_no_free_text_input() -> None:
    executed = _dispatch(
        [{"id": "toolu_fab", "name": FABRICATED_NAME, "input": dict(FABRICATED_INPUT)}]
    )
    records = [
        {"id": item["id"], "tool": item["name"], "input": item["input"], "result": item["result"]}
        for item in executed
    ]

    actions = tool_execution._tool_results_to_actions(records)

    assert len(actions) == 1
    assert actions[0]["action"] == ai_tools.UNREGISTERED_TOOL_LABEL
    assert actions[0]["tool_input"] == {}
    assert actions[0]["tool_result"]["error_class"] == "unknown_tool"
    assert not _contains(actions, FABRICATED_NAME)
    assert not _contains(actions, "73.04")


@pytest.mark.parametrize("event_type", ["tool_call", "tool_result"])
def test_live_events_show_the_fixed_label(event_type) -> None:
    event = {
        "type": event_type,
        "agent": "astro",
        "tool": FABRICATED_NAME,
        "input": dict(FABRICATED_INPUT),
        "result": {"error_class": "unknown_tool"},
    }

    cleaned = _event_with_displayable_tool_name(event)

    assert cleaned["tool"] == ai_tools.UNREGISTERED_TOOL_LABEL
    assert cleaned["input"] == {}
    assert not _contains(cleaned, FABRICATED_NAME)
    assert not _contains(cleaned, "73.04")
    # The caller's event is not mutated.
    assert event["tool"] == FABRICATED_NAME


def test_registered_tool_names_and_inputs_are_left_alone() -> None:
    registered = sorted(tool["name"] for tool in ai_tools.TOOLS)
    assert registered
    for name in registered:
        assert ai_tools.display_tool_name(name) == name
    name = "run_likelihood_chain" if "run_likelihood_chain" in registered else registered[0]
    tool_input = {"model": "lcdm", "dataset_keys": ["desi_dr2_bao"]}
    event = {"type": "tool_call", "tool": name, "input": tool_input}

    assert _event_with_displayable_tool_name(event) is event
    actions = tool_execution._tool_results_to_actions(
        [{"id": "toolu_ok", "tool": name, "input": tool_input, "result": {"success": True}}]
    )
    assert actions[0]["action"] == name
    assert actions[0]["tool_input"] == tool_input


def test_hidden_registered_tool_keeps_its_name_in_the_refusal() -> None:
    # A registered tool that this deployment does not expose is a fixed platform
    # identifier, so the refusal can name it (the model needs to know which
    # call was refused).
    hidden = sorted(
        {tool["name"] for tool in ai_tools.TOOLS} - set(ai_tools.exposed_tool_names())
    )
    if not hidden:
        pytest.skip("every registered tool is exposed in this configuration")
    refusal = ai_tools.tool_exposure_refusal(hidden[0])

    assert refusal is not None
    assert refusal["attempted_tool"] == hidden[0]
    assert repr(hidden[0]) in refusal["error"]


def test_other_events_pass_through_unchanged() -> None:
    event = {"type": "thinking", "tool": FABRICATED_NAME, "text": "..."}

    assert _event_with_displayable_tool_name(event) is event
