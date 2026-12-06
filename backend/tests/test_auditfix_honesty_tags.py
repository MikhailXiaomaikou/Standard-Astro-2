"""Audit fix B2: internal tags and reasoning blocks must not reach the user.

Before the fix only the exact lowercase ``<tools_returned_nothing/>`` spelling
took the abstention path.  Case, separator and HTML-escaped variants, a
``<thinking>`` block and an unterminated ``<actions>`` fragment shipped raw
with ``response_disposition == "full"``.  These tests pin that every variant
is routed to the abstention path, that internal markup is stripped from the
final reply, that a markup-only reply falls back to the existing empty-reply
message, and that ordinary prose with ``<`` / ``>`` is left alone.
"""

from __future__ import annotations

import asyncio

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.abstention import (
    _parse_abstention_tag,
    _parse_actions,
    _reply_looks_truncated,
    _strip_actions_from_reply,
)

_QUESTION = "Please explain briefly what you can tell me about this topic."

_TAG_VARIANTS = {
    "canonical": '<tools_returned_nothing failed_tools="run_adql"/>',
    "title_case": '<Tools_Returned_Nothing failed_tools="run_adql"/>',
    "upper_case": "<TOOLS_RETURNED_NOTHING/>",
    "space_after_bracket": "< tools_returned_nothing />",
    "hyphenated": '<tools-returned-nothing failed_tools="run_adql"/>',
    "spaced_name": "<tools returned nothing/>",
    "html_escaped": "&lt;tools_returned_nothing/&gt;",
    "double_escaped": "&amp;lt;tools_returned_nothing/&amp;gt;",
    "fullwidth_brackets": "＜tools_returned_nothing/＞",
    "open_close_pair": "<tools_returned_nothing></tools_returned_nothing>",
    "gt_inside_attribute": '<tools_returned_nothing rationale="a > b"/>',
    "compact_legacy": '<toolsreturnednothing failedtools="run_adql"/>',
    "after_reasoning_block": "<thinking>plan</thinking><tools_returned_nothing/>",
}
_RAW_MARKERS = (
    "tools_returned_nothing", "tools-returned-nothing", "tools returned nothing",
    "toolsreturnednothing", "&lt;", "&gt;", "<thinking", "</thinking", "<think",
    "</think", "<actions", "</actions", "<|", "|>", "<tool_call", "＜",
)


def _drive_zero_tool_turn(monkeypatch, reply: str) -> dict:
    async def fake_llm(**_kwargs):
        return {"content": reply, "stop_reason": "end_turn", "tool_calls": []}

    async def fake_exec(tool_calls, *_args, **_kwargs):  # pragma: no cover
        raise AssertionError(f"no tool call expected: {tool_calls}")

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", fake_exec)
    return asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{"role": "user", "content": _QUESTION}],
            tools=[],
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-tags",
        )
    )


def _assert_no_raw_markup(reply: str) -> None:
    lowered = reply.lower()
    for marker in _RAW_MARKERS:
        assert marker not in lowered, (marker, reply)


@pytest.mark.parametrize("reply", _TAG_VARIANTS.values(), ids=_TAG_VARIANTS.keys())
def test_every_abstention_tag_spelling_is_parsed(reply):
    assert _parse_abstention_tag(reply) is not None


def test_variant_attributes_are_read():
    assert _parse_abstention_tag(_TAG_VARIANTS["hyphenated"]) == {
        "failed_tools": "run_adql"
    }
    assert _parse_abstention_tag(_TAG_VARIANTS["gt_inside_attribute"]) == {
        "rationale": "a > b"
    }
    assert _parse_abstention_tag(
        '<Tools-Returned-Nothing failed-tools="run_adql" suggested-next-step="retry"/>'
    ) == {"failed_tools": "run_adql", "suggested_next_step": "retry"}


@pytest.mark.parametrize("reply", _TAG_VARIANTS.values(), ids=_TAG_VARIANTS.keys())
def test_agent_loop_routes_every_tag_spelling_to_the_abstention_card(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    assert result.get("honest_abstention") is True, result["reply"]
    assert result["validation_summary"]["response_disposition"] == "abstention"
    assert "Honest reply" in result["reply"]
    _assert_no_raw_markup(result["reply"])


@pytest.mark.parametrize(
    "reply",
    [
        'Sure.\n<Tools_Returned_Nothing rationale="The archive timed out."/>\nAnyway.',
        "Sure.\n&lt;tools-returned-nothing/&gt;\nAnyway.",
        '<tools_returned_nothing rationale="unterminated',
    ],
    ids=["variant_inside_prose", "escaped_inside_prose", "unterminated_tag"],
)
def test_agent_loop_never_shows_an_embedded_or_broken_tag(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    _assert_no_raw_markup(result["reply"])
    assert "not reporting unsupported numerical conclusions" in result["reply"]


_INTERNAL_MARKUP = {
    "thinking_block": (
        "<thinking>secret plan: the Hubble constant is 73</thinking>"
        "The answer is unknown."
    ),
    "think_block_with_attributes": (
        '<think mode="deep">secret plan: the Hubble constant is 73</think>'
        "The answer is unknown."
    ),
    "dangling_reasoning_closer": (
        "secret plan: the Hubble constant is 73</think>The answer is unknown."
    ),
    "unterminated_reasoning_opener": (
        "The answer is unknown.<thinking>secret plan: the Hubble constant is 73"
    ),
    "escaped_reasoning_block": (
        "&lt;thinking&gt;secret plan: the Hubble constant is 73&lt;/thinking&gt;"
        "The answer is unknown."
    ),
    "unterminated_actions_fragment": (
        'The answer is unknown. <actions>{"secret plan": "Hubble constant is 73'
    ),
    "stray_actions_closer": "The answer is unknown.</actions>",
    "tool_call_scaffolding": (
        '<tool_call>{"name": "run_adql", "secret plan": 73}</tool_call>'
        "The answer is unknown."
    ),
    "chat_template_tokens": "<|im_start|>assistant\nThe answer is unknown.<|im_end|>",
}


@pytest.mark.parametrize("reply", _INTERNAL_MARKUP.values(), ids=_INTERNAL_MARKUP.keys())
def test_agent_loop_strips_internal_markup_and_keeps_the_answer(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    assert result["reply"] == "The answer is unknown."
    assert "secret plan" not in result["reply"]
    assert "73" not in result["reply"]


@pytest.mark.parametrize(
    "reply",
    [
        "<thinking>secret plan: the Hubble constant is 73</thinking>",
        "<thinking>secret plan: the Hubble constant is 73",
        '<actions>{"secret plan": "Hubble constant is 73',
        '<tool_call>{"name": "run_adql", "secret plan": 73}</tool_call>',
    ],
    ids=["reasoning_only", "unterminated_reasoning", "unterminated_actions", "tool_call_only"],
)
def test_markup_only_reply_uses_the_existing_empty_reply_fallback(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    assert "secret plan" not in result["reply"]
    assert "73" not in result["reply"]
    _assert_no_raw_markup(result["reply"])
    assert any(
        item.get("gate") == "empty_reply_fallback"
        for item in result["validation_summary"]["interventions"]
    ), result["validation_summary"]


@pytest.mark.parametrize(
    "reply",
    [
        "The topic is broad; x < 3 and y > 2 are just inequalities.",
        "In code you would write `if a < b: pass` and keep a<b and c>d apart.",
        "The bound H0 &gt; 60 is quoted as an HTML entity in some pages.",
        "Markdown such as **bold** and a > quoted line is ordinary prose.",
    ],
)
def test_agent_loop_leaves_ordinary_angle_brackets_alone(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    assert result["reply"] == reply
    assert result["validation_summary"]["response_disposition"] == "full"


def test_complete_action_blocks_still_parse_and_are_removed(monkeypatch):
    reply = 'Done. <Actions>[{"action": "noop"}]</Actions>'
    assert _parse_actions(reply) == [{"action": "noop"}]
    assert _strip_actions_from_reply(reply) == "Done."

    result = _drive_zero_tool_turn(
        monkeypatch, 'Done. <actions>[{"action": "noop"}]</actions>'
    )
    assert result["reply"] == "Done."
    assert result["actions"] == [{"action": "noop"}]


def test_a_tag_name_quoted_in_inline_code_does_not_cut_the_reply():
    quoted = "The platform reads `<actions>` blocks. Nothing else changes."
    assert _strip_actions_from_reply(quoted).endswith("Nothing else changes.")


@pytest.mark.parametrize("reply", _TAG_VARIANTS.values(), ids=_TAG_VARIANTS.keys())
def test_abstention_variants_are_complete_replies_not_truncations(reply):
    assert _reply_looks_truncated(reply) is False


def test_post_validation_scrub_removes_the_tag_but_keeps_platform_text():
    from app.services.agent_runtime.abstention import _scrub_reply_markup

    gated = (
        "⚠ Reply withheld: one value had no tool support.\n\n"
        'Draft: the fit failed. <Tools-Returned-Nothing rationale="H0 is 73 > 70"/>\n\n'
        "Tool summary: 1 row returned."
    )
    scrubbed = _scrub_reply_markup(gated, validated=True)

    assert "⚠ Reply withheld: one value had no tool support." in scrubbed
    assert "Tool summary: 1 row returned." in scrubbed
    assert "H0 is 73" not in scrubbed
    _assert_no_raw_markup(scrubbed)
    # Fresh model text with an embedded tag is still replaced as a whole.
    fresh = _scrub_reply_markup(gated)
    assert "Tool summary" not in fresh
    assert "not reporting unsupported numerical conclusions" in fresh
