"""Audit fix B5: a flagged citation on a zero-tool turn must not stand as the answer.

Annotate-and-attach (PART AG C1) keeps real tool-backed analysis visible when
one inline citation slips, and a tool turn with a grounded summary replaces
the reply outright.  A turn with no claimable tool payload has neither, so
before the fix the fabricated citation shipped verbatim with only a footer
under it.  Now the sentence that leans on the flagged citation is withheld;
the rest of the reply, the footer and the ``limited`` disposition stay.
Tool turns keep the pinned annotate-and-attach behaviour.
"""

from __future__ import annotations

import asyncio

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.reply_validation import validate_merged_reply
from app.services.agent_runtime.validation_summary import MergedGateState

_QUESTION = "Please explain briefly what you can tell me about this topic."
_WITHHELD = "[Sentence withheld: it cited a source that no tool retrieved this turn.]"


def _drive(monkeypatch, scripted: list, tool_result: dict | None = None) -> dict:
    state = {"i": 0}

    async def fake_llm(**_kwargs):
        item = scripted[min(state["i"], len(scripted) - 1)]
        state["i"] += 1
        if isinstance(item, str):
            return {"content": item, "stop_reason": "end_turn", "tool_calls": []}
        return {"content": "", "stop_reason": "tool_use", "tool_calls": item}

    async def fake_exec(tool_calls, *_args, **_kwargs):
        assert tool_result is not None, f"no tool call expected: {tool_calls}"
        return [{**call, "tool": call["name"], "result": tool_result} for call in tool_calls]

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", fake_exec)
    return asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{"role": "user", "content": _QUESTION}],
            tools=[{"name": "run_adql", "description": "fetch data", "input_schema": {}}],
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-citation",
        )
    )


def _body(reply: str) -> str:
    """The model-authored part of the reply, above the platform footer."""
    return reply.split("\n\n---\n\n", 1)[0]


@pytest.mark.parametrize(
    ("reply", "claim"),
    [
        (
            "Riess et al. (2022) measured the local expansion rate with Cepheids.",
            "measured the local expansion rate with Cepheids",
        ),
        (
            "The measurement is reported in 2099XYZ...999X and is robust.",
            "is robust",
        ),
        (
            "For background, see arXiv:1404.7159.",
            "For background",
        ),
    ],
    ids=["author_year", "fake_bibcode", "unretrieved_arxiv_id"],
)
def test_zero_tool_turn_withholds_the_sentence_that_cites(monkeypatch, reply, claim):
    result = _drive(monkeypatch, [reply])

    body = _body(result["reply"])
    assert claim not in result["reply"]
    assert body.strip() == _WITHHELD
    summary = result["validation_summary"]
    assert summary["response_disposition"] == "limited"
    assert summary["citation_gate"] == "limited"
    assert summary["blocked"] is False
    assert {"gate": "citation_methodology", "action": "annotated_limited", "reason": ""} in (
        summary["interventions"]
    )
    # The footer still names what was flagged and says it is not verified.
    assert "NOT verified" in result["reply"]
    assert "Unsupported citation note" in result["reply"]


def test_zero_tool_turn_keeps_the_sentences_that_do_not_cite(monkeypatch):
    result = _drive(monkeypatch, [
        "Dark energy is an open question. Riess et al. (2022) measured the local "
        "expansion rate with Cepheids. I can run a registered analysis if you like."
    ])

    assert _body(result["reply"]) == (
        f"Dark energy is an open question. {_WITHHELD} "
        "I can run a registered analysis if you like."
    )


def test_zero_tool_turn_withholds_only_the_citing_list_item_and_table_cell(monkeypatch):
    listed = _drive(monkeypatch, [
        "Notes:\n\n- The topic is broad.\n"
        "- The measurement is reported in 2099XYZ...999X and is robust.\n"
        "- Ask me to search the literature."
    ])
    assert _body(listed["reply"]) == (
        f"Notes:\n\n- The topic is broad.\n- {_WITHHELD}\n- Ask me to search the literature."
    )

    table = _drive(monkeypatch, [
        "| Source | Comment |\n|---|---|\n"
        "| Riess et al. (2022) | local value |\n| this platform | no tool ran |"
    ])
    body = _body(table["reply"])
    assert f"| {_WITHHELD} | local value |" in body
    assert "| this platform | no tool ran |" in body


def test_zero_tool_reply_without_a_citation_is_untouched(monkeypatch):
    reply = (
        "No tool ran this turn, so I have nothing measured to report. Ask me to "
        "search the literature and I will cite what the tool returns."
    )
    result = _drive(monkeypatch, [reply])

    assert result["reply"] == reply
    assert result["validation_summary"]["response_disposition"] == "full"


def test_tool_turn_keeps_annotate_and_attach(monkeypatch):
    """PART AG C1 stays: tool-backed prose is not erased for one citation slip."""
    tool_result = {
        "success": True,
        "rows": [{"target": "HD 12345", "parallax": 5.0}],
        "row_count": 1,
        "columns": ["target", "parallax"],
        "analysis_status": "COMPLETED",
        "data_origin": "archive",
    }
    reply = (
        "The archive query returned 1 row: the parallax of HD 12345 is 5.0 mas. "
        "Riess et al. (2022) measured the local expansion rate with Cepheids."
    )
    result = _drive(
        monkeypatch,
        [[{"id": "c1", "name": "run_adql", "input": {"query": "SELECT 1"}}], reply],
        tool_result=tool_result,
    )

    assert _body(result["reply"]) == reply
    assert _WITHHELD not in result["reply"]
    assert "NOT verified" in result["reply"]
    assert result["validation_summary"]["response_disposition"] == "limited"


def test_merged_reply_on_a_zero_tool_turn_withholds_the_citing_sentence():
    state = MergedGateState()
    merged = validate_merged_reply(
        "Catalog selection requires a clearly stated target.\n\n"
        "For background, see arXiv:1404.7159.",
        merged_tool_results=[],
        latest_research_user_text="",
        merged_research_workflow=False,
        state=state,
    )

    assert _body(merged) == (
        f"Catalog selection requires a clearly stated target.\n\n{_WITHHELD}"
    )
    assert "Limited answer: citation provenance gaps" in merged
    assert "NOT verified" in merged
    assert state.citation_gate == "limited"
    assert state.limited is True
    assert state.blocked is False
    assert state.interventions == [{
        "gate": "citation_methodology",
        "action": "annotated_limited",
        "reason": "merged_reply_citation_gap",
    }]


def test_platform_footer_items_are_not_redacted_on_a_second_pass():
    # The merged path re-checks a specialist reply that already carries the
    # platform footer; the footer must keep naming the flagged identifier.
    first = validate_merged_reply(
        "For background, see arXiv:1404.7159.",
        merged_tool_results=[],
        latest_research_user_text="",
        merged_research_workflow=False,
        state=MergedGateState(),
    )
    second = validate_merged_reply(
        first,
        merged_tool_results=[],
        latest_research_user_text="",
        merged_research_workflow=False,
        state=MergedGateState(),
    )

    assert "- invalid_arxiv_id: arXiv:1404.7159 (line 1)" in second
    assert second.count(_WITHHELD) == 1


def test_a_model_written_line_cannot_pose_as_a_platform_footer_item(monkeypatch):
    result = _drive(monkeypatch, [
        "⚠ Unsupported citation note: listing sources.\n\n"
        "- suspicious_author_year: Riess et al. (2022) settled the local "
        "expansion rate with Cepheids (line 1)"
    ])

    assert "settled the local expansion rate" not in result["reply"]
    assert _WITHHELD in _body(result["reply"])


def test_author_initials_do_not_split_the_citing_sentence():
    from app.services.agent_runtime.reply_validation import (
        _withhold_unverified_citation_sentences,
    )
    from app.services.claim_validator import CitationViolation

    reply = (
        "Dark energy is an open question. This was shown by A. G. Riess et al. "
        "(2022) and by A. G. Adame in JCAP 02 (2025) 021. Ask me to search."
    )
    scrubbed, withheld = _withhold_unverified_citation_sentences(
        reply,
        [CitationViolation(
            kind="suspicious_author_year",
            match_text="Riess et al. (2022)",
            line_number=1,
        )],
    )

    assert withheld == 1
    assert scrubbed == f"Dark energy is an open question. {_WITHHELD} Ask me to search."


_HONEST_DISCLAIMERS = [
    "I cannot verify 2099XYZ...999X: that bibcode is not in the literature pool, "
    "so I will not restate its value.",
    "The bibcode 2099XYZ...999X is fabricated.",
    "2099XYZ...999X was not found in the literature pool.",
    "I found no record of 2099XYZ...999X.",
    "Riess et al. (2022) is a paper I have not retrieved this turn.",
    "Please run a literature search for Riess et al. (2022) first.",
]


@pytest.mark.parametrize("reply", _HONEST_DISCLAIMERS)
def test_a_sentence_that_only_disclaims_the_source_stays_visible(monkeypatch, reply):
    result = _drive(monkeypatch, [reply])

    assert _body(result["reply"]) == reply
    assert _WITHHELD not in result["reply"]
    # The turn is still marked limited and the footer still names the item.
    assert result["validation_summary"]["response_disposition"] == "limited"
    assert "NOT verified" in result["reply"]


@pytest.mark.parametrize(
    "reply",
    [
        "Riess et al. (2022) measured the local rate, which I cannot verify here.",
        "I cannot overstate how firmly Riess et al. (2022) established the high value.",
        "It is not in the least doubtful that Riess et al. (2022) settled the matter.",
        "As is not in the least doubtful, the local rate is high, see Riess et al. (2022).",
        "The high local value was established by Riess et al. (2022), not in dispute.",
    ],
    ids=[
        "hedge_after_attribution", "first_person_without_verification_verb",
        "status_cue_with_attribution", "status_cue_with_see", "passive_attribution",
    ],
)
def test_a_hedge_does_not_rescue_a_sentence_that_uses_the_source(reply):
    from app.services.agent_runtime.reply_validation import (
        _withhold_unverified_citation_sentences,
    )
    from app.services.claim_validator import CitationViolation

    scrubbed, withheld = _withhold_unverified_citation_sentences(
        reply,
        [CitationViolation(
            kind="suspicious_author_year",
            match_text="Riess et al. (2022)",
            line_number=1,
        )],
    )

    assert withheld == 1
    assert scrubbed == _WITHHELD
