"""Small disclosure gaps found by the cosmology contract review.

* A FAILED input-error matrix carried no ``normalized_inputs`` /
  ``plan_candidates_not_run`` keys, so consumers had two result shapes.
* A caller-supplied plan cell spelt "Flat LCDM" ran under ``lcdm`` with no
  record of the rewrite (explicit ``models=`` already recorded it).
* The per-parameter ``diagnostic_note`` pointed at
  ``chain_diagnostics.proposal_ess``, which is ``None`` on emcee runs and on
  runs whose ESS estimate is unreliable.
* The ``fit_line_lfr`` description named a tool that no longer exists.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from app.services import research_program as rp
from app.services.ai_tools import line_fitting
from app.services.cosmology_likelihoods import get_cosmology_dataset, sampling


@pytest.fixture()
def calls(monkeypatch) -> list[dict[str, Any]]:
    recorded: list[dict[str, Any]] = []

    def _run(*, model, dataset_keys, **kwargs):  # noqa: ANN001, ANN003
        recorded.append({"model": model, "dataset_keys": list(dataset_keys)})
        return {
            "success": True,
            "model": model,
            "publication_ready": False,
            "preliminary_ready": True,
            "chain_tier": "exploratory",
            "publication_gate": {"eligible": False, "reasons": ["test_double"]},
            "datasets_used": [get_cosmology_dataset(key).to_dict() for key in dataset_keys],
            "datasets_not_run": [],
            "chain_diagnostics": {"ess_bulk": 500.0},
            "parameters": {},
            "warnings": [],
        }

    monkeypatch.setattr(rp, "run_likelihood_chain", _run)
    monkeypatch.setattr(rp, "compute_model_comparison", lambda *a, **k: None, raising=True)
    return recorded


def test_input_error_result_has_the_same_disclosure_keys_as_a_run_matrix(calls) -> None:
    failed = rp.run_research_matrix(dataset_keys=["desi_dr2_bao"], models=["not_a_model"])
    ran = rp.run_research_matrix(dataset_keys=["desi_dr2_bao"], models=["lcdm"])

    assert failed["__tool_status__"] == "FAILED"
    for key in ("inputs_not_run", "normalized_inputs", "plan_candidates_not_run"):
        assert isinstance(failed[key], list), key
        assert key in ran


def test_input_error_keeps_the_normalisations_made_before_it_failed(calls) -> None:
    failed = rp.run_research_matrix(
        dataset_keys=["not_a_dataset"], models=["LCDM"]
    )

    assert failed["__tool_status__"] == "FAILED"
    assert {"kind": "model", "requested": "LCDM", "normalized": "lcdm"} in failed[
        "normalized_inputs"
    ]


def test_plan_cell_model_rewrite_is_recorded(calls) -> None:
    plan = {
        "research_question": "caller-supplied plan",
        "proposed_experiment_matrix": [
            {"label": "BAO only", "model": "Flat LCDM", "dataset_keys": ["desi_dr2_bao"]},
        ],
    }

    result = rp.run_research_matrix(research_plan=plan)

    assert calls and calls[0]["model"] == "lcdm"
    assert {
        "kind": "model",
        "requested": "Flat LCDM",
        "normalized": "lcdm",
    } in result["normalized_inputs"]
    assert "Requested model 'Flat LCDM' was normalised to 'lcdm'." in result["warnings"]


def test_canonical_plan_cell_model_adds_no_normalisation_record(calls) -> None:
    plan = {
        "research_question": "caller-supplied plan",
        "proposed_experiment_matrix": [
            {"label": "BAO only", "model": "lcdm", "dataset_keys": ["desi_dr2_bao"]},
        ],
    }

    result = rp.run_research_matrix(research_plan=plan)

    assert result["normalized_inputs"] == []
    assert not any("was normalised to" in warning for warning in result["warnings"])


def test_parameter_diagnostic_note_does_not_name_a_field_that_can_be_none() -> None:
    rng = np.random.default_rng(7)
    summary = sampling._posterior_summary(rng.normal(67.4, 0.5, size=2000))

    note = summary["diagnostic_note"]
    assert "proposal_ess" not in note
    assert "ess_source" in note and "publication_gate.reasons" in note
    assert summary["ess_bulk"] is None and summary["rhat"] is None


def test_fit_line_lfr_description_names_no_removed_tool() -> None:
    from app.services.ai_tools import TOOLS

    registered = {schema["name"] for schema in TOOLS}
    assert "extract_paper_measurements_with_llm" not in registered
    description = next(
        schema["description"]
        for schema in line_fitting.TOOL_SCHEMAS
        if schema["name"] == "fit_line_lfr"
    )
    assert "extract_paper_measurements_with_llm" not in description
