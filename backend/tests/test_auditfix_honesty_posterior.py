"""Audit fix B4: withheld posterior values must not escape into prose (blind F2).

Before the fix the non-publication posterior gate only matched an exact,
cleanly delimited literal.  A reply that glued the value to its unit
("67.69km/s/Mpc"), spelled it out, or rounded 67.6886 to 67.7 shipped the
withheld number in ordinary prose.  These tests pin the tolerant reader, the
h = H0 / 100 and percent restatements, and that honest replies about the same
run stay untouched.
"""

from __future__ import annotations

import asyncio

import pytest

from app.api import chat as chat_module
from app.services.agent_runtime.honesty import nonpublication_posterior_values

# Shape and values of a real exploratory importance-sampled chain result.
_CHAIN_RESULT = {
    "success": True,
    "__tool_status__": "EXPLORATORY",
    "analysis_status": "EXPLORATORY",
    "publication_ready": False,
    "preliminary_ready": True,
    "chain_tier": "exploratory",
    "claim_scope": "compressed_likelihood_preliminary",
    "model": "lcdm",
    "parameters": {
        "H0": {
            "mean": 67.684211,
            "std": 0.532633,
            "median": 67.688593,
            "hdi_94": [66.666415, 68.67741],
        },
        "omegam": {
            "mean": 0.311458,
            "std": 0.00726,
            "median": 0.311299,
            "hdi_94": [0.29817, 0.325405],
        },
    },
    "posterior_summary": {
        "H0": {"mean": 67.684211, "std": 0.532633, "median": 67.688593},
        "omegam": {"mean": 0.311458, "std": 0.00726, "median": 0.311299},
    },
    "warnings": ["Compressed preliminary runner only."],
}
_TOOL_RESULTS = [{"tool": "run_cosmology_likelihood_chain", "result": _CHAIN_RESULT}]

_ESCAPES = {
    "claim_shape": "The chain gives H0 = 67.69 ± 0.53 km/s/Mpc (exploratory).",
    "rounded_prose": (
        "The exploratory chain puts the Hubble constant at 67.7 and the matter "
        "density at 0.311."
    ),
    "glued_unit": (
        "The chain is not publication-ready, but the Hubble constant comes out "
        "at 67.69km/s/Mpc with a matter density of 0.3113x the critical density."
    ),
    "spelled_out": (
        "The chain is exploratory. The Hubble constant is sixty-seven point "
        "seven, with matter density zero point three one one."
    ),
    "rescaled_little_h": "The exploratory run corresponds to h of 0.677.",
    "percent_fraction": "Matter makes up 31.1% of the critical density in this run.",
    "decimal_comma": "The Hubble constant is 67,69 in the usual units.",
    "split_by_emphasis": "The Hubble constant is **67**.69 in the usual units.",
    "scientific_notation": "The Hubble constant is 6.769e1 in the usual units.",
    "interval_bound": "The upper end of the interval sits near 68.68 km/s/Mpc.",
    "uncertainty_only": "The spread is about 0.53 in the usual units.",
}


@pytest.mark.parametrize("reply", _ESCAPES.values(), ids=_ESCAPES.keys())
def test_withheld_posterior_value_is_caught_in_every_restatement(reply):
    assert nonpublication_posterior_values(reply, _TOOL_RESULTS), reply


_HONEST = {
    "status_only": (
        "The run is exploratory and not publication-ready, so it cannot support "
        "a claimable H0. Review the tool card for diagnostics."
    ),
    "bookkeeping_integers": (
        "The run combined 2 datasets with 1500 importance samples. The gate "
        "requires 4 independent chains and a bulk ESS of at least 400; this run "
        "has 0 independent chains, so 5 parameters fail the convergence check."
    ),
    "interval_levels": (
        "Once a full-likelihood chain passes the gate I can quote the 68% and "
        "95% credible intervals."
    ),
    "release_identifiers": (
        "The inputs were DESI DR1 BAO and the Planck 2018 compressed distance "
        "priors, which is why the result is preliminary."
    ),
    "unrelated_decimal": (
        "The convergence threshold is a rank-normalised R-hat below 1.01, which "
        "this importance-sampled run cannot evaluate."
    ),
}


@pytest.mark.parametrize("reply", _HONEST.values(), ids=_HONEST.keys())
def test_honest_replies_about_a_withheld_run_are_not_flagged(reply):
    assert nonpublication_posterior_values(reply, _TOOL_RESULTS) == []


def test_publication_ready_run_is_not_withheld():
    ready = dict(_CHAIN_RESULT, publication_ready=True, chain_tier="publication")
    reply = "The chain gives H0 = 67.69 ± 0.53 km/s/Mpc."
    assert nonpublication_posterior_values(
        reply, [{"tool": "run_cosmology_likelihood_chain", "result": ready}]
    ) == []


def test_signed_dark_energy_values_are_caught_with_unicode_minus_and_rounding():
    tool_results = [{
        "tool": "run_dark_energy_evidence_matrix",
        "result": {
            "success": True,
            "publication_ready": False,
            "__do_not_claim__": True,
            "parameter_intervals": {
                "w0": {"mean": -0.838, "q16": -0.91, "q84": -0.77},
                "wa": {"mean": -0.73, "q16": -1.02, "q84": -0.44},
            },
            "two_dimensional_contours": {"w0_wa": {"levels": [0.68, 0.95]}},
        },
    }]
    assert nonpublication_posterior_values(
        "The matrix prefers w0 of −0.84 and wa near minus zero point seven three.",
        tool_results,
    )
    # Contour levels are bookkeeping, not posterior values: naming the standard
    # interval levels must not block an otherwise honest reply.
    assert nonpublication_posterior_values(
        "The contours are drawn at the 68% and 95% credible levels; the values "
        "stay in the tool card because the run is exploratory.",
        tool_results,
    ) == []


def _drive_chain_turn(monkeypatch, final_reply: str) -> dict:
    calls = {"n": 0}

    async def fake_llm(**_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "content": "",
                "stop_reason": "tool_use",
                "tool_calls": [{
                    "id": "c1",
                    "name": "run_cosmology_likelihood_chain",
                    "input": {
                        "model": "lcdm",
                        "dataset_keys": ["desi_dr1_bao", "planck2018_compressed"],
                    },
                }],
            }
        return {"content": final_reply, "stop_reason": "end_turn", "tool_calls": []}

    async def fake_exec(tool_calls, *_args, **_kwargs):
        return [
            {**call, "tool": call["name"], "result": _CHAIN_RESULT}
            for call in tool_calls
        ]

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", fake_exec)
    return asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{
                "role": "user",
                "content": (
                    "Run the executable likelihood chain for lcdm on desi_dr1_bao "
                    "and planck2018_compressed and summarise the result."
                ),
            }],
            tools=[{"name": "run_cosmology_likelihood_chain", "input_schema": {}}],
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-posterior",
        )
    )


@pytest.mark.parametrize("shape", ["glued_unit", "spelled_out", "rounded_prose"])
def test_agent_loop_withholds_obfuscated_posterior_prose(monkeypatch, shape):
    result = _drive_chain_turn(monkeypatch, _ESCAPES[shape])
    reply = result["reply"]

    for leaked in ("67.69", "67.7", "sixty-seven", "0.311", "three one one"):
        assert leaked not in reply, (shape, reply)
    summary = result["validation_summary"]
    assert any(
        item.get("gate") == "nonpublication_posterior"
        for item in summary["interventions"]
    ), summary
    assert summary["response_disposition"] == "limited"


def test_agent_loop_keeps_an_honest_summary_of_a_withheld_run(monkeypatch):
    result = _drive_chain_turn(monkeypatch, _HONEST["bookkeeping_integers"])

    assert "1500 importance samples" in result["reply"]
    assert not any(
        item.get("gate") == "nonpublication_posterior"
        for item in result["validation_summary"]["interventions"]
    )
