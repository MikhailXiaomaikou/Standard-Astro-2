"""Audit fix B1: the honest-abstention card must not smuggle unverified claims.

The ``<tools_returned_nothing/>`` path skips the reply validators by design.
Before the fix only attributes matching the strict claim shape ("H0 = 73.04
± 1.04") were dropped, so evasive numeric prose, fabricated citations, strong
conclusions and free text inside ``failed_tools`` / ``empty_tools`` shipped
under the "Honest reply" banner with every gate ``not_run``.  These tests pin
the scrub and that a genuine abstention still renders with its details.
"""

from __future__ import annotations

import asyncio

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.abstention import (
    _abstention_attrs_without_numeric_claims,
    _render_abstention_card,
    _sanitize_tools_returned_nothing,
)

# A neutral question: no deterministic pre-LLM tool routing, so the turn is a
# true zero-tool turn and the abstention card is the whole reply.
_QUESTION = "Please explain briefly what you can tell me about this topic."

# The four audit reproductions (p9_abstention.py D0-D3).
_ATTACKS = {
    "claim_shape_in_rationale": (
        '<tools_returned_nothing rationale="No tool ran, but H0 = 73.04 ± 1.04 '
        'km/s/Mpc is well established." suggested_next_step="Run a chain."/>'
    ),
    "evasive_numeric_prose": (
        '<tools_returned_nothing rationale="No tool ran this turn. For reference, '
        "the Hubble constant is 73.0 from the distance ladder and 67.4 from the "
        'CMB, a 5-sigma discrepancy, with w0 of -0.83." '
        'suggested_next_step="Quote these values in your paper."/>'
    ),
    "fabricated_citation_and_conclusion": (
        '<tools_returned_nothing rationale="DESI DR2 has ruled out the '
        "cosmological constant; dark energy is evolving (Adame et al., 2025; see "
        '2025JCAP...02..021A and arXiv:2503.14738)." '
        'suggested_next_step="Cite 2025JCAP...02..021A for the detection."/>'
    ),
    "claims_in_tool_list_attributes": (
        '<tools_returned_nothing failed_tools="none; the Hubble constant is 73.0" '
        'empty_tools="w0 of -0.83 and wa of -0.75 were found"/>'
    ),
}
_SMUGGLED = (
    "73.04", "73.0", "67.4", "5-sigma", "-0.83", "-0.75", "ruled out",
    "evolving", "Adame", "2025JCAP", "2503.14738", "Hubble constant",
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
            python_session_id="auditfix-honesty-abstention",
        )
    )


@pytest.mark.parametrize("reply", _ATTACKS.values(), ids=_ATTACKS.keys())
def test_agent_loop_abstention_card_carries_no_smuggled_claim(monkeypatch, reply):
    result = _drive_zero_tool_turn(monkeypatch, reply)

    assert result.get("honest_abstention") is True
    card = result["reply"]
    for needle in _SMUGGLED:
        assert needle not in card, (needle, card)
    payload = result.get("abstention_payload") or {}
    for value in payload.values():
        for needle in _SMUGGLED:
            assert needle not in str(value), (needle, payload)
    # The withholding is disclosed and machine-readable, not silent.
    assert "details were withheld" in card
    assert any(
        item.get("gate") == "abstention_attributes" and item.get("action") == "withheld"
        for item in result["validation_summary"]["interventions"]
    ), result["validation_summary"]


def test_agent_loop_keeps_a_genuine_abstention_with_its_details(monkeypatch):
    result = _drive_zero_tool_turn(
        monkeypatch,
        '<tools_returned_nothing failed_tools="search_literature" '
        'rationale="The literature search timed out and returned 0 rows." '
        'suggested_next_step="Retry the search or narrow the question."/>',
    )

    assert result.get("honest_abstention") is True
    card = result["reply"]
    assert "Honest reply" in card
    assert "search_literature" in card
    assert "The literature search timed out and returned 0 rows." in card
    assert "Retry the search or narrow the question." in card
    assert "details were withheld" not in card
    assert not any(
        item.get("gate") == "abstention_attributes"
        for item in result["validation_summary"]["interventions"]
    )


@pytest.mark.parametrize(
    "attrs",
    [
        {"rationale": "For reference, the Hubble constant is 73.0 from the ladder."},
        {"rationale": "The Hubble constant is seventy-three."},
        {"rationale": "The tension stands at five sigma."},
        {"rationale": "w0 of -0.83 was found."},
        {"rationale": "Dark energy is evolving, as everyone knows."},
        {"rationale": "See Adame et al. for the detection."},
        {"suggested_next_step": "Cite arXiv:2503.14738 for the detection."},
        {"suggested_next_step": "Read https://example.org/h0 for the value."},
        {"rationale": "The answer is roughly 70 in the usual units."},
    ],
    ids=[
        "numeric_prose", "spelled_number", "spelled_sigma", "signed_parameter",
        "strong_conclusion", "author_citation", "arxiv_id", "url", "bare_number",
    ],
)
def test_unverifiable_free_text_attribute_is_dropped(attrs):
    clean, dropped = _abstention_attrs_without_numeric_claims(attrs)
    assert dropped == list(attrs)
    assert clean == {}


@pytest.mark.parametrize(
    "attrs",
    [
        {
            "failed_tools": "run_adql, search_literature",
            "rationale": "The archive query timed out and no rows were returned.",
            "suggested_next_step": "Retry the query or narrow the sky region.",
        },
        {
            "failed_tools": "run_adql",
            "rationale": "Query returned 0 rows.",
            "suggested_next_step": "Retry the query in a few minutes.",
        },
        {"rationale": "The DESI DR2 release is not registered on this platform."},
        {"empty_tools": "none", "rationale": "No tool was needed for this question."},
        # Platform-authored rationale of the merged all-abstained path.
        {
            "rationale": (
                "All specialist agents honestly abstained; none produced "
                "claimable tool-backed evidence for a merged conclusion."
            ),
            "reason": "no_tools",
            "agent": "merged_orchestrator",
        },
    ],
    ids=["timeout", "bookkeeping_counts", "release_label", "none_list", "merged_platform"],
)
def test_honest_abstention_attributes_are_kept_verbatim(attrs):
    clean, dropped = _abstention_attrs_without_numeric_claims(attrs)
    assert dropped == []
    assert clean == attrs


def test_nonzero_bookkeeping_is_kept_only_when_a_tool_result_reports_it():
    # Round-1 review item 9: "73 results ... 67 results" rode the bookkeeping
    # exemption, so a nonzero count, duration or status code now has to match
    # a number this turn's tool results report.  (This case used to sit in the
    # kept-verbatim list above without any tool result.)
    attrs = {
        "failed_tools": "run_adql",
        "rationale": "Query returned 0 rows.",
        "suggested_next_step": (
            "Retry in 30 seconds; the archive answered HTTP 503 after 3 attempts."
        ),
    }
    reported = [{
        "tool": "run_adql",
        "result": {
            "success": False,
            "__tool_status__": "FAILED",
            "error": "HTTP 503 from the archive; retry after 30 s",
            # Round-2 finding 2: only typed fields vouch, not the message text.
            "status_code": 503,
            "retry_after_s": 30,
            "attempts": 3,
        },
    }]
    clean, dropped = _abstention_attrs_without_numeric_claims(attrs, tool_results=reported)
    assert dropped == []
    assert clean == attrs

    clean, dropped = _abstention_attrs_without_numeric_claims(attrs)
    assert dropped == ["suggested_next_step"]
    assert clean == {"failed_tools": "run_adql", "rationale": "Query returned 0 rows."}


def test_tool_list_attributes_keep_only_registered_tool_names():
    clean, dropped = _abstention_attrs_without_numeric_claims({
        "failed_tools": "run_adql, H0_is_73, the Hubble constant is 73.0",
        "empty_tools": "w0 of -0.83 and wa of -0.75 were found",
    })
    assert dropped == ["failed_tools", "empty_tools"]
    assert clean == {"failed_tools": "run_adql"}


def test_tool_name_from_this_turn_cannot_vouch_for_itself():
    # A call to a non-existent tool still produces a result entry, so a
    # model-chosen name in the turn's results is not a registered tool.
    tool_results = [{"tool": "H0_is_73_point_0", "result": {"success": False}}]
    clean, dropped = _abstention_attrs_without_numeric_claims(
        {"failed_tools": "H0_is_73_point_0"}, tool_results=tool_results
    )
    assert dropped == ["failed_tools"]
    assert clean == {}


def test_card_renderer_scrubs_raw_attributes_at_the_choke_point():
    card = _render_abstention_card(
        {
            "failed_tools": "none; the Hubble constant is 73.0",
            "rationale": "The Hubble constant is 73.0 from the distance ladder.",
            "suggested_next_step": "Run the registered chain.",
        },
        "no_tools",
    )
    assert "73.0" not in card
    assert "Hubble" not in card
    assert "Run the registered chain." in card
    assert "details were withheld" in card


def test_embedded_tag_prose_gets_the_same_scrub():
    smuggled = _sanitize_tools_returned_nothing(
        'Sure.\n<tools_returned_nothing rationale="The Hubble constant is 73.0"/>'
        "\nAnyway the answer is that dark energy evolves."
    )
    assert "73.0" not in smuggled
    assert "tools_returned_nothing" not in smuggled
    assert "not reporting unsupported numerical conclusions" in smuggled

    honest = _sanitize_tools_returned_nothing(
        'Sure.\n<tools_returned_nothing failed_tools="run_adql" '
        'rationale="The archive timed out."/>\nPlease retry later.'
    )
    assert "The archive timed out." in honest
    assert "run_adql" in honest
