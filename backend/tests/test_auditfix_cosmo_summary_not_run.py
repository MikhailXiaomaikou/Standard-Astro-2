"""Requested inputs that did not run reach the summary and the exported report.

``run_research_matrix`` reports dropped models/datasets in ``inputs_not_run``
and unplaced plan candidates in ``plan_candidates_not_run``. The deterministic
research summary and ``export_research_report`` ignored both, and summarised a
FAILED input-error result as "the research plan and matrix have been built".
A do-not-claim matrix also lost the "ESS unverified" note (its diagnostics are
deliberately blanked), and a gate-reason list longer than four hid
``emcee_autocorr_time_unreliable`` behind "+N more".
"""
from __future__ import annotations

from app.services.agent_runtime.summaries import (
    _gate_reasons_for_summary,
    _research_tool_grounded_summary,
)
from app.services.research_program import export_research_report

NOT_RUN = [
    {"kind": "dataset", "key": "bogus_key", "reason": "not a registered dataset"},
    {"kind": "model", "key": "nope", "reason": "not a supported model family"},
    {
        "kind": "dataset",
        "key": "union3",
        "reason": "no matrix cell containing it was numerically run (see cell warnings)",
    },
]
CANDIDATES = [{"key": "des_sn5yr", "reason": "not placed in any matrix cell"}]


def _matrix(**overrides) -> dict:
    cell = {
        "label": "LCDM BAO+CMB",
        "model": "lcdm",
        "dataset_keys": ["desi_dr2_bao"],
        "publication_ready": False,
        "execution_level": "executed_not_ready",
        "result": {
            "chain_diagnostics": {
                "ess_source": "emcee_autocorr_unreliable",
                "proposal_ess": None,
                "ess_estimate_unreliable": 1234.5,
                "rhat": 1.004,
            },
            "publication_gate": {
                "reasons": [
                    "compressed_likelihood",
                    "off_anchor_model",
                    "single_seed",
                    "short_chain",
                    "few_walkers",
                    "emcee_autocorr_time_unreliable",
                ]
            },
        },
    }
    matrix = {
        "success": True,
        "__tool_status__": "PARTIAL",
        "__do_not_claim__": True,
        "matrix": [cell],
        "matrix_size": 1,
        "ready_cells": 0,
        "inputs_not_run": list(NOT_RUN),
        "plan_candidates_not_run": list(CANDIDATES),
    }
    matrix.update(overrides)
    return matrix


def _summary(matrix: dict) -> str:
    text = _research_tool_grounded_summary([{"tool": "run_research_matrix", "result": matrix}])
    assert text is not None
    return text


def test_summary_names_every_requested_input_that_did_not_run() -> None:
    text = _summary(_matrix())

    for record in NOT_RUN:
        assert f"`{record['key']}`" in text
        assert record["reason"] in text
    assert "Requested but NOT run" in text
    assert "`des_sn5yr`" in text and "not placed in any matrix cell" in text
    # A partly-run request is not described as fully covered.
    assert "All planned matrix cells that were generated are runnable" not in text


def test_failed_matrix_is_not_summarised_as_built() -> None:
    failed = _matrix(
        success=False,
        __tool_status__="FAILED",
        analysis_status="FAILED",
        error="No requested model is supported: 'nope'",
        matrix=[],
        matrix_size=0,
        inputs_not_run=[NOT_RUN[1]],
        plan_candidates_not_run=[],
    )

    text = _summary(failed)

    assert "The research matrix was NOT run" in text
    assert "No requested model is supported: 'nope'" in text
    assert "have been built" not in text
    assert "All planned matrix cells that were generated are runnable" not in text
    assert "`nope`" in text


def test_unverified_ess_is_disclosed_for_a_do_not_claim_matrix() -> None:
    text = _summary(_matrix())

    assert "ESS unverified (chain too short for a reliable autocorrelation estimate)" in text
    # The reason code that explains it is never folded into "+N more".
    assert "`emcee_autocorr_time_unreliable`" in text
    # The unreliable estimate and the withheld diagnostics stay out.
    assert "1234.5" not in text and "1.004" not in text


def test_priority_gate_reasons_are_never_truncated() -> None:
    reasons = ["a", "b", "c", "d", "e", "emcee_autocorr_time_unreliable"]

    shown, hidden = _gate_reasons_for_summary(reasons)

    assert shown[0] == "emcee_autocorr_time_unreliable"
    assert len(shown) == 4 and hidden == 2
    assert _gate_reasons_for_summary(["a", "b"]) == (["a", "b"], 0)


def test_exported_report_lists_inputs_that_did_not_run() -> None:
    out = export_research_report(
        tool_results=[{"tool": "run_research_matrix", "result": _matrix()}], title="t"
    )

    markdown = out["markdown"]
    failed_section = markdown.split("Failed Attempts", 1)[1].split("Findings", 1)[0]
    for record in NOT_RUN:
        assert f"requested {record['kind']} {record['key']}: not run" in failed_section
    assert "plan candidate dataset des_sn5yr: not run" in failed_section
