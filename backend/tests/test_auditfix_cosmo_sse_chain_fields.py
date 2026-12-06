"""The browser stream keeps a chain result's tier, gate reasons and disclosures.

A real in-process chain result is about 26 KB. The stream slimmer kept only
generic diagnostic fields for anything above 8 KB, so the chat card received
no ``chain_tier``, no ``publication_gate`` and no warnings: the reader could
not see why a result was withheld. (Measured 2026-12-04 on DESI DR1 BAO +
Planck 2018 compressed priors, flat LCDM: 26,574 bytes.)
"""

from __future__ import annotations

import json

from app.services.agent_runtime.sse import _slim_tool_result_for_sse

GATE_REASONS = [
    "compressed_or_approximate_likelihood",
    "fewer_than_four_independent_chains",
    "bulk_ess_unavailable",
]


def _dataset(key: str) -> dict:
    return {
        "key": key,
        "display_name": key.upper(),
        "version": "DR1",
        "probe": "bao",
        "status": "external_likelihood",
        "execution_mode": "compressed_gaussian",
        "likelihood_family": "gaussian_bao",
        "source_url": "https://example.org/data",
        # Bulk the registry entry carries and the card does not need.
        "data_products": [{"path": f"file_{i}.txt", "sha256": "a" * 64} for i in range(40)],
    }


def _chain_result() -> dict:
    return {
        "success": True,
        "__tool_status__": "EXPLORATORY",
        "analysis_status": "COMPRESSED_CHAIN_READY",
        "chain_tier": "exploratory",
        "publication_ready": False,
        "publication_gate": {"eligible": False, "reasons": list(GATE_REASONS)},
        "claim_scope": "compressed_likelihood_preliminary",
        "__exploratory_warning__": "Exploratory only. Do not cite.",
        "compressed_likelihood_preliminary": True,
        "preliminary_reasons": ["compressed_or_approximate_likelihood"],
        "warnings": ["Sound horizon not derived: rd is sampled as a free parameter."],
        "sound_horizon_treatment": {"rd_sampled_free": True, "cmb_term_present": True},
        "datasets_not_run": [{"key": "pantheon_plus", "reason": "flag off"}],
        "dataset_keys": ["desi_dr1_bao", "planck2018_compressed"],
        "model": "lcdm",
        "parameters": {"H0": {"median": 67.6, "hdi_low_94": 66.4, "hdi_high_94": 68.9}},
        "chain_diagnostics": {"proposal_ess": 812.4, "ess_source": "importance"},
        "datasets_used": [_dataset("desi_dr1_bao"), _dataset("planck2018_compressed")],
        "provenance": {"cosmology_likelihood": {"note": "x" * 3000}},
    }


def test_fixture_is_large_enough_to_be_slimmed():
    result = _chain_result()

    assert len(json.dumps(result)) > 8000
    assert _slim_tool_result_for_sse(result)["__preview__"] is True


def test_tier_gate_and_disclosures_survive_slimming():
    result = _chain_result()

    slim = _slim_tool_result_for_sse(result)

    assert slim["chain_tier"] == "exploratory"
    assert slim["publication_ready"] is False
    assert slim["publication_gate"]["reasons"] == GATE_REASONS
    assert slim["__exploratory_warning__"] == result["__exploratory_warning__"]
    assert slim["warnings"] == result["warnings"]
    assert slim["sound_horizon_treatment"] == result["sound_horizon_treatment"]
    assert slim["datasets_not_run"] == result["datasets_not_run"]
    assert slim["parameters"] == result["parameters"]
    assert slim["chain_diagnostics"] == result["chain_diagnostics"]


def test_dataset_entries_are_summarised_not_dropped():
    slim = _slim_tool_result_for_sse(_chain_result())

    assert [entry["key"] for entry in slim["datasets_used"]] == ["desi_dr1_bao", "planck2018_compressed"]
    assert "data_products" not in slim["datasets_used"][0]
    assert slim["datasets_used"][0]["version"] == "DR1"


def test_an_oversized_field_is_named_instead_of_silently_removed():
    result = _chain_result()
    result["warnings"] = ["w" * 400 for _ in range(40)]  # about 16 KB

    slim = _slim_tool_result_for_sse(result)

    assert "warnings" not in slim
    assert slim["warnings__preview__"]["truncated"] is True
    assert "warnings" in slim["__stream_omitted__"]
    # The gate itself is ahead of warnings in priority and still arrives.
    assert slim["chain_tier"] == "exploratory"
    assert slim["publication_gate"]["reasons"] == GATE_REASONS


def test_stream_copy_stays_bounded():
    result = _chain_result()
    result["parameters"] = {f"p{i}": {"median": i, "note": "n" * 200} for i in range(200)}
    result["derived_params"] = {f"d{i}": {"median": i, "note": "n" * 200} for i in range(200)}

    slim = _slim_tool_result_for_sse(result)

    assert len(json.dumps(slim, default=str)) < 40_000
    assert slim["chain_tier"] == "exploratory"


def test_matrix_cells_keep_their_tier_and_gate_reasons():
    cell_result = _chain_result()
    matrix = {
        "success": True,
        "analysis_status": "RESEARCH_MATRIX_DIAGNOSTIC",
        "matrix": [{"label": "A", "model": "lcdm", "dataset_keys": ["desi_dr1_bao"], "result": cell_result}],
        "plan_candidates_not_run": [{"kind": "dataset", "key": "kids1000", "reason": "not placed in a cell"}],
        "normalized_inputs": {"models": {"w0wacdm": "w0wa_cdm"}},
        "warnings": ["Requested dataset 'not_a_dataset' was not run: unknown key."],
        "inputs_not_run": [{"kind": "dataset", "key": "not_a_dataset", "reason": "unknown key"}],
    }

    slim = _slim_tool_result_for_sse(matrix)

    cell = slim["matrix"][0]["result"]
    assert cell["chain_tier"] == "exploratory"
    assert cell["publication_gate_reasons"] == GATE_REASONS
    assert slim["inputs_not_run"] == matrix["inputs_not_run"]
    assert slim["plan_candidates_not_run"] == matrix["plan_candidates_not_run"]
    assert slim["normalized_inputs"] == matrix["normalized_inputs"]
    assert slim["warnings"] == matrix["warnings"]


def test_small_results_are_untouched():
    small = {"success": True, "chain_tier": "blocked", "publication_gate": {"reasons": ["x"]}}

    assert _slim_tool_result_for_sse(small) is small
