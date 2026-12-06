"""Audit fix B7: a draft blocked by a non-numeric gate is shown redacted.

The numeric gate already shows its blocked draft with every unsupported number
labelled.  The narrative, citation and literature gates attached the draft
verbatim, so a fabricated value written next to the flagged phrase reached the
user under the block banner.  Every such draft is now redacted against the
turn's own tool results; a number a tool produced this turn stays readable.
"""

from __future__ import annotations

import asyncio
import re

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.reply_validation import validate_merged_reply
from app.services.agent_runtime.validation_summary import MergedGateState

_QUESTION = "Please explain briefly what you can tell me about this topic."
_DRAFT_TITLE = "## AI's draft response (provenance check failed — see above)"
_LABEL_RE = re.compile(r"\[unverified: [^\]]*\]")

_ADQL_ROW = {
    "success": True,
    "row_count": 1,
    "data": {"source_id": [2133061988321336576], "radial_velocity": [-12.82]},
}
_FAILED_FETCH = {
    "success": False,
    "__tool_status__": "FAILED",
    "error": "upstream archive timeout",
    "row_count": 0,
}
_LITERATURE_HIT = {
    "success": True,
    "results": [{"bibcode": "2024A&A...678A.123S", "title": "DESI BAO", "year": 2024}],
}
_NARRATIVE_DRAFT = (
    "The catalogue row gives a radial velocity of -12.82 km/s.\n\n"
    "delta Cephei has been monitored for over 200 years since John Goodricke's "
    "discovery in 1784. Its pulsation period is 5.366 days and the period "
    "change is 3.7e-8 day/day."
)


def _drive(monkeypatch, scripted: list, tool_result: dict, tool: str = "run_adql") -> dict:
    state = {"i": 0}

    async def fake_llm(**_kwargs):
        item = scripted[min(state["i"], len(scripted) - 1)]
        state["i"] += 1
        if isinstance(item, str):
            return {"content": item, "stop_reason": "end_turn", "tool_calls": []}
        return {"content": "", "stop_reason": "tool_use", "tool_calls": item}

    async def fake_exec(tool_calls, *_args, **_kwargs):
        return [{**call, "tool": call["name"], "result": tool_result} for call in tool_calls]

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", fake_exec)
    return asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{"role": "user", "content": _QUESTION}],
            tools=[{"name": tool, "description": "fetch data", "input_schema": {}}],
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-draft-redaction",
        )
    )


def _call(tool: str = "run_adql") -> list[dict]:
    return [{"id": "call-1", "name": tool, "input": {"query": "SELECT 1"}}]


def _shown_draft(reply: str) -> str:
    assert _DRAFT_TITLE in reply
    return reply.split(_DRAFT_TITLE, 1)[1]


def _outside_labels(draft: str) -> str:
    """The draft with every ``[unverified: …]`` label removed."""
    return _LABEL_RE.sub("", draft)


def _interventions(result: dict) -> set[tuple[str, str, str]]:
    return {
        (item.get("gate"), item.get("action"), item.get("reason") or "")
        for item in result["validation_summary"]["interventions"]
    }


def test_narrative_block_redacts_unsupported_numbers_and_keeps_tool_numbers(monkeypatch):
    result = _drive(monkeypatch, [_call(), _NARRATIVE_DRAFT], _ADQL_ROW)

    assert ("unsupported_narrative", "blocked", "no_summary") in _interventions(result)
    draft = _shown_draft(result["reply"])
    outside = _outside_labels(draft)
    for fabricated in ("5.366", "3.7e-8", "3.7e-08", "1784"):
        assert fabricated not in outside, fabricated
    assert "[unverified: 5.366]" in draft
    # The value the tool returned this turn is still shown as written.
    assert "radial velocity of -12.82 km/s" in draft
    assert "[unverified: -12.82" not in draft


def test_unclassified_literature_block_redacts_unsupported_numbers(monkeypatch):
    draft_text = (
        "Based on 2024A&A...678A.123S, the BAO measurement prefers a sound "
        "horizon of 147.09 Mpc from 12 redshift bins."
    )
    result = _drive(
        monkeypatch, [_call("search_literature"), draft_text], _LITERATURE_HIT,
        tool="search_literature",
    )

    assert ("unclassified_literature", "blocked", "") in _interventions(result)
    draft = _shown_draft(result["reply"])
    assert "147.09" not in _outside_labels(draft)
    assert "[unverified: 147.09]" in draft
    # The identifier the gate complains about stays locatable.
    assert "2024A&A...678A.123S" in draft


@pytest.mark.parametrize(
    ("rewrite", "reason", "fabricated", "label"),
    [
        (
            "No tool returned data this turn. delta Cephei has been monitored for "
            "over 200 years since John Goodricke's discovery in 1784, with a "
            "period of 5.366 days.",
            "rewrite_narrative",
            "5.366",
            "[unverified: 5.366]",
        ),
        (
            "No tool returned data this turn. The value 73.04 was reported in "
            "2099XYZ...999X and by Riess et al. (2022).",
            "rewrite_citation",
            "73.04",
            "[unverified: 73.04]",
        ),
    ],
    ids=["rewrite_narrative", "rewrite_citation"],
)
def test_blocked_zero_data_rewrite_is_redacted(monkeypatch, rewrite, reason, fabricated, label):
    first_draft = "The fit gives H0 = 73.04 ± 1.04 km/s/Mpc."
    result = _drive(monkeypatch, [_call(), first_draft, rewrite], _FAILED_FETCH)

    assert ("zero_data", "blocked", reason) in _interventions(result)
    draft = _shown_draft(result["reply"])
    assert fabricated not in _outside_labels(draft)
    assert label in draft


def test_merged_narrative_block_redacts_against_the_merged_tool_results():
    state = MergedGateState()
    reply = validate_merged_reply(
        _NARRATIVE_DRAFT,
        merged_tool_results=[{"tool": "run_adql", "result": _ADQL_ROW}],
        latest_research_user_text=_QUESTION,
        merged_research_workflow=False,
        state=state,
    )

    assert state.blocked is True
    draft = _shown_draft(reply)
    assert "5.366" not in _outside_labels(draft)
    assert "radial velocity of -12.82 km/s" in draft


def test_merged_block_without_tool_data_redacts_every_number():
    state = MergedGateState()
    reply = validate_merged_reply(
        _NARRATIVE_DRAFT,
        merged_tool_results=[],
        latest_research_user_text=_QUESTION,
        merged_research_workflow=False,
        state=state,
    )

    assert state.blocked is True
    draft = _shown_draft(reply)
    outside = _outside_labels(draft)
    for number in ("12.82", "5.366", "1784"):
        assert number not in outside, number
