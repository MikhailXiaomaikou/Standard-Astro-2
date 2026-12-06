"""Audit fixes C2 / C3 / C7: overlap rule and external-sampler tier parity.

C2  ``do_not_combine_with`` was one-sided for seven pairs while the registry
    audit reported the registry clean. Overlap is a symmetric physical fact
    (shared supernovae, a shared SN Ia Hubble-flow rung, the same CCHP TRGB
    programme), so declarations are now mirrored and audited.
C3  The controlled nested sampler and the external Cobaya runner never
    consulted the rule. They now call the same shared helper as the
    in-process sampler and refuse with the same gate reason.
C7  The external Cobaya envelope had no exploratory ESS floor, kept parameter
    summaries on blocked chains and used a different status vocabulary.
"""
from __future__ import annotations

import importlib.util
import pathlib
from unittest.mock import patch

import pytest

import app.services.cosmology_likelihoods as cl
from app.services import cobaya_runner
from app.services.nested_sampling import run_controlled_nested_sampler

_BACKEND = pathlib.Path(__file__).resolve().parents[1]

# The seven pairs the audit found declared in one direction only.
_AUDITED_ONE_SIDED_PAIRS = [
    ("pantheon_plus", "union3"),
    ("pantheon_plus", "shoes_h0_riess22"),
    ("des_sn5yr", "union3"),
    ("pantheon18", "union3"),
    ("trgb_h0_freedman19", "shoes_h0_riess22"),
    ("cchp_h0_freedman24", "trgb_h0_freedman19"),
    ("cchp_h0_freedman24", "shoes_h0_riess22"),
]


def _load_audit_script():
    spec = importlib.util.spec_from_file_location(
        "audit_registry_under_test", _BACKEND / "scripts" / "audit_registry.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _registered_gaussians(keys: list[str]) -> list[dict]:
    blocks = []
    for key in keys:
        spec = cl.get_cosmology_dataset(key).compressed_likelihood
        blocks.append(
            {
                "label": key,
                "dataset_key": key,
                "parameters": list(spec.parameters),
                "mean": list(spec.mean),
                "covariance": [list(row) for row in spec.covariance],
            }
        )
    return blocks


# --------------------------------------------------------------------------- C2


@pytest.mark.parametrize(("left", "right"), _AUDITED_ONE_SIDED_PAIRS)
def test_audited_overlap_pairs_are_declared_in_both_directions(left, right):
    assert right in cl.get_cosmology_dataset(left).do_not_combine_with
    assert left in cl.get_cosmology_dataset(right).do_not_combine_with


def test_every_do_not_combine_declaration_is_reciprocal():
    for key, entry in cl._REGISTRY.items():
        for other in entry.do_not_combine_with:
            assert other in cl._REGISTRY, (key, other)
            assert key in cl._REGISTRY[other].do_not_combine_with, (key, other)
    assert cl.audit_do_not_combine_reciprocity() == []


def test_reciprocity_audit_reports_one_sided_unknown_and_self_references(monkeypatch):
    registry = dict(cl._REGISTRY)
    from dataclasses import replace

    registry["union3"] = replace(registry["union3"], do_not_combine_with=())
    registry["h0licow_h0"] = replace(
        registry["h0licow_h0"], do_not_combine_with=("h0licow_h0", "no_such_dataset")
    )
    import app.services.cosmology_likelihoods.registry as registry_module

    monkeypatch.setattr(registry_module, "_REGISTRY", registry)
    issues = cl.audit_do_not_combine_reciprocity()
    joined = "\n".join(issues)
    assert "des_sn5yr: do_not_combine_with 'union3' is not reciprocal" in joined
    assert "h0licow_h0: do_not_combine_with names itself" in joined
    assert "unregistered dataset 'no_such_dataset'" in joined


def test_audit_registry_script_fails_on_asymmetry(monkeypatch, capsys):
    script = _load_audit_script()
    monkeypatch.setattr("sys.argv", ["audit_registry.py"])
    assert script.main() == 0
    clean = capsys.readouterr().out
    assert '"do_not_combine_issues": []' in clean

    monkeypatch.setattr(
        cl,
        "audit_do_not_combine_reciprocity",
        lambda: ["des_sn5yr: do_not_combine_with 'union3' is not reciprocal"],
    )
    assert script.main() == 1
    assert "is not reciprocal" in capsys.readouterr().out


def test_enforcing_helper_is_symmetric_even_for_a_one_sided_declaration():
    from dataclasses import replace

    declaring = cl.get_cosmology_dataset("des_sn5yr")
    silent = replace(cl.get_cosmology_dataset("union3"), do_not_combine_with=())
    for ordering in ([declaring, silent], [silent, declaring]):
        assert cl._overlapping_dataset_pairs(ordering) == [("des_sn5yr", "union3")]
        assert len(cl._combination_warnings(ordering)) == 1


def test_shared_refusal_helper_reports_pairs_and_passes_clean_selections():
    refusal = cl.dataset_overlap_refusal(
        ["shoes_h0_riess22", "trgb_h0_freedman19", "cchp_h0_freedman24"]
    )
    assert refusal is not None
    assert refusal["reason"] == "overlapping_dataset_combination"
    assert {frozenset(pair) for pair in refusal["overlapping_pairs"]} == {
        frozenset({"shoes_h0_riess22", "trgb_h0_freedman19"}),
        frozenset({"shoes_h0_riess22", "cchp_h0_freedman24"}),
        frozenset({"trgb_h0_freedman19", "cchp_h0_freedman24"}),
    }
    assert len(refusal["warnings"]) == 3
    # Legitimate, independent selections stay unblocked.
    assert cl.dataset_overlap_refusal(["desi_dr2_bao", "planck2018_compressed"]) is None
    assert cl.dataset_overlap_refusal(["shoes_h0_riess22", "megamaser_h0_pesce20"]) is None


# --------------------------------------------------------------------------- C3


def test_nested_sampler_refuses_overlapping_h0_anchors():
    result = run_controlled_nested_sampler(
        parameters=[{"name": "H0", "prior": [50, 90]}],
        likelihoods=_registered_gaussians(
            ["shoes_h0_riess22", "trgb_h0_freedman19", "cchp_h0_freedman24"]
        ),
        random_seed=1,
    )
    assert result["__tool_status__"] == "BLOCKED"
    assert result["chain_tier"] == "blocked"
    assert result["publication_ready"] is False
    assert result["__do_not_claim__"] is True
    assert result["publication_gate"]["reasons"] == ["overlapping_dataset_combination"]
    assert "parameters" not in result
    assert "posterior_summary" not in result
    assert "evidence" not in result
    assert result["likelihoods_used"] == []
    assert any("must not be co-added" in text for text in result["warnings"])
    # Same warning text as the in-process sampler for the same selection.
    in_process = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["shoes_h0_riess22", "trgb_h0_freedman19", "cchp_h0_freedman24"],
        random_seed=1,
        n_samples=500,
    )
    assert "overlapping_dataset_combination" in in_process["publication_gate"]["reasons"]
    assert in_process["chain_tier"] == "blocked"
    assert set(result["warnings"]) <= set(in_process["warnings"])


def test_nested_sampler_still_runs_independent_h0_anchors():
    result = run_controlled_nested_sampler(
        parameters=[{"name": "H0", "prior": [50, 90]}],
        likelihoods=_registered_gaussians(["shoes_h0_riess22", "megamaser_h0_pesce20"]),
        random_seed=1,
    )
    assert result["__tool_status__"] == "PARTIAL"
    assert result["sampler"] == "dynesty_nested"
    assert result["chain_diagnostics"]["scientific_input_eligible"] is True
    assert 70.0 < result["parameters"]["H0"]["mean"] < 76.0


def test_external_cobaya_refuses_overlapping_selection_before_launch():
    entries = [
        cl.get_cosmology_dataset("planck_2018_lensing"),
        cl.get_cosmology_dataset("planck_pr4_lensing"),
    ]
    with patch.object(cobaya_runner, "_run_cobaya_subprocess") as launched:
        result = cobaya_runner.dispatch_external_cobaya(
            model_key="lcdm",
            entries=entries,
            prior_bounds={"H0": (55.0, 80.0)},
            parameter_order=["H0"],
            seed=3,
            sample_count=200,
            sampler="mcmc",
        )
    launched.assert_not_called()
    assert result["error_class"] == "overlapping_dataset_combination"
    assert result["chain_tier"] == "blocked"
    assert result["publication_gate"]["reasons"] == ["overlapping_dataset_combination"]
    assert result["__do_not_claim__"] is True
    assert result["datasets_used"] == []
    assert "parameters" not in result
    assert any("must not be co-added" in text for text in result["warnings"])


# --------------------------------------------------------------------------- C7


def _cobaya_success(*, ess: float | None, n_chains: int, verified: bool = True,
                    n_draws_total: int = 3200) -> dict:
    names = ("H0", "omegam")
    per_parameter = {
        name: {"rhat": 1.002 if ess is not None else None, "ess_bulk": ess}
        for name in names
    }
    return cobaya_runner._runner_success(
        model_key="lcdm",
        entries=[cl.get_cosmology_dataset("spt3g_cmb")],
        seed=5,
        sampler="mcmc",
        summaries={name: {"mean": 1.0, "std": 0.1, "median": 1.0} for name in names},
        diagnostics={
            "overall_status": "insufficient" if n_chains > 1 else "single_chain_only",
            "n_chains": n_chains,
            "n_independent_chains": n_chains,
            "per_parameter": per_parameter,
        },
        chain_meta={"n_draws_total": n_draws_total},
        stdout_tail="",
        data_verification={"hash_verified": verified, "files_sha256": {}, "mismatches": []},
    )


def test_external_chain_below_exploratory_ess_floor_is_blocked_and_redacted():
    result = _cobaya_success(ess=12.0, n_chains=4)
    assert result["chain_tier"] == "blocked"
    assert result["preliminary_ready"] is False
    assert result["publication_ready"] is False
    assert "ess_below_exploratory_floor" in result["publication_gate"]["reasons"]
    assert result["__do_not_claim__"] is True
    assert "parameters" not in result
    assert "posterior_summary" not in result
    assert set(result["redacted_fields"]) == {"parameters", "posterior_summary"}
    assert result["__tool_status__"] == "PARTIAL"
    assert result["analysis_status"] == "PARTIAL"


def test_external_chain_with_too_few_draws_cannot_reach_the_floor():
    # ESS can never exceed the number of draws: a 40-draw single chain is blocked
    # even though no per-parameter ESS could be measured.
    result = _cobaya_success(ess=None, n_chains=1, n_draws_total=40)
    assert result["chain_tier"] == "blocked"
    assert "ess_below_exploratory_floor" in result["publication_gate"]["reasons"]
    assert "parameters" not in result


def test_external_chain_on_unverified_data_is_blocked_and_redacted():
    result = _cobaya_success(ess=900.0, n_chains=4, verified=False)
    assert result["chain_tier"] == "blocked"
    assert "unverified_likelihood_data" in result["publication_gate"]["reasons"]
    assert "parameters" not in result
    assert result["__do_not_claim__"] is True


def test_external_exploratory_chain_keeps_parameters_and_uses_shared_vocabulary():
    result = _cobaya_success(ess=250.0, n_chains=4)
    assert result["chain_tier"] == "exploratory"
    assert result["publication_ready"] is False
    assert result["preliminary_ready"] is True
    assert result["__tool_status__"] == "EXPLORATORY"
    assert result["analysis_status"] == "EXPLORATORY"
    assert "bulk_ess_below_400" in result["publication_gate"]["reasons"]
    assert set(result["parameters"]) == {"H0", "omegam"}
    assert "__exploratory_warning__" in result
    assert result.get("__do_not_claim__") is not True


def test_external_good_chain_is_not_promoted_past_the_existing_gate():
    # A numerically converged external chain without a model-adequacy manifest
    # stays exploratory: the new floor adds reasons and never removes one.
    result = _cobaya_success(ess=1500.0, n_chains=4)
    assert result["publication_gate"]["numerical_eligible"] is True
    assert result["chain_tier"] == "exploratory"
    assert result["publication_ready"] is False


def test_external_failure_envelope_carries_tier_and_reason():
    failure = cobaya_runner._runner_failure(
        model_key="lcdm",
        entries=[cl.get_cosmology_dataset("spt3g_cmb")],
        seed=1,
        error_class="cobaya_subprocess_timeout",
        message="timed out",
    )
    assert failure["chain_tier"] == "blocked"
    assert failure["publication_gate"] == {
        "eligible": False,
        "reasons": ["cobaya_subprocess_timeout"],
    }
    assert failure["analysis_status"] == "EXTERNAL_COBAYA_NOT_RUN"


# ------------------------------------------------- C3: labelling cannot bypass


def _relabelled(keys: list[str], relabel) -> list[dict]:
    blocks = _registered_gaussians(keys)
    return [relabel(dict(block)) for block in blocks]


def _upper_key(block: dict) -> dict:
    block["dataset_key"] = str(block["dataset_key"]).upper()
    return block


def _no_key(block: dict) -> dict:
    block.pop("dataset_key", None)
    return block


@pytest.mark.parametrize("relabel", [_upper_key, _no_key], ids=["other-case-key", "key-omitted"])
def test_nested_sampler_overlap_refusal_does_not_depend_on_the_label(relabel):
    # The registered SH0ES and TRGB Gaussians are do_not_combine_with
    # partners. Sent with an upper-case key, or with the registered values
    # and no key, they used to pass the exact-key check and dynesty ran.
    result = run_controlled_nested_sampler(
        parameters=[{"name": "H0", "prior": [50, 90]}],
        likelihoods=_relabelled(["shoes_h0_riess22", "trgb_h0_freedman19"], relabel),
        random_seed=1,
    )

    assert result["__tool_status__"] == "BLOCKED"
    assert result["chain_tier"] == "blocked"
    assert result["publication_gate"]["reasons"] == ["overlapping_dataset_combination"]
    assert "parameters" not in result and "evidence" not in result
    assert result["likelihoods_used"] == []


def test_nested_sampler_still_runs_relabelled_independent_anchors():
    result = run_controlled_nested_sampler(
        parameters=[{"name": "H0", "prior": [50, 90]}],
        likelihoods=_relabelled(["shoes_h0_riess22", "megamaser_h0_pesce20"], _no_key),
        random_seed=1,
    )

    assert result["__tool_status__"] == "PARTIAL"
    assert result["sampler"] == "dynesty_nested"
