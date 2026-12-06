"""Audit fix C4: provenance pin for the z* fitting-formula coefficient.

``cmb._cmb_distance_priors`` evaluates the Hu & Sugiyama (1996) recombination
redshift fitting formula with a leading g1 coefficient of 0.0738, where the
commonly quoted value is 0.0783. The audit asked for provenance, NOT for a
changed number: the executed Planck-compressed likelihood compares this
formula's (R, l_A) with the Chen-Huang-Wang 2019 Table I means, so the
coefficient has to match the convention under which those priors were derived.

Source note for the expected values used below
----------------------------------------------
* Planck 2018 base-LCDM TT,TE,EE+lowE means: Omega_m = 0.3166, H0 = 67.27,
  Omega_b h^2 = 0.02236 (Planck 2018 results VI, arXiv:1807.06209, Table 2,
  "TT,TE,EE+lowE" column).
* Compressed distance priors from the same chains: R = 1.7502 +- 0.0046,
  l_A = 301.471 +0.089/-0.090 (Chen, Huang & Wang 2019, arXiv:1808.05724,
  Table I, base LCDM). These are the values the registry executes.
* 1.750356 and 301.55442 are this module's own outputs at the Planck mean
  (measured 2026-12 with the 0.0738 coefficient); they are regression pins,
  not literature values.

Neither paper's PDF was re-read for this test (no network access in the audit
environment). It pins the measured self-consistency so that a silent edit of
the coefficient fails loudly; the note in ``cmb.py`` carries the same
"verify against the published PDF" flag.
"""
from __future__ import annotations

import pytest

from app.services.cosmology_likelihoods import cmb

# Planck 2018 VI Table 2, TT,TE,EE+lowE.
_PLANCK18_OMEGA_M = 0.3166
_PLANCK18_H0 = 67.27
_PLANCK18_OMBH2 = 0.02236
# Chen-Huang-Wang 2019 Table I.
_CHW_R, _CHW_R_SIGMA = 1.7502, 0.0046
_CHW_LA, _CHW_LA_SIGMA = 301.471, 0.090

# Stated tolerances of the self-consistency check. Measured offsets are
# +0.03 sigma (R) and +0.93 sigma (l_A). The origin of the residual l_A offset
# has not been established, so the bound is a stated 1.5 sigma rather than one
# tightened around the current value.
_R_TOLERANCE_SIGMA = 0.5
_LA_TOLERANCE_SIGMA = 1.5


def _priors_at_planck_mean() -> tuple[float, float, float]:
    return cmb._cmb_distance_priors(_PLANCK18_OMEGA_M, _PLANCK18_H0, _PLANCK18_OMBH2)


def test_zstar_coefficient_is_a_named_pinned_constant() -> None:
    # Changing this value needs a source-backed re-derivation of the check
    # below, not a matching edit to this assertion.
    assert cmb._ZSTAR_G1_COEFFICIENT == 0.0738


def test_registry_executes_the_cited_table_one_priors() -> None:
    assert cmb._PLANCK18_DP_MEAN[0] == pytest.approx(_CHW_R, abs=1e-12)
    assert cmb._PLANCK18_DP_MEAN[1] == pytest.approx(_CHW_LA, abs=1e-12)
    assert cmb._PLANCK18_DP_SIGMA[0] == pytest.approx(_CHW_R_SIGMA, abs=1e-12)
    assert cmb._PLANCK18_DP_SIGMA[1] == pytest.approx(_CHW_LA_SIGMA, abs=1e-12)


def test_distance_priors_at_planck_mean_reproduce_table_one() -> None:
    big_r, l_a, ombh2 = _priors_at_planck_mean()

    assert ombh2 == pytest.approx(_PLANCK18_OMBH2)
    assert abs(big_r - _CHW_R) <= _R_TOLERANCE_SIGMA * _CHW_R_SIGMA
    assert abs(l_a - _CHW_LA) <= _LA_TOLERANCE_SIGMA * _CHW_LA_SIGMA
    # Regression pins on the module's own output (see the source note).
    assert big_r == pytest.approx(1.750356, abs=2e-6)
    assert l_a == pytest.approx(301.55442, abs=2e-4)


def test_commonly_quoted_coefficient_breaks_the_self_consistency(monkeypatch) -> None:
    """The formula reads the named constant, and 0.0783 is not interchangeable
    with it: at the Planck mean it moves l_A more than 3 sigma from Table I."""
    monkeypatch.setattr(cmb, "_ZSTAR_G1_COEFFICIENT", 0.0783)

    big_r, l_a, _ = _priors_at_planck_mean()

    assert (l_a - _CHW_LA) / _CHW_LA_SIGMA > 3.0
    assert l_a == pytest.approx(301.79379, abs=2e-4)
    # R barely depends on z*, so it cannot discriminate between the two.
    assert abs(big_r - _CHW_R) <= _R_TOLERANCE_SIGMA * _CHW_R_SIGMA
