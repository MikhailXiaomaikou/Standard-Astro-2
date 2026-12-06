"""Audit fix C5: ``hdi_low_94`` / ``hdi_high_94`` must be a highest-density
interval, not the 3%/97% equal-tailed percentiles.

For a symmetric posterior the two coincide, which is why the mislabel went
unnoticed; for a skewed or prior-truncated posterior (w0, wa, Omega_k, mnu)
they differ and the percentile interval is wider than, and offset from, the
interval the field name promises.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from app.services import cosmology_mcmc, nested_sampling
from app.services.cosmology_likelihoods import sampling


def highest_density_interval(*args, **kwargs):
    # Resolved at call time so the summary tests below still collect (and fail
    # on their own assertions) against a tree that predates the helper.
    return cosmology_mcmc.highest_density_interval(*args, **kwargs)


def _reference_hdi(values: np.ndarray, mass: float) -> tuple[float, float]:
    """Independent brute-force narrowest interval holding ``mass`` of the draws."""
    ordered = np.sort(np.asarray(values, dtype=float))
    span = int(math.floor(mass * ordered.size))
    best = min(range(ordered.size - span), key=lambda i: ordered[i + span] - ordered[i])
    return float(ordered[best]), float(ordered[best + span])


def _skewed_sample(n: int = 20000, seed: int = 11) -> np.ndarray:
    # Exponential: mode at the lower edge, so the true HDI hugs zero while the
    # equal-tailed interval starts at the 3rd percentile.
    return np.random.default_rng(seed).exponential(scale=1.0, size=n)


def test_hdi_is_the_narrowest_interval_not_the_equal_tailed_one() -> None:
    values = _skewed_sample()
    low, high = highest_density_interval(values, 0.94)
    assert (low, high) == pytest.approx(_reference_hdi(values, 0.94), abs=1e-12)
    p_low, p_high = (float(x) for x in np.percentile(values, [3.0, 97.0]))

    assert (high - low) < (p_high - p_low) - 0.3  # materially narrower
    assert low < 0.01 < p_low  # hugs the mode instead of cutting 3% off it
    assert high < p_high
    # Analytic Exp(1) values: HDI = [0, -ln(0.06)], percentiles = [-ln(0.97), -ln(0.03)].
    assert high == pytest.approx(-math.log(0.06), abs=0.08)
    inside = np.mean((values >= low) & (values <= high))
    assert 0.94 <= inside < 0.9405


def test_hdi_matches_the_arviz_convention() -> None:
    az = pytest.importorskip("arviz")
    for n, seed in ((4000, 1), (3999, 2), (137, 3)):
        values = np.random.default_rng(seed).gamma(shape=2.0, scale=1.5, size=n)
        expected = az.hdi(values, hdi_prob=0.94)
        assert highest_density_interval(values, 0.94) == pytest.approx(
            (float(expected[0]), float(expected[1])), abs=1e-12
        )


def test_symmetric_posterior_is_unchanged_within_sampling_noise() -> None:
    values = np.random.default_rng(5).normal(67.4, 0.5, size=40000)
    low, high = highest_density_interval(values, 0.94)
    p_low, p_high = (float(x) for x in np.percentile(values, [3.0, 97.0]))
    assert low == pytest.approx(p_low, abs=0.03)
    assert high == pytest.approx(p_high, abs=0.03)


def test_weighted_hdi_respects_the_weights() -> None:
    values = np.linspace(0.0, 1.0, 2001)
    ones = np.ones_like(values)
    uniform_low, uniform_high = highest_density_interval(values, 0.5, weights=ones)
    assert (uniform_high - uniform_low) == pytest.approx(0.5, abs=2e-3)

    # All of the weight above 0.8: the interval must move there.
    weights = np.where(values >= 0.8, 1.0, 0.0)
    low, high = highest_density_interval(values, 0.94, weights=weights)
    assert low >= 0.8
    assert (high - low) == pytest.approx(0.94 * 0.2, abs=2e-3)

    # Importance weights reproduce the interval of the resampled target.
    rng = np.random.default_rng(9)
    proposal = rng.normal(0.0, 2.0, size=60000)
    log_w = -0.5 * proposal**2 + 0.5 * (proposal / 2.0) ** 2  # target N(0, 1)
    low, high = highest_density_interval(proposal, 0.94, weights=np.exp(log_w))
    assert low == pytest.approx(-1.8808, abs=0.06)
    assert high == pytest.approx(1.8808, abs=0.06)


def test_degenerate_inputs() -> None:
    low, high = highest_density_interval([], 0.94)
    assert math.isnan(low) and math.isnan(high)
    assert highest_density_interval([2.5], 0.94) == (2.5, 2.5)
    # A non-finite draw is not dropped: the interval goes NaN together with
    # the mean and median of the same sample (and as ArviZ reports it).
    for broken in ([1.0, math.nan, 3.0], [1.0, 3.0, math.inf]):
        low, high = highest_density_interval(broken, 0.94)
        assert math.isnan(low) and math.isnan(high)
        low, high = highest_density_interval(broken, 0.94, weights=[1.0, 1.0, 1.0])
        assert math.isnan(low) and math.isnan(high)
    low, high = highest_density_interval([1.0, 2.0], 0.94, weights=[1.0, math.nan])
    assert math.isnan(low) and math.isnan(high)
    with pytest.raises(ValueError):
        highest_density_interval([1.0, 2.0], 1.0)
    with pytest.raises(ValueError):
        highest_density_interval([1.0, 2.0], 0.94, weights=[1.0])


@pytest.mark.parametrize(
    "summarise",
    [sampling._posterior_summary, nested_sampling._posterior_summary],
    ids=["compressed_sampler", "nested_sampler"],
)
def test_posterior_summaries_report_a_true_hdi(summarise) -> None:
    values = _skewed_sample()
    summary = summarise(values)
    low, high = _reference_hdi(values, 0.94)
    p_low, p_high = (float(x) for x in np.percentile(values, [3.0, 97.0]))

    assert summary["hdi_low_94"] == pytest.approx(low, abs=1e-6)
    assert summary["hdi_high_94"] == pytest.approx(high, abs=1e-6)
    # Not the equal-tailed percentiles the fields used to carry.
    assert abs(summary["hdi_low_94"] - p_low) > 0.02
    assert abs(summary["hdi_high_94"] - p_high) > 0.3
    if "hdi_94" in summary:
        assert summary["hdi_94"] == [summary["hdi_low_94"], summary["hdi_high_94"]]


def test_safe_hdi_fallback_is_a_true_hdi_when_arviz_fails() -> None:
    class _BrokenArviz:
        @staticmethod
        def hdi(*args, **kwargs):
            raise RuntimeError("arviz unavailable")

    values = _skewed_sample()
    assert cosmology_mcmc._safe_hdi(values, _BrokenArviz()) == pytest.approx(
        _reference_hdi(values, 0.94), abs=1e-12
    )


@pytest.mark.parametrize("n", [16, 17, 50, 100, 101, 250, 1000])
@pytest.mark.parametrize("mass", [0.5, 0.68, 0.94])
def test_uniform_weights_reproduce_the_unweighted_interval(n, mass) -> None:
    # One convention for both forms. With mass * n an integer (n=100,
    # mass=0.94) the weighted path used to enclose one draw fewer.
    values = np.random.default_rng(n).normal(size=n)

    unweighted = highest_density_interval(values, mass)
    weighted = highest_density_interval(values, mass, weights=np.full(n, 0.37))

    assert weighted == unweighted


def test_small_sample_interval_is_the_full_range_by_convention() -> None:
    values = np.arange(16, dtype=float)
    assert highest_density_interval(values, 0.94) == (0.0, 15.0)
