"""Audit fix C1: run_research_matrix must run or report every requested input.

Before the fix, ``run_research_matrix(dataset_keys=["desi_dr2_bao",
"sdss_6df_bao", "planck2018_compressed", "not_a_dataset"], models=["lcdm",
"w0wacdm"])`` ran three ΛCDM cells and never mentioned ``sdss_6df_bao``,
``not_a_dataset`` or ``w0wacdm``: unknown model names collapsed to a ΛCDM
default, unknown dataset keys were filtered out, and only the first dataset of
each probe group reached a cell.

Contract pinned here (shared with ``agent_runtime.sse._bounded_inputs_not_run``):
top-level ``inputs_not_run`` is a list of ``{"kind": "dataset"|"model",
"key": <requested string>, "reason": <short English reason>}`` and every item
is mirrored as a human-readable entry in ``warnings``.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services import research_program as rp
from app.services.cosmology_likelihoods import get_cosmology_dataset


def _fake_run_likelihood_chain(calls: list[dict[str, Any]]):
    """Stand-in runner: records the call and, like the real runner, numerically
    includes only the datasets that are executable in-process."""

    def _run(*, model, dataset_keys, **kwargs):  # noqa: ANN001, ANN003
        calls.append({"model": model, "dataset_keys": list(dataset_keys)})
        skipped = set(rp._non_executable_dataset_keys(list(dataset_keys)))
        return {
            "success": True,
            "model": model,
            "publication_ready": False,
            "preliminary_ready": True,
            "chain_tier": "exploratory",
            "publication_gate": {"eligible": False, "reasons": ["test_double"]},
            "datasets_used": [
                get_cosmology_dataset(key).to_dict() for key in dataset_keys if key not in skipped
            ],
            "datasets_not_run": [
                get_cosmology_dataset(key).to_dict() for key in dataset_keys if key in skipped
            ],
            "chain_diagnostics": {"ess_bulk": 500.0},
            "parameters": {},
            "warnings": [],
        }

    return _run


@pytest.fixture()
def calls(monkeypatch) -> list[dict[str, Any]]:
    recorded: list[dict[str, Any]] = []
    monkeypatch.setattr(rp, "run_likelihood_chain", _fake_run_likelihood_chain(recorded))
    monkeypatch.setattr(rp, "compute_model_comparison", lambda *a, **k: None, raising=True)
    return recorded


def _not_run(result: dict[str, Any], kind: str) -> dict[str, str]:
    return {
        item["key"]: item["reason"]
        for item in result["inputs_not_run"]
        if item["kind"] == kind
    }


def _assert_contract(result: dict[str, Any]) -> None:
    assert isinstance(result["inputs_not_run"], list)
    for item in result["inputs_not_run"]:
        assert set(item) == {"kind", "key", "reason"}
        assert item["kind"] in {"dataset", "model"}
        assert item["key"] and item["reason"]
        mirrored = f"Requested {item['kind']} '{item['key']}' was not run: {item['reason']}."
        assert mirrored in result["warnings"]


def _executed(result: dict[str, Any]) -> dict[str, set[str]]:
    """Datasets numerically included, per model."""
    by_model: dict[str, set[str]] = {}
    for cell in result["matrix"]:
        used = (cell.get("result") or {}).get("datasets_used") or []
        by_model.setdefault(str(cell.get("model")), set()).update(
            str(item["key"]) for item in used
        )
    return by_model


def test_model_alias_normalisation_table() -> None:
    assert rp._normalize_model_name("w0wacdm") == "w0wa_cdm"
    assert rp._normalize_model_name("w0waCDM") == "w0wa_cdm"
    assert rp._normalize_model_name("LCDM") == "lcdm"
    assert rp._normalize_model_name("ΛCDM") == "lcdm"
    assert rp._normalize_model_name("Lambda-CDM") == "lcdm"
    assert rp._normalize_model_name("wCDM") == "wcdm"
    assert rp._normalize_model_name("ok_lcdm") == "ok_lcdm"
    # Unknown or ambiguous spellings are reported, never guessed.
    for name in ("not_a_model", "eft_de", "mond", "", "cdm"):
        assert rp._normalize_model_name(name) is None


def test_audit_call_runs_or_reports_every_requested_input(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed", "not_a_dataset"],
        models=["lcdm", "w0wacdm"],
    )

    _assert_contract(result)
    assert _not_run(result, "dataset") == {
        "not_a_dataset": "unknown dataset key (not in the cosmology dataset registry)"
    }
    assert _not_run(result, "model") == {}
    # The alias is accepted and the normalisation is disclosed.
    assert {"kind": "model", "requested": "w0wacdm", "normalized": "w0wa_cdm"} in result[
        "normalized_inputs"
    ]
    assert "Requested model 'w0wacdm' was normalised to 'w0wa_cdm'." in result["warnings"]

    executed = _executed(result)
    requested_valid = {"desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed"}
    # Every valid requested dataset is numerically run, including the second
    # BAO set that the one-per-probe cell builder used to drop.
    assert requested_valid <= set().union(*executed.values())
    # The requested extended model is really run, not relabelled ΛCDM.
    assert requested_valid <= executed["w0wa_cdm"]
    assert {call["model"] for call in calls} == {"lcdm", "w0wa_cdm"}


def test_second_dataset_of_a_probe_gets_its_own_cell_for_lcdm(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed"],
        models=["lcdm"],
    )

    _assert_contract(result)
    assert result["inputs_not_run"] == []
    assert {"desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed"} <= _executed(result)["lcdm"]
    coverage = [cell for cell in result["matrix"] if cell["dataset_keys"] == ["sdss_6df_bao"]]
    assert len(coverage) == 1


def test_unknown_model_is_reported_and_not_replaced_by_lcdm(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao"],
        models=["lcdm", "not_a_model"],
    )

    _assert_contract(result)
    reasons = _not_run(result, "model")
    assert set(reasons) == {"not_a_model"}
    assert reasons["not_a_model"].startswith("unknown model name")
    assert "w0wa_cdm" in reasons["not_a_model"]  # lists the valid choices
    assert {call["model"] for call in calls} == {"lcdm"}


def test_no_valid_model_is_an_explicit_error_without_an_lcdm_run(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "planck2018_compressed"],
        models=["not_a_model", "eft_de"],
    )

    assert calls == []  # nothing was sampled under a substituted default
    assert result["success"] is False
    assert result["__tool_status__"] == "FAILED"
    assert result["error_class"] == "no_valid_model"
    assert "No ΛCDM substitute was run" in result["error"]
    assert result["matrix"] == []
    assert result["__do_not_claim__"] is True
    _assert_contract(result)
    assert set(_not_run(result, "model")) == {"not_a_model", "eft_de"}


def test_no_valid_dataset_is_an_explicit_error_without_a_substitute_run(calls) -> None:
    result = rp.run_research_matrix(
        question="Compare DESI BAO and Planck constraints on H0",
        dataset_keys=["not_a_dataset", "DESI_DR2_BAO"],  # keys are case-sensitive
        models=["lcdm"],
    )

    assert calls == []  # the question-derived datasets are not a substitute
    assert result["success"] is False
    assert result["error_class"] == "no_valid_dataset"
    _assert_contract(result)
    assert set(_not_run(result, "dataset")) == {"not_a_dataset", "DESI_DR2_BAO"}


def test_inapplicable_model_is_an_explicit_error_without_an_lcdm_run(calls) -> None:
    # isotropic_beta is a valid model name, but only for CMB rotation datasets.
    result = rp.run_research_matrix(dataset_keys=["desi_dr2_bao"], models=["isotropic_beta"])

    assert calls == []
    assert result["success"] is False
    assert result["error_class"] == "no_applicable_model"
    assert "No ΛCDM substitute was run" in result["error"]
    _assert_contract(result)
    assert set(_not_run(result, "model")) == {"isotropic_beta"}


def test_question_derived_candidates_left_out_of_the_matrix_are_disclosed(calls) -> None:
    # Sibling of the audit finding on the question-only path: the planner lists
    # the weak-lensing surveys named by an S8 question, but the cell builder
    # only places them next to a BAO set, so they never reached a cell.
    result = rp.run_research_matrix(question="Is there an S8 tension between KiDS and Planck?")

    candidates = result["research_plan"]["candidate_dataset_keys"]
    assert "kids1000_wl" in candidates
    not_run = {item["key"]: item["reason"] for item in result["plan_candidates_not_run"]}
    assert "kids1000_wl" in not_run and not_run["kids1000_wl"]
    assert any(
        "Plan candidate dataset(s)" in warning and "kids1000_wl" in warning
        for warning in result["warnings"]
    )
    # Inferred candidates are not explicit requests.
    assert result["inputs_not_run"] == []
    executed = set().union(*_executed(result).values())
    assert set(candidates) == executed | set(not_run)


def test_fully_covered_question_plan_reports_no_unrun_candidates(calls) -> None:
    result = rp.run_research_matrix(question="Does DESI BAO prefer dynamical dark energy?")

    assert result["plan_candidates_not_run"] == []
    assert result["inputs_not_run"] == []
    assert not any("Plan candidate dataset(s)" in warning for warning in result["warnings"])


def test_explicit_inputs_are_not_overridden_by_the_question_derived_plan(calls) -> None:
    result = rp.run_research_matrix(
        question="Does DESI BAO prefer dynamical dark energy?",
        dataset_keys=["sdss_6df_bao"],
        models=["lcdm"],
    )

    _assert_contract(result)
    assert result["inputs_not_run"] == []
    assert calls and all(call["dataset_keys"] == ["sdss_6df_bao"] for call in calls)
    assert {call["model"] for call in calls} == {"lcdm"}


def test_non_executable_requests_are_reported_with_the_gate_flag(calls, monkeypatch) -> None:
    monkeypatch.delenv("PANTHEON_PLUS_FULL_CHI2_ENABLED", raising=False)
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "pantheon_plus"],
        models=["lcdm", "ok_lcdm"],
    )

    _assert_contract(result)
    dataset_reasons = _not_run(result, "dataset")
    assert set(dataset_reasons) == {"pantheon_plus"}
    assert "PANTHEON_PLUS_FULL_CHI2_ENABLED" in dataset_reasons["pantheon_plus"]
    model_reasons = _not_run(result, "model")
    assert set(model_reasons) == {"ok_lcdm"}
    assert "EXTERNAL_COBAYA_ENABLED" in model_reasons["ok_lcdm"]
    # The executable part of the request still runs.
    assert "desi_dr2_bao" in _executed(result)["lcdm"]
    assert all(call["model"] == "lcdm" for call in calls)


def test_overlapping_requested_datasets_each_run_in_their_own_cell(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr1_bao", "desi_dr2_bao"],
        models=["lcdm"],
    )

    _assert_contract(result)
    assert result["inputs_not_run"] == []
    assert sorted(call["dataset_keys"] for call in calls) == [["desi_dr1_bao"], ["desi_dr2_bao"]]


def test_plan_cell_with_unknown_dataset_is_not_run_on_the_trimmed_subset(calls) -> None:
    plan = {
        "research_question": "BAO plus an unregistered set",
        "candidate_dataset_keys": ["desi_dr2_bao"],
        "model_families": ["lcdm"],
        "proposed_experiment_matrix": [
            {"label": "BAO + mystery", "dataset_keys": ["desi_dr2_bao", "mystery_bao"], "model": "lcdm"},
            {"label": "BAO only", "dataset_keys": ["desi_dr2_bao"], "model": "LCDM"},
        ],
    }
    result = rp.run_research_matrix(research_plan=plan)

    _assert_contract(result)
    assert set(_not_run(result, "dataset")) == {"mystery_bao"}
    # Only the clean cell ran; the mixed cell was not relabelled as BAO-only.
    assert calls == [{"model": "lcdm", "dataset_keys": ["desi_dr2_bao"]}]
    stub = next(cell for cell in result["matrix"] if cell["label"] == "BAO + mystery")
    assert stub["error_class"] == "unknown_dataset_key"
    assert stub["unknown_dataset_keys"] == ["mystery_bao"]
    assert "result" not in stub


def test_supplied_plan_matrix_stands_and_uncovered_explicit_inputs_are_reported(calls) -> None:
    plan = {
        "research_question": "BAO only",
        "candidate_dataset_keys": ["desi_dr2_bao"],
        "model_families": ["lcdm"],
        "proposed_experiment_matrix": [
            {"label": "BAO only", "dataset_keys": ["desi_dr2_bao"], "model": "lcdm"},
        ],
    }
    result = rp.run_research_matrix(
        research_plan=plan,
        dataset_keys=["desi_dr2_bao", "sdss_6df_bao"],
        models=["lcdm", "wcdm"],
    )

    _assert_contract(result)
    assert calls == [{"model": "lcdm", "dataset_keys": ["desi_dr2_bao"]}]
    assert set(_not_run(result, "dataset")) == {"sdss_6df_bao"}
    assert set(_not_run(result, "model")) == {"wcdm"}


def test_rotation_workflow_reports_late_time_inputs_it_cannot_substitute() -> None:
    result = rp.run_research_matrix(
        question="Constrain isotropic cosmic birefringence from CMB EB polarization rotation",
        dataset_keys=["desi_dr2_bao"],
        models=["w0wacdm"],
    )

    _assert_contract(result)
    assert set(_not_run(result, "dataset")) == {"desi_dr2_bao"}
    assert "rotation" in _not_run(result, "dataset")["desi_dr2_bao"]
    assert set(_not_run(result, "model")) == {"w0wacdm"}


def test_clean_request_has_empty_inputs_not_run(calls) -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "planck2018_compressed"],
        models=["lcdm", "wcdm"],
    )

    _assert_contract(result)
    assert result["inputs_not_run"] == []
    assert result["normalized_inputs"] == []
    assert not any("was not run" in warning for warning in result["warnings"])
    executed = _executed(result)
    assert {"desi_dr2_bao", "planck2018_compressed"} <= executed["wcdm"]
    assert {"desi_dr2_bao", "planck2018_compressed"} <= executed["lcdm"]


def test_plan_shape_is_unchanged_for_keyword_derived_plans() -> None:
    # Coverage cells are added only for explicitly requested keys; the plan
    # that plan_research_program stores keeps one representative per probe.
    matrix = rp._proposed_experiment_matrix(["desi_dr2_bao"], ["lcdm"], "BAO only")
    assert matrix == [
        {"label": "BAO only", "dataset_keys": ["desi_dr2_bao"], "model": "lcdm", "baseline_only": False}
    ]
    stock = rp._proposed_experiment_matrix(["desi_dr2_bao", "sdss_6df_bao"], ["lcdm"], "BAO")
    assert all(not cell.get("coverage_cell") for cell in stock)
    covered = rp._proposed_experiment_matrix(
        ["desi_dr2_bao", "sdss_6df_bao"], ["lcdm"], "BAO", cover_all_keys=True
    )
    assert [cell["dataset_keys"] for cell in covered if cell.get("coverage_cell")] == [
        ["sdss_6df_bao"]
    ]


def test_end_to_end_audit_call_with_the_real_runner() -> None:
    result = rp.run_research_matrix(
        dataset_keys=["desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed", "not_a_dataset"],
        models=["lcdm", "w0wacdm"],
        random_seed=7,
        n_samples=1500,
    )

    _assert_contract(result)
    assert [item["key"] for item in result["inputs_not_run"]] == ["not_a_dataset"]
    executed = _executed(result)
    assert {"desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed"} <= executed["w0wa_cdm"]
    assert {"desi_dr2_bao", "sdss_6df_bao", "planck2018_compressed"} <= executed["lcdm"]
    # Reporting inputs never promotes a diagnostic matrix.
    assert result["publication_ready"] is False
    for cell in result["matrix"]:
        assert (cell.get("result") or {}).get("chain_tier") != "publication"
