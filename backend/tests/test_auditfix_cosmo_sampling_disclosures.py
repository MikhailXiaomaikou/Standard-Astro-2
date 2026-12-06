"""Audit fixes C6, C9, C11 and C12 for the in-process compressed sampler.

C6  rd is sampled as a free flat-prior parameter even in BAO+CMB fits; that
    must be disclosed in a machine-readable field (sampling is unchanged).
C9  A dataset that is not run because its likelihood is env-flag gated must
    name the exact flag in the not-run reason.
C11 The "BAO-only H0/rd" warning must not fire when a compressed CMB term
    (registry probe ``cmb_compressed``) is part of the fit.
C12 A blocked importance-only extended-model chain is the expected fail-closed
    outcome; the block message must name the remedy and the ESS floor must be
    unchanged.
"""
from __future__ import annotations

import pytest

import app.services.cosmology_likelihoods as cl
from app.services.cosmology_likelihoods import sampling

_BAO_ONLY_WARNING = "BAO-only H0 and rd constraints are prior/calibration dependent"
_RD_WARNING = "Sound horizon not derived"


@pytest.fixture(scope="module")
def bao_plus_cmb() -> dict:
    return cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["desi_dr1_bao", "planck2018_compressed"],
        random_seed=42,
        n_samples=1500,
    )


@pytest.fixture(scope="module")
def bao_only() -> dict:
    return cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["desi_dr1_bao"],
        random_seed=42,
        n_samples=1500,
    )


# ── C11 ──────────────────────────────────────────────────────────────────────

def test_registry_marks_the_planck_distance_priors_as_a_primary_cmb_probe() -> None:
    assert cl.get_cosmology_dataset("planck2018_compressed").probe == "cmb_compressed"
    assert {"cmb", "cmb_compressed"} <= set(sampling._PRIMARY_CMB_PROBES)
    # CMB lensing alone does not anchor the acoustic scale.
    assert "cmb_lensing" not in sampling._PRIMARY_CMB_PROBES


def test_bao_plus_compressed_cmb_does_not_get_the_bao_only_warning(bao_plus_cmb) -> None:
    assert not any(_BAO_ONLY_WARNING in warning for warning in bao_plus_cmb["warnings"])


def test_bao_only_fit_keeps_the_bao_only_warning(bao_only) -> None:
    assert any(_BAO_ONLY_WARNING in warning for warning in bao_only["warnings"])


# ── C6 ───────────────────────────────────────────────────────────────────────

def test_free_rd_with_a_cmb_term_is_disclosed_machine_readably(bao_plus_cmb) -> None:
    treatment = bao_plus_cmb["sound_horizon_treatment"]
    assert treatment["rd_sampled_free"] is True
    assert treatment["rd_derived_from_early_universe_parameters"] is False
    assert treatment["cmb_term_present"] is True
    assert treatment["weaker_than_published_joint_analysis"] is True
    assert treatment["rd_prior"] == [130.0, 170.0]
    assert "not computed from ombh2/omch2" in treatment["note"]
    assert any(_RD_WARNING in warning for warning in bao_plus_cmb["warnings"])
    # Disclosure only: rd is still a sampled parameter of the fit.
    assert "rd" in bao_plus_cmb["parameters"]


def test_free_rd_without_a_cmb_term_is_disclosed_without_the_joint_caveat(bao_only) -> None:
    treatment = bao_only["sound_horizon_treatment"]
    assert treatment["rd_sampled_free"] is True
    assert treatment["cmb_term_present"] is False
    assert treatment["weaker_than_published_joint_analysis"] is False
    assert not any(_RD_WARNING in warning for warning in bao_only["warnings"])


def test_fit_without_rd_has_no_sound_horizon_block() -> None:
    result = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["planck2018_compressed"],
        random_seed=42,
        n_samples=1500,
    )
    assert "rd" not in result.get("parameters", {})
    assert "sound_horizon_treatment" not in result
    assert not any(_RD_WARNING in warning for warning in result["warnings"])


# ── C9 ───────────────────────────────────────────────────────────────────────

_GATED = (
    ("pantheon_plus", "PANTHEON_PLUS_EXECUTABLE_KEYS", "PANTHEON_PLUS_FULL_CHI2_ENABLED"),
    ("des_sn5yr", "DES_SN5YR_EXECUTABLE_KEYS", "DES_SN5YR_FULL_CHI2_ENABLED"),
    ("pantheon18", "PANTHEON18_EXECUTABLE_KEYS", "PANTHEON18_FULL_CHI2_ENABLED"),
)


def _result_text(result: dict) -> str:
    parts = [str(result.get("__message_to_model__") or "")]
    parts.extend(str(warning) for warning in result.get("warnings") or [])
    parts.extend(str(reason) for reason in result.get("blocked_reasons") or [])
    return "\n".join(parts)


@pytest.mark.parametrize(("key", "executable_keys", "flag"), _GATED)
def test_gate_flag_helper_names_the_exact_flag(key, executable_keys, flag, monkeypatch) -> None:
    entry = cl.get_cosmology_dataset(key)
    monkeypatch.setattr(cl, executable_keys, frozenset())
    assert cl.dataset_execution_gate_flag(entry) == flag
    notes = cl.execution_gate_notes([entry])
    assert len(notes) == 1 and flag in notes[0] and f"'{key}'" in notes[0]
    monkeypatch.setattr(cl, executable_keys, frozenset({key}))
    assert cl.dataset_execution_gate_flag(entry) is None
    assert cl.execution_gate_notes([entry]) == []


def test_ungated_datasets_have_no_gate_flag() -> None:
    for key in ("desi_dr1_bao", "planck2018_compressed", "union3", "act_dr6_lensing"):
        assert cl.dataset_execution_gate_flag(cl.get_cosmology_dataset(key)) is None


def test_external_cobaya_gate_is_named(monkeypatch) -> None:
    monkeypatch.delenv("EXTERNAL_COBAYA_ENABLED", raising=False)
    entry = cl.get_cosmology_dataset("planck_2018_lowl_TT")
    assert cl.dataset_execution_gate_flag(entry) == "EXTERNAL_COBAYA_ENABLED"
    monkeypatch.setenv("EXTERNAL_COBAYA_ENABLED", "true")
    assert cl.dataset_execution_gate_flag(entry) is None


@pytest.mark.parametrize(("key", "executable_keys", "flag"), _GATED)
def test_mixed_run_reason_names_the_flag_of_the_skipped_dataset(
    key, executable_keys, flag, monkeypatch
) -> None:
    monkeypatch.setattr(cl, executable_keys, frozenset())
    result = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["desi_dr1_bao", key],
        random_seed=42,
        n_samples=1500,
    )
    assert key in {item["key"] for item in result["datasets_not_run"]}
    text = _result_text(result)
    assert flag in text
    assert ".." not in result["__message_to_model__"]


def test_single_gated_dataset_reason_names_the_flag(monkeypatch) -> None:
    monkeypatch.setattr(cl, "PANTHEON_PLUS_EXECUTABLE_KEYS", frozenset())
    result = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["pantheon_plus"],
        random_seed=42,
        n_samples=1500,
    )
    assert result["datasets_used"] == []
    assert "PANTHEON_PLUS_FULL_CHI2_ENABLED" in _result_text(result)


def test_ungated_context_only_dataset_reason_names_no_flag() -> None:
    result = cl.run_likelihood_chain(
        model="lcdm",
        dataset_keys=["desi_dr1_bao", "act_dr6_lensing"],
        random_seed=42,
        n_samples=1500,
    )
    assert "act_dr6_lensing" in {item["key"] for item in result["datasets_not_run"]}
    assert "_ENABLED" not in _result_text(result)


# ── C12 ──────────────────────────────────────────────────────────────────────

def test_blocked_importance_only_wcdm_names_the_remedy_and_keeps_the_floor() -> None:
    result = cl.run_likelihood_chain(
        model="wcdm",
        dataset_keys=["desi_dr1_bao", "planck2018_compressed"],
        random_seed=20260502,
        n_samples=4000,
        allow_emcee_fallback=False,
    )
    ess = result["chain_diagnostics"]["proposal_ess"]
    if ess is None or ess >= 100.0:
        pytest.skip("importance proposal did not collapse for this seed")
    # Fail-closed: a collapsed proposal never yields quotable parameters.
    assert result["chain_tier"] == "blocked"
    assert result["__do_not_claim__"] is True
    assert "parameters" not in result
    message = result["__message_to_model__"]
    assert "below exploratory floor 100" in message
    assert "allow_emcee_fallback=True" in message
    # The remedy is a better sampler, not a lower floor.
    assert sampling._EXPLORATORY_ESS_FLOOR == 100.0
