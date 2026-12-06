"""The chat anchor-comparison tool withholds a tension between dependent anchors.

Source note: ``planck18`` and ``planck18_bao`` are two columns of the same
table (Planck Collaboration VI 2020, A&A 641 A6, Table 2) and carry the same
bibcode in ``cosmology.PRESETS``. Research tasks already refuse that pair; a
direct chat call of ``compare_luminosity_distances`` still printed
``|dH0| / hypot(err, err)`` for it.
"""

from __future__ import annotations

import json
import math

import pytest

from app.services.ai_tools.sample_export import _exec_compare_luminosity_distances
from app.services.cosmology import PRESETS


def _compare(baseline: str, target: str) -> dict:
    return _exec_compare_luminosity_distances(
        {
            "comparison_mode": "h0_anchors",
            "baseline_cosmology": baseline,
            "target_cosmology": target,
        }
    )


@pytest.mark.parametrize(
    "baseline,target", [("planck18", "planck18_bao"), ("planck18_bao", "planck18")]
)
def test_same_publication_anchors_get_no_sigma_separation(baseline, target):
    result = _compare(baseline, target)

    anchor = result["anchor_comparison"]
    assert anchor["anchors_share_publication"] == "2020A&A...641A...6P"
    assert anchor["naive_independent_gaussian_tension_sigma"] is None
    assert anchor["combined_independent_error"] is None
    assert result["display_values"]["naive_independent_gaussian_tension_sigma"] is None
    assert result["display_values"]["naive_independent_gaussian_tension_sigma_1dp"] is None
    # The arithmetic difference of two published values stays reportable.
    expected = PRESETS[target]["H0"] - PRESETS[baseline]["H0"]
    assert anchor["target_minus_baseline_H0_km_s_Mpc"] == pytest.approx(expected, abs=1e-6)
    assert "not independent" in " ".join(result["limitations"])
    assert "do not state one" in result["__message_to_model__"]
    assert "naive separation using independent" not in json.dumps(result["limitations"])


def test_separately_published_anchors_keep_the_labelled_naive_separation():
    result = _compare("planck18", "riess22_shoes")

    anchor = result["anchor_comparison"]
    one, other = PRESETS["planck18"], PRESETS["riess22_shoes"]
    expected = abs(other["H0"] - one["H0"]) / math.hypot(one["H0_err"], other["H0_err"])
    assert anchor["anchors_share_publication"] is None
    assert anchor["naive_independent_gaussian_tension_sigma"] == pytest.approx(expected, abs=1e-6)
    assert result["display_values"]["naive_independent_gaussian_tension_sigma_1dp"] == round(expected, 1)
    assert "naive separation using independent Gaussian errors" in " ".join(result["limitations"])


@pytest.mark.parametrize("mode", ["h0_anchors", "sample"])
def test_unknown_cosmology_name_is_a_structured_refusal(mode):
    result = _exec_compare_luminosity_distances(
        {
            "comparison_mode": mode,
            "baseline_cosmology": "planck18",
            "target_cosmology": "riess22",
        }
    )

    assert result["success"] is False
    assert result["error_class"] == "unknown_cosmology"
    assert result["__do_not_claim__"] is True
    assert "riess22_shoes" in result["error"]
    assert "anchor_comparison" not in result
