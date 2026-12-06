"""Audit fix C8: an emcee ESS derived from an unreliable autocorrelation time
must not be reported as measured or satisfy any ESS floor.

``_run_emcee_chain`` calls ``get_autocorr_time(quiet=True)``. With ``quiet``
emcee only warns when the chain is shorter than 50 integrated autocorrelation
times (its own reliability criterion, ``tol=50``) and still returns tau, so the
runner turned an estimate emcee itself rejects into ``proposal_ess`` and
compared it with the 100/400 floors.

Contract pinned here: such a chain carries the gate reason
``emcee_autocorr_time_unreliable``, reports ``proposal_ess``/``ess_bulk`` as
``None`` (the raw number survives only as ``ess_estimate_unreliable``), can
reach at most the pre-existing "convergence unverified -> exploratory" tier,
and stays blocked when even its optimistic estimate is below the exploratory
floor. No floor is lowered; chains with a reliable tau are unaffected.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

import app.services.cosmology_likelihoods as cl
from app.services.cosmology_likelihoods import sampling

_REASON = "emcee_autocorr_time_unreliable"


def _unreliable(estimate: float, *, tau: float = 85.8, steps: int = 1500) -> float:
    return sampling._UnreliableEmceeEss(estimate, tau_max=tau, post_burn_steps=steps)


def _run_with_fakes(monkeypatch, *, importance_ess: float, emcee_ess: float) -> dict:
    """ΛCDM BAO+CC fit whose importance and emcee ESS values are substituted.

    The posterior draws are the real importance draws on both paths, so every
    other gate input (data fidelity, priors, likelihood validity) is genuine.
    """
    real_importance = cl._draw_importance_posterior
    captured: dict = {}

    def fake_importance(*args, **kwargs):
        samples, best_chi2, _ess, draws, errors = real_importance(*args, **kwargs)
        captured["draws"] = (samples, best_chi2, errors)
        return samples, best_chi2, importance_ess, draws, errors

    def fake_emcee(*args, **kwargs):
        samples, best_chi2, errors = captured["draws"]
        return samples, best_chi2, emcee_ess, int(samples.shape[0]), list(errors)

    monkeypatch.setattr(cl, "_draw_importance_posterior", fake_importance)
    monkeypatch.setattr(cl, "_run_emcee_chain", fake_emcee)
    return cl._run_sampling_likelihood_chain(
        model_key="lcdm",
        entries=[
            cl.get_cosmology_dataset("desi_dr1_bao"),
            cl.get_cosmology_dataset("cosmic_chronometers"),
        ],
        priors=None,
        seed=42,
        sample_count=1500,
        allow_emcee_fallback=True,
    )


def test_reliability_threshold_is_the_emcee_criterion_and_floors_are_unchanged() -> None:
    # emcee.autocorr.integrated_time(tol=50): chain must be >= 50 tau.
    assert sampling.EMCEE_AUTOCORR_MIN_STEPS_PER_TAU == 50.0
    assert sampling._EXPLORATORY_ESS_FLOOR == 100.0
    assert sampling._EMCEE_FALLBACK_ESS_FLOOR == 400.0
    wrapped = _unreliable(559.3)
    assert isinstance(wrapped, float) and float(wrapped) == 559.3
    assert wrapped.steps_per_tau == pytest.approx(1500 / 85.8)


def test_unreliable_estimate_above_every_floor_is_unverified_not_measured(monkeypatch) -> None:
    result = _run_with_fakes(monkeypatch, importance_ess=20.0, emcee_ess=_unreliable(5000.0))

    diagnostics = result["chain_diagnostics"]
    assert result["sampler"] == "compressed_emcee"
    assert diagnostics["ess_source"] == "emcee_autocorr_unreliable"
    # Not reported as a measured ESS anywhere a floor could read it.
    assert diagnostics["proposal_ess"] is None
    assert diagnostics["ess_bulk"] is None
    assert diagnostics["ess_reliable"] is False
    assert diagnostics["ess_estimate_unreliable"] == 5000.0
    assert diagnostics["autocorr_steps_per_tau"] == pytest.approx(1500 / 85.8, abs=1e-3)
    assert diagnostics["autocorr_min_steps_per_tau"] == 50.0
    assert _REASON in result["publication_gate"]["reasons"]
    # 5000 would clear the 400 publication floor if it were trusted.
    assert result["publication_ready"] is False
    assert diagnostics["publication_ready"] is False
    assert result["chain_tier"] == "exploratory"
    assert any("UNVERIFIED" in warning and "50x" in warning for warning in result["warnings"])


def test_unreliable_estimate_below_the_exploratory_floor_stays_blocked(monkeypatch) -> None:
    result = _run_with_fakes(monkeypatch, importance_ess=20.0, emcee_ess=_unreliable(60.0))

    assert result["chain_tier"] == "blocked"
    assert result["__do_not_claim__"] is True
    assert "parameters" not in result and "posterior_summary" not in result
    assert _REASON in result["publication_gate"]["reasons"]
    assert result["chain_diagnostics"]["proposal_ess"] is None


def test_unreliable_emcee_does_not_replace_a_measured_importance_ess(monkeypatch) -> None:
    result = _run_with_fakes(monkeypatch, importance_ess=250.0, emcee_ess=_unreliable(5000.0))

    assert result["sampler"] == "bao_gaussian_importance"  # emcee NOT adopted
    diagnostics = result["chain_diagnostics"]
    assert diagnostics["ess_source"] == "importance_weights"
    assert diagnostics["proposal_ess"] == 250.0
    assert _REASON not in result["publication_gate"]["reasons"]
    assert result["chain_tier"] == "exploratory"


def test_reliable_emcee_estimate_is_still_reported_and_adopted(monkeypatch) -> None:
    result = _run_with_fakes(monkeypatch, importance_ess=20.0, emcee_ess=800.0)

    diagnostics = result["chain_diagnostics"]
    assert result["sampler"] == "compressed_emcee"
    assert diagnostics["ess_source"] == "emcee_autocorr"
    assert diagnostics["proposal_ess"] == 800.0
    assert "ess_reliable" not in diagnostics
    assert "ess_estimate_unreliable" not in diagnostics
    assert _REASON not in result["publication_gate"]["reasons"]
    assert result["chain_tier"] == "exploratory"
    assert "parameters" in result


def test_failed_autocorrelation_channel_is_unchanged(monkeypatch) -> None:
    # Pre-existing contract (2026-06-12): NaN ESS is never adopted over a
    # measured importance ESS.
    result = _run_with_fakes(monkeypatch, importance_ess=250.0, emcee_ess=float("nan"))
    assert result["sampler"] == "bao_gaussian_importance"
    assert result["chain_diagnostics"]["proposal_ess"] == 250.0


def test_live_short_chain_is_flagged_by_the_real_sampler() -> None:
    # wCDM DESI DR1 BAO + Planck distance priors: the importance proposal
    # collapses and the emcee upgrade runs ~1500 post-burn steps at tau ~ 86,
    # i.e. ~17 steps per tau (measured 2026-12; raw estimate ~559, which used
    # to be reported as a measured ESS above the 400 publication floor).
    result = cl.run_likelihood_chain(
        model="wcdm",
        dataset_keys=["desi_dr1_bao", "planck2018_compressed"],
        random_seed=42,
        n_samples=1500,
        allow_emcee_fallback=True,
    )
    diagnostics = result["chain_diagnostics"]
    assert result["sampler"] == "compressed_emcee"
    assert diagnostics["ess_source"] == "emcee_autocorr_unreliable"
    assert diagnostics["autocorr_steps_per_tau"] < 50.0
    assert diagnostics["proposal_ess"] is None and diagnostics["ess_bulk"] is None
    assert math.isfinite(diagnostics["ess_estimate_unreliable"])
    assert _REASON in result["publication_gate"]["reasons"]
    assert result["publication_ready"] is False
    # Audit C12: this is the remedy the blocked importance-only run points to.
    # The posterior is returned at the exploratory tier, never above it.
    assert result["chain_tier"] == "exploratory"
    w = result["parameters"]["w"]
    assert np.isfinite(w["median"]) and -1.4 < w["median"] < -0.7


def test_live_long_enough_chain_keeps_its_measured_ess() -> None:
    # LCDM Union3: measured 2026-12 with a reliable tau (ESS ~2077).
    result = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["union3"],
        random_seed=42,
        n_samples=1500,
        allow_emcee_fallback=True,
    )
    diagnostics = result["chain_diagnostics"]
    assert diagnostics["ess_source"] == "emcee_autocorr"
    assert diagnostics["proposal_ess"] is not None and diagnostics["proposal_ess"] >= 400.0
    assert _REASON not in result["publication_gate"]["reasons"]
    assert result["chain_tier"] == "exploratory"  # flattened ensemble: never publication


# ── Model comparison with an unverified ESS ──────────────────────────────────
# At the current emcee step budget most multi-probe chains are shorter than
# 50 tau, so compute_model_comparison reaches its "convergence is unverified"
# rung for them. That finding must not mask the structural ones (representation
# mismatch, missing likelihood-only MLE attestation), which would keep the pair
# invalid after a longer chain too.

def _fit(model: str, *, ess, axes, tier: str = "exploratory") -> dict:
    return {
        "model": model,
        "chain_tier": tier,
        "chain_diagnostics": {"proposal_ess": ess, "ess_bulk": ess},
        "parameters": {name: {} for name in axes},
        "fit_statistics": {
            "chi2": 10.0 if model == "lcdm" else 9.5,
            "aic": 14.0 if model == "lcdm" else 15.5,
            "bic": 16.0 if model == "lcdm" else 18.5,
            "n_parameters": 2 if model == "lcdm" else 3,
            "chi2_kind": "posterior_draw_minimum",
            "likelihood_only": False,
            "optimizer_converged": False,
        },
    }


def _assert_withheld(comparison: dict) -> None:
    assert comparison["comparison_valid"] is False
    assert comparison["preferred"] == "undetermined"
    assert comparison["__do_not_claim__"] is True
    assert comparison["likelihood_fingerprint"] is None


def test_unverified_ess_does_not_mask_a_missing_mle_attestation() -> None:
    comparison = cl.compute_model_comparison(
        _fit("lcdm", ess=500.0, axes=("H0", "omegam")),
        _fit("wcdm", ess=None, axes=("H0", "omegam", "w")),
    )
    _assert_withheld(comparison)
    warning = comparison["comparison_warning"]
    assert warning.startswith("convergence is unverified (no measurable ESS) for the extended fit(s)")
    assert "In addition, model preference is withheld" in warning
    assert "likelihood-only MLE" in warning


def test_unverified_ess_does_not_mask_a_representation_mismatch() -> None:
    comparison = cl.compute_model_comparison(
        _fit("lcdm", ess=500.0, axes=("H0", "omegam")),
        _fit("wcdm", ess=None, axes=("H0", "omegam", "w", "ombh2")),
    )
    _assert_withheld(comparison)
    warning = comparison["comparison_warning"]
    assert "convergence is unverified" in warning
    assert "sampled axes differ" in warning and "ombh2" in warning


def test_blocked_and_unvetted_inputs_still_short_circuit() -> None:
    blocked = cl.compute_model_comparison(
        _fit("lcdm", ess=500.0, axes=("H0", "omegam")),
        _fit("wcdm", ess=None, axes=("H0", "omegam", "w", "ombh2"), tier="blocked"),
    )
    _assert_withheld(blocked)
    assert "chain_tier='blocked'" in blocked["comparison_warning"]
    assert "In addition" not in blocked["comparison_warning"]

    unvetted = cl.compute_model_comparison(
        _fit("lcdm", ess=500.0, axes=("H0", "omegam")),
        _fit("wcdm", ess=None, axes=("H0", "omegam", "w"), tier="mystery"),
    )
    _assert_withheld(unvetted)
    assert "unvetted" in unvetted["comparison_warning"]
    assert "In addition" not in unvetted["comparison_warning"]


def test_measured_ess_pair_keeps_the_single_structural_warning() -> None:
    comparison = cl.compute_model_comparison(
        _fit("lcdm", ess=500.0, axes=("H0", "omegam")),
        _fit("wcdm", ess=450.0, axes=("H0", "omegam", "w")),
    )
    _assert_withheld(comparison)
    warning = comparison["comparison_warning"]
    assert warning.startswith("model preference is withheld")
    assert "convergence is unverified" not in warning and "In addition" not in warning
