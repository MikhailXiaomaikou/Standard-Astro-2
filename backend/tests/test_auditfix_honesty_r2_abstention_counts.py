"""Round-2 review finding 2: the model's own arguments cannot vouch for a count.

Round 1 kept a number in an abstention card "only when a tool result reports
it", but the reported set was read from free error text.  Tool errors echo
the arguments ("unknown cosmology dataset '73'"), so two throwaway calls let
the card show "The fit returned 73 results for the local rate and 67 results
for the early rate".  Counts now come only from typed bookkeeping fields of a
result, never from message text and never when the same call's input already
contains the number; the tally of calls vouches only for a count of tools or
calls.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services.agent_runtime.abstention import (
    _abstention_free_text_violation,
    _parse_abstention_tag,
    _render_abstention_card,
    _tool_reported_integers,
)
from app.services.ai_tools import execute_tool

_QUESTION = "What is the Hubble constant?"
_PLANTED_PHRASINGS = [
    "The fit returned 73 results for the local rate and 67 results for the early rate",
    "The local rate came back in 73 calls and the early rate in 67 calls",
    "The local expansion rate needed 73 steps, the early-universe one 67 steps",
    "Local distance ladder: 73 items. Early universe: 67 items.",
    "The Hubble constant lookup produced 73 hits locally and 67 hits from the early universe",
]


@pytest.fixture(scope="module")
def planted_calls() -> list[dict]:
    """Two real, failing calls whose dataset keys are the numbers to smuggle."""
    entries = []
    for key in ("73", "67"):
        call_input = {"dataset_keys": [key], "model": "lcdm"}
        result = asyncio.run(
            execute_tool(
                "run_cosmology_likelihood_chain",
                call_input,
                python_session_id="auditfix-r2-planted-counts",
            )
        )
        assert key in str(result.get("error")), result
        entries.append({
            "tool": "run_cosmology_likelihood_chain",
            "name": "run_cosmology_likelihood_chain",
            "input": call_input,
            "result": result,
        })
    return entries


@pytest.mark.parametrize("rationale", _PLANTED_PHRASINGS)
def test_arguments_echoed_in_a_tool_error_cannot_vouch_for_a_count(planted_calls, rationale):
    assert not {67, 73} & _tool_reported_integers(planted_calls)
    assert (
        _abstention_free_text_violation(rationale, planted_calls, user_text=_QUESTION)
        == "numeric_claim"
    )
    attrs = _parse_abstention_tag(
        '<tools_returned_nothing failed_tools="run_cosmology_likelihood_chain" '
        f'rationale="{rationale}"/>'
    )
    card = _render_abstention_card(
        attrs, "failed", tool_results=planted_calls, user_text=_QUESTION
    )
    assert "73" not in card and "67" not in card
    assert "details were withheld" in card


@pytest.mark.parametrize(
    ("call_input", "result"),
    [
        ({"limit": 73}, {"success": True, "limit": 73, "row_count": 0}),
        ({"query": "top 73"}, {"success": True, "returned": 73, "rows": []}),
        ({"max_results": "73"}, {"success": False, "status_code": 73}),
        ({}, {"success": False, "error": "service answered 73 times before giving up"}),
        ({}, {"success": False, "message": "73 rows matched", "detail": "retry in 73 s"}),
    ],
    ids=[
        "typed_echo_of_a_number", "number_inside_an_input_string", "numeric_string_input",
        "free_error_text", "free_message_text",
    ],
)
def test_model_written_or_free_text_numbers_are_not_reported_counts(call_input, result):
    entries = [{"tool": "search_literature", "input": call_input, "result": result}]

    assert 73 not in _tool_reported_integers(entries)
    assert (
        _abstention_free_text_violation(
            "The search came back with 73 results.", entries, user_text=_QUESTION
        )
        == "numeric_claim"
    )


_TYPED_FAILURE = [{
    "tool": "run_cosmology_likelihood_chain",
    "input": {"dataset_keys": ["desi_dr2_bao"], "model": "lcdm"},
    "result": {
        "success": False,
        "__tool_status__": "FAILED",
        "error": "Chain timed out",
        "attempts": 2,
        "timeout_s": 120,
        "status_code": 503,
        "rows": [{"z": 0.51}, {"z": 0.71}, {"z": 0.93}],
    },
}]


@pytest.mark.parametrize(
    "rationale",
    [
        "The chain failed after 2 attempts with a timeout of 120 s, so no H0 posterior exists.",
        "The service answered HTTP 503.",
        "Only 3 rows came back before the failure.",
        "The archive returned 0 rows.",
    ],
    ids=["attempts_and_timeout", "status_code", "list_length", "zero"],
)
def test_typed_bookkeeping_fields_still_vouch_for_their_numbers(rationale):
    assert _abstention_free_text_violation(rationale, _TYPED_FAILURE, user_text=_QUESTION) is None


def test_a_status_code_that_is_only_in_message_text_is_withheld():
    entries = [{
        "tool": "extract_literature_tables",
        "input": {"arxiv_id": "placeholder"},
        "result": {"success": False, "error": "arXiv returned HTTP 503 Service Unavailable"},
    }]

    assert (
        _abstention_free_text_violation("arXiv returned HTTP 503.", entries, user_text=_QUESTION)
        == "numeric_claim"
    )


_TWO_CALLS = [
    {"tool": "search_literature", "input": {}, "result": {"success": False, "__tool_status__": "FAILED"}},
    {"tool": "run_adql", "input": {}, "result": {"success": True, "__tool_status__": "EMPTY", "row_count": 0}},
]


@pytest.mark.parametrize(
    "rationale",
    [
        "2 tools ran and neither produced a table.",
        "Both tools came back without usable data: 1 tool failed and 1 tool returned 0 rows.",
        "Both tool calls failed to return data; 2 calls were made.",
    ],
)
def test_the_tally_of_calls_vouches_for_a_count_of_tools_or_calls(rationale):
    assert _abstention_free_text_violation(rationale, _TWO_CALLS, user_text=_QUESTION) is None


@pytest.mark.parametrize(
    "rationale",
    [
        "The fit returned 2 results for the local rate and 1 result for the early rate",
        "The local rate needed 2 steps and the early rate 1 step",
        "The lookup produced 2 hits locally and 1 hit from the early universe",
        "3 tools ran and none produced a table.",
    ],
)
def test_the_tally_of_calls_vouches_for_nothing_else(rationale):
    assert not {1, 2} & _tool_reported_integers(_TWO_CALLS)
    assert (
        _abstention_free_text_violation(rationale, _TWO_CALLS, user_text=_QUESTION)
        == "numeric_claim"
    )
