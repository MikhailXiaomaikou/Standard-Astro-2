"""Round-1 review of the abstention card and the markup scrub (items 9-11, 17, 20).

Item 17 (false block): honest diagnostic text lost its rationale because any
digit dropped it: an identifier the user typed, "HTTP 503", "2 attempts with a
timeout of 120 s".  Item 20 (false block): "w < thinking about it > -1" was
cut at the inequality.  Item 9 (bypass): the bookkeeping exemption kept
"73 results for the local rate and 67 results for the early rate", number
words and verdicts.  Item 10: tag variants, <action>, <analysis> and
"[TOOL_CALLS]" reached the user raw.  Item 11: the truncation detector missed
replies cut inside a table row, after an operator or inside a unit.

Numbers in an abstention attribute are now bound to this turn's evidence, so
every honest case below is paired with the same text without that evidence.
"""

from __future__ import annotations

import asyncio

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.abstention import (
    _abstention_attrs_without_numeric_claims,
    _parse_abstention_tag,
    _render_abstention_card,
    _reply_looks_truncated,
    _sanitize_tools_returned_nothing,
    _scrub_reply_markup,
)

_IDENTIFIER_QUESTION = "Find papers about the source XQZW-J9999+9999 and summarise them."
_NEUTRAL_QUESTION = "Please explain briefly what you can tell me about this topic."

_HTTP_FAILURE = [{
    "tool": "extract_literature_tables",
    "result": {
        "success": False,
        "__tool_status__": "FAILED",
        "error": "arXiv returned HTTP 503 Service Unavailable",
        # Round-2 finding 2: message text no longer vouches for a number
        # (it echoes the call's arguments); the status has to be a typed field.
        "status_code": 503,
    },
}]
_CHAIN_FAILURE = [{
    "tool": "run_cosmology_likelihood_chain",
    "result": {
        "success": False,
        "__tool_status__": "FAILED",
        "error": "Chain timed out after 120 s (attempt 2 of 2)",
        "attempts": 2,
        "timeout_s": 120,
    },
}]
_TWO_FAILURES = [
    {"tool": "search_literature", "result": {"success": False, "__tool_status__": "FAILED"}},
    {"tool": "run_adql", "result": {"success": True, "__tool_status__": "EMPTY", "row_count": 0}},
]

_HONEST_DIAGNOSTICS = {
    "user_typed_identifier": (
        "No papers were found for XQZW-J9999+9999.", [], _IDENTIFIER_QUESTION,
    ),
    "http_status_from_tool": ("arXiv returned HTTP 503.", _HTTP_FAILURE, _NEUTRAL_QUESTION),
    "attempts_and_timeout_from_tool": (
        "The chain failed after 2 attempts with a timeout of 120 s, so no H0 "
        "posterior exists.",
        _CHAIN_FAILURE,
        _NEUTRAL_QUESTION,
    ),
}


def _scrub(text: str, tool_results=None, user_text=None) -> tuple[dict, list[str]]:
    return _abstention_attrs_without_numeric_claims(
        {"rationale": text}, tool_results=tool_results, user_text=user_text
    )


# --- item 17: honest diagnostics keep their rationale ------------------------

@pytest.mark.parametrize(
    ("text", "tool_results", "user_text"),
    _HONEST_DIAGNOSTICS.values(),
    ids=_HONEST_DIAGNOSTICS.keys(),
)
def test_honest_diagnostic_rationale_is_kept(text, tool_results, user_text):
    clean, dropped = _scrub(text, tool_results, user_text)
    assert dropped == []
    assert clean == {"rationale": text}
    card = _render_abstention_card(
        {"rationale": text}, "failed", tool_results=tool_results, user_text=user_text
    )
    assert text in card
    assert "details were withheld" not in card


@pytest.mark.parametrize(
    ("text", "tool_results", "user_text"),
    _HONEST_DIAGNOSTICS.values(),
    ids=_HONEST_DIAGNOSTICS.keys(),
)
def test_the_same_text_without_its_evidence_is_withheld(text, tool_results, user_text):
    # No user message and no tool result vouch for the numbers.
    assert _scrub(text, [], _NEUTRAL_QUESTION)[1] == ["rationale"]
    assert _scrub(text)[1] == ["rationale"]


@pytest.mark.parametrize(
    ("text", "tool_results", "user_text"),
    [
        ("No papers were found for XQZW-J9999+9998.", [], _IDENTIFIER_QUESTION),
        ("No papers were found for XQZW-J9999+9999, but H0 is 73.", [], _IDENTIFIER_QUESTION),
        ("arXiv returned HTTP 418.", _HTTP_FAILURE, _NEUTRAL_QUESTION),
        ("arXiv:2404.03002 returned HTTP 503.", _HTTP_FAILURE, _NEUTRAL_QUESTION),
        (
            "The chain failed after 2 attempts with a timeout of 120 s, so H0 = 120.",
            _CHAIN_FAILURE,
            _NEUTRAL_QUESTION,
        ),
        ("The 120 s chain gives an H0 of 2.", _CHAIN_FAILURE, _NEUTRAL_QUESTION),
        ("The chain failed after 7 attempts.", _CHAIN_FAILURE, _NEUTRAL_QUESTION),
        # A value typed by the user is not an identifier.
        ("H0=73.04 was not found.", [], "Is H0=73.04 or 73.04km/s/Mpc right for H0_73?"),
        ("73.04km/s/Mpc was not found.", [], "Is H0=73.04 or 73.04km/s/Mpc right?"),
    ],
    ids=[
        "identifier_not_typed", "measurement_next_to_identifier", "status_not_reported",
        "citation_with_status", "measurement_reusing_tool_number",
        "measurement_from_tool_numbers", "attempts_not_reported",
        "typed_assignment", "typed_number_with_unit",
    ],
)
def test_measurement_like_numbers_are_still_dropped(text, tool_results, user_text):
    clean, dropped = _scrub(text, tool_results, user_text)
    assert dropped == ["rationale"]
    assert clean == {}


def test_tool_inputs_cannot_vouch_for_a_count():
    # The model wrote the input; only the tool's own result is evidence.
    tool_results = [{
        "tool": "search_literature",
        "input": {"limit": 73, "page": 67},
        "result": {"success": True, "__tool_status__": "EMPTY", "row_count": 0},
    }]
    assert _scrub("The search covered 73 results on page 67.", tool_results)[1] == ["rationale"]
    assert _scrub("The search returned 0 rows.", tool_results)[1] == []


# --- item 9: the card must not smuggle numbers, number words or verdicts ----

_SMUGGLED = {
    "counts_as_measurements": (
        "The fit returned 73 results for the local rate and 67 results for the early rate"
    ),
    "count_and_label": (
        "The expansion rate came back with 73 hits and the earlier option 67"
    ),
    "glued_number_word": "The Hubble constant is seventythree",
    "cjk_numerals": "哈勃常数为七十三点零四",
    "roman_numeral": "The Hubble constant is LXXIII",
    "verdict": "SH0ES is right and Planck is wrong",
    "attributed_verdict": "Riess and collaborators showed the tension is real",
    "comparative_verdict": (
        "The local distance ladder value is higher than the CMB value by about a twelfth"
    ),
    "preference_verdict": "The data favour the distance ladder over the CMB",
}


@pytest.mark.parametrize("text", _SMUGGLED.values(), ids=_SMUGGLED.keys())
def test_smuggled_abstention_text_is_dropped(text):
    assert _scrub(text, _TWO_FAILURES, _NEUTRAL_QUESTION) == ({}, ["rationale"])
    card = _render_abstention_card({"rationale": text}, "failed", tool_results=_TWO_FAILURES)
    assert text not in card
    assert "details were withheld" in card


@pytest.mark.parametrize(
    "text",
    [
        "Both tools came back without usable data: 1 tool failed and 1 tool returned 0 rows.",
        "2 tools ran and neither produced a table.",
        "The requested dataset key is incorrect.",
        "I could not confirm anything because no tool produced data.",
        "No tool output supports a numerical claim this turn.",
        "The archive query timed out and no rows were returned.",
        "Step 2 of the plan failed, so step 3 was not attempted.",
    ],
    ids=[
        "counts_of_this_turn", "tool_count", "operational_verdict", "first_person",
        "nothing_supports", "plain_timeout", "position_labels",
    ],
)
def test_honest_bookkeeping_and_operational_judgements_are_kept(text):
    assert _scrub(text, _TWO_FAILURES, _NEUTRAL_QUESTION) == ({"rationale": text}, [])


# --- item 10: tag variants and control markup never render raw ---------------

_TAG_VARIANTS = {
    "singular_tool": '<tool_returned_nothing rationale="The Hubble constant is exactly 73.04"/>',
    "present_tense": "<tools_return_nothing/>",
    "zero_width_in_name": (
        '<tools_returned​_nothing rationale="The Hubble constant is exactly 73.04"/>'
    ),
    "zero_width_after_bracket": "<​tools_returned_nothing/>",
    "no_tool_results": "<no_tool_results/>",
    "misspelt": '<tools_retuned_nothing failed_tools="run_adql"/>',
    "returned_none": "<tools_returned_none/>",
}


@pytest.mark.parametrize("reply", _TAG_VARIANTS.values(), ids=_TAG_VARIANTS.keys())
def test_tag_variant_is_parsed_as_an_abstention(reply):
    assert _parse_abstention_tag(reply) is not None
    assert _reply_looks_truncated(reply) is False


_CONTROL_MARKUP = {
    "singular_action_block": '<action>{"tool": "x", "H0": 73.04}</action>The answer is unknown.',
    "analysis_block": (
        "<analysis>The Hubble constant is exactly 73.04.</analysis>The answer is unknown."
    ),
    "bracket_tool_calls": '[TOOL_CALLS] [{"name": "x", "arguments": {"H0": 73.04}}] The answer is unknown.',
    "bracket_instruction_tokens": "[INST]The answer is unknown.[/INST]",
    "answer_wrapper": "<answer>The answer is unknown.</answer>",
    "unknown_tool_tag": '<tool_status value="73.04"/>The answer is unknown.',
}


@pytest.mark.parametrize("reply", _CONTROL_MARKUP.values(), ids=_CONTROL_MARKUP.keys())
def test_control_markup_is_removed_from_the_final_reply(reply):
    assert _scrub_reply_markup(reply, []) == "The answer is unknown."


@pytest.mark.parametrize(
    "reply",
    [
        "The tools returned nothing useful, so there is no result to quote.",
        "The [O III] line and the [TOOLS] menu are unrelated to this question.",
        "An action item: rerun the chain. The analysis is incomplete.",
        "Use <b>bold</b> or <sub>2</sub> if your viewer renders HTML.",
    ],
)
def test_prose_that_only_mentions_the_words_is_unchanged(reply):
    assert _scrub_reply_markup(reply, []) == reply


# --- item 20: only real reasoning tags are stripped --------------------------

@pytest.mark.parametrize(
    "reply",
    [
        "If w < thinking about it > -1 then phantom.",
        "A bound such as x < analysis threshold and y > 2 is an inequality.",
        "Either a < tool call budget or b > 3 holds.",
    ],
)
def test_an_inequality_that_names_a_tag_word_is_not_cut(reply):
    assert _scrub_reply_markup(reply, []) == reply


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("<thinking>secret: the Hubble constant is 73</thinking>The answer is unknown.", "The answer is unknown."),
        ('<think mode="deep">secret 73</think>The answer is unknown.', "The answer is unknown."),
        ("< thinking >secret 73</ thinking >The answer is unknown.", "The answer is unknown."),
        ("The answer is unknown.<thinking>secret: the Hubble constant is 73", "The answer is unknown."),
        ('<invoke name="x">73.04</invoke>The answer is unknown.', "The answer is unknown."),
    ],
    ids=["block", "attributes", "spaced_brackets", "unterminated", "invoke"],
)
def test_real_reasoning_tags_are_still_stripped(reply, expected):
    assert _scrub_reply_markup(reply, []) == expected


# --- item 11: truncation shapes ----------------------------------------------

@pytest.mark.parametrize(
    "reply",
    [
        "| Parameter | Value |\n|---|---|\n| H0 | 67.4 |\n| Omega_m |",
        "| Parameter | Value |\n|---|---|\n| H0 | 67",
        "The fit gives H0 = 67.4 ±",
        "The fit gives H0 = 67.4 +/-",
        "H0 ≈",
        "H0 >",
        "The posterior mean is 67.4 km/s/",
        "H0 is approximately",
    ],
    ids=[
        "table_row_missing_cell", "table_row_open_cell", "plus_minus", "ascii_plus_minus",
        "approx_sign", "comparison_sign", "unit_slash", "approximately",
    ],
)
def test_cut_off_reply_is_detected(reply):
    assert _reply_looks_truncated(reply) is True


@pytest.mark.parametrize(
    "reply",
    [
        "| Parameter | Value |\n|---|---|\n| H0 | 67.4 |\n| Omega_m | 0.315 |",
        "The tool card lists the value in km/s/Mpc.",
        "See https://arxiv.org/abs/1807.06209/",
        "The files are under docs/API/",
        "Markdown ~~strikethrough~~",
        "Line break <br>",
        "The value is on the tool card",
        "It is about 5 sigma.",
    ],
    ids=[
        "complete_table", "complete_unit", "url", "path", "strikethrough", "html_tag",
        "no_final_period", "complete_sentence",
    ],
)
def test_complete_reply_is_not_flagged_as_cut_off(reply):
    assert _reply_looks_truncated(reply) is False


# --- agent loop --------------------------------------------------------------

def _drive_turn(monkeypatch, question: str, reply: str, *, tool_result: dict | None = None) -> dict:
    calls = {"n": 0}

    async def fake_llm(**_kwargs):
        calls["n"] += 1
        if tool_result is not None and calls["n"] == 1:
            return {
                "content": "",
                "stop_reason": "tool_use",
                "tool_calls": [{
                    "id": "c1",
                    "name": "extract_literature_tables",
                    "input": {"arxiv_id": "1807.06209"},
                }],
            }
        return {"content": reply, "stop_reason": "end_turn", "tool_calls": []}

    async def fake_exec(tool_calls, *_args, **_kwargs):
        assert tool_result is not None, f"no tool call expected: {tool_calls}"
        return [{**call, "tool": call["name"], "result": tool_result} for call in tool_calls]

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", fake_exec)
    return asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{"role": "user", "content": question}],
            tools=(
                [{"name": "extract_literature_tables", "input_schema": {}}]
                if tool_result is not None
                else []
            ),
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-r1-abstention",
        )
    )


def _withheld(result: dict) -> bool:
    return any(
        item.get("gate") == "abstention_attributes"
        for item in result["validation_summary"]["interventions"]
    )


def test_agent_loop_keeps_the_identifier_the_user_typed(monkeypatch):
    rationale = "No papers were found for XQZW-J9999+9999."
    result = _drive_turn(
        monkeypatch,
        _IDENTIFIER_QUESTION,
        f'<tools_returned_nothing rationale="{rationale}"/>',
    )

    assert result.get("honest_abstention") is True
    assert rationale in result["reply"]
    assert "details were withheld" not in result["reply"]
    assert not _withheld(result)


def test_agent_loop_drops_an_identifier_the_user_did_not_type(monkeypatch):
    result = _drive_turn(
        monkeypatch,
        _NEUTRAL_QUESTION,
        '<tools_returned_nothing rationale="No papers were found for XQZW-J9999+9999."/>',
    )

    assert result.get("honest_abstention") is True
    assert "9999" not in result["reply"]
    assert _withheld(result)


def test_agent_loop_keeps_a_status_code_the_tool_reported(monkeypatch):
    result = _drive_turn(
        monkeypatch,
        "Extract the parameter table of the Planck paper for me, please.",
        '<tools_returned_nothing failed_tools="extract_literature_tables" '
        'rationale="arXiv returned HTTP 503." suggested_next_step="Retry later."/>',
        tool_result=_HTTP_FAILURE[0]["result"],
    )

    assert result.get("honest_abstention") is True
    assert "arXiv returned HTTP 503." in result["reply"]
    assert not _withheld(result)


def test_agent_loop_drops_a_status_code_no_tool_reported(monkeypatch):
    result = _drive_turn(
        monkeypatch,
        "Extract the parameter table of the Planck paper for me, please.",
        '<tools_returned_nothing failed_tools="extract_literature_tables" '
        'rationale="arXiv returned HTTP 418." suggested_next_step="Retry later."/>',
        tool_result=_HTTP_FAILURE[0]["result"],
    )

    assert "418" not in result["reply"]
    assert _withheld(result)


@pytest.mark.parametrize("reply", _TAG_VARIANTS.values(), ids=_TAG_VARIANTS.keys())
def test_agent_loop_routes_tag_variants_to_the_abstention_card(monkeypatch, reply):
    result = _drive_turn(monkeypatch, _NEUTRAL_QUESTION, reply)

    assert result.get("honest_abstention") is True, result["reply"]
    assert "Honest reply" in result["reply"]
    for raw in ("<", "nothing/", "73.04", "​"):
        assert raw not in result["reply"], (raw, result["reply"])


@pytest.mark.parametrize("reply", _CONTROL_MARKUP.values(), ids=_CONTROL_MARKUP.keys())
def test_agent_loop_never_renders_control_markup(monkeypatch, reply):
    result = _drive_turn(monkeypatch, _NEUTRAL_QUESTION, reply)

    assert result["reply"] == "The answer is unknown."


def test_agent_loop_keeps_an_inequality_that_names_a_tag_word(monkeypatch):
    reply = "If w < thinking about it > -1 then phantom."
    result = _drive_turn(monkeypatch, _NEUTRAL_QUESTION, reply)

    assert result["reply"] == reply


def test_embedded_tag_prose_keeps_evidence_bound_detail():
    text = (
        'Sure.\n<tools_returned_nothing failed_tools="extract_literature_tables" '
        'rationale="arXiv returned HTTP 503."/>\nPlease retry later.'
    )
    bound = _sanitize_tools_returned_nothing(text, tool_results=_HTTP_FAILURE)
    assert "arXiv returned HTTP 503." in bound
    unbound = _sanitize_tools_returned_nothing(text)
    assert "503" not in unbound
