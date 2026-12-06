"""Audit fix B9: an unreliable emcee ESS is reported as unverified, never as a number.

When an emcee chain is shorter than 50 autocorrelation times the sampler
returns ``ess_source == "emcee_autocorr_unreliable"`` with ``proposal_ess`` and
``ess_bulk`` set to None and keeps the raw figure only under
``ess_estimate_unreliable``.  The research summary explained a null ESS only
for ``autocorr_failed``, so such a cell collapsed to a bare "not claimable".
"""

from __future__ import annotations

from typing import Any

from app.services.agent_runtime.summaries import _research_tool_grounded_summary

_UNVERIFIED = "ESS unverified (chain too short for a reliable autocorrelation estimate)"
_UNRELIABLE_DIAGNOSTICS = {
    # Field names and null pattern as written by cosmology_likelihoods/sampling.py.
    "ess_bulk": None,
    "proposal_ess": None,
    "ess_source": "emcee_autocorr_unreliable",
    "ess_reliable": False,
    "ess_estimate_unreliable": 812.345,
    "autocorr_time_max": 61.2,
    "autocorr_steps_per_tau": 16.3,
    "autocorr_min_steps_per_tau": 50,
    "rhat": None,
    "thresholds": {"ess_min": 400},
}


def _cell(
    label: str,
    diagnostics: dict[str, Any],
    *,
    ready: bool = False,
    reasons: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "label": label,
        "execution_level": "executed" if ready else "executed_not_ready",
        "publication_ready": ready,
        "result": {
            "chain_diagnostics": diagnostics,
            "publication_gate": {"reasons": reasons or []},
            "parameters": {"H0": {"median": 67.4}} if ready else {},
        },
    }


def _summary(*cells: dict[str, Any]) -> str:
    summary = _research_tool_grounded_summary(
        [{"tool": "run_research_matrix", "result": {"success": True, "matrix": list(cells)}}]
    )
    assert summary is not None
    return summary


def test_unreliable_emcee_ess_is_reported_as_unverified():
    summary = _summary(
        _cell(
            "LCDM short chain",
            _UNRELIABLE_DIAGNOSTICS,
            reasons=["emcee_autocorr_time_unreliable"],
        )
    )

    assert f"LCDM short chain · {_UNVERIFIED}" in summary
    assert "publication gate: `emcee_autocorr_time_unreliable`" in summary
    assert "not claimable" in summary
    # The raw estimate is a diagnostic and must not appear anywhere as an ESS.
    assert "812" not in summary


def test_unreliable_source_never_prints_a_number_even_if_one_is_present():
    # Defence in depth: a runner that left a figure in the ESS fields while
    # marking the estimate unreliable must not get that figure printed.
    for extra in ({"proposal_ess": 812.345}, {"ess_bulk": 812}):
        summary = _summary(_cell("LCDM short chain", {**_UNRELIABLE_DIAGNOSTICS, **extra}))
        assert _UNVERIFIED in summary
        assert "812" not in summary

    flagged_only = {
        "proposal_ess": 812.345,
        "ess_bulk": 812,
        "ess_source": "emcee_autocorr",
        "ess_reliable": False,
        "thresholds": {"ess_min": 400},
    }
    summary = _summary(_cell("LCDM short chain", flagged_only))
    assert _UNVERIFIED in summary
    assert "812" not in summary

    ready = _summary(
        _cell("LCDM short chain", {**_UNRELIABLE_DIAGNOSTICS, "proposal_ess": 812.345}, ready=True)
    )
    assert _UNVERIFIED in ready
    assert "812" not in ready


def test_measured_ess_is_still_printed():
    summary = _summary(
        _cell(
            "wCDM measured",
            {
                "ess_bulk": 123,
                "proposal_ess": 123.4,
                "ess_source": "emcee_autocorr",
                "rhat": None,
                "thresholds": {"ess_min": 400},
            },
            reasons=["ess_below_publication_floor"],
        ),
        _cell(
            "LCDM ready",
            {"ess_bulk": 2150, "proposal_ess": 2150.5, "ess_source": "importance_weights"},
            ready=True,
        ),
    )

    assert "wCDM measured · ESS 123.4 below threshold 400" in summary
    assert "LCDM ready · H0 median 67.4 · ESS 2150" in summary
    assert "ESS unverified" not in summary


def test_failed_autocorrelation_keeps_its_existing_explanation():
    summary = _summary(
        _cell(
            "LCDM failed autocorr",
            {
                "ess_bulk": None,
                "proposal_ess": None,
                "ess_source": "autocorr_failed",
                "thresholds": {"ess_min": 400},
            },
        )
    )

    assert (
        "LCDM failed autocorr · ESS unavailable (autocorrelation failed; "
        "convergence unverified)"
    ) in summary
