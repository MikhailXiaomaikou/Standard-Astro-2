"""No sigma between H0 anchors that share data, whatever their bibcodes.

The anchor comparison withheld its independent-Gaussian separation only when
both presets cited one publication. ``freedman21_trgb`` vs ``riess22_shoes``
cite different papers, so the tool returned a sigma and the summary printed
it, although the dataset registry declares the SH0ES and CCHP TRGB anchors
non-independent (reciprocal ``do_not_combine_with``; both ladders end on
overlapping SN Ia samples). The summary also gave no reason when a sigma was
withheld.

Expected values are computed from the citation-pinned presets, not typed in.
"""
from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from app.services.agent_runtime.summaries import _cosmology_tool_grounded_summary
from app.services.ai_tools.sample_export import _exec_compare_luminosity_distances
from app.services.cosmology import PRESET_SHARED_DATA, PRESETS, preset_non_independence
from app.services.cosmology_likelihoods.registry import _REGISTRY
from app.services.research_tasks.contracts import AnchorInputs


def _compare(baseline: str, target: str) -> dict:
    return _exec_compare_luminosity_distances(
        {"baseline_cosmology": baseline, "target_cosmology": target, "comparison_mode": "h0_anchors"}
    )


def _summary(result: dict) -> str:
    text = _cosmology_tool_grounded_summary(
        [{"tool": "compare_luminosity_distances", "result": result}]
    )
    assert text
    return text


@pytest.mark.parametrize(
    ("baseline", "target"),
    [("freedman21_trgb", "riess22_shoes"), ("riess22_shoes", "freedman21_trgb")],
)
def test_ladder_anchors_that_share_supernovae_get_no_sigma(baseline, target) -> None:
    result = _compare(baseline, target)

    anchor = result["anchor_comparison"]
    assert result["success"] is True
    assert anchor["naive_independent_gaussian_tension_sigma"] is None
    assert anchor["combined_independent_error"] is None
    assert "SN Ia" in anchor["anchors_not_independent"]
    assert all(value is None for key, value in result["display_values"].items() if "sigma" in key)
    assert "do not state one" in result["__message_to_model__"]
    # The two published values and their difference are still reported.
    assert anchor["target_minus_baseline_H0_km_s_Mpc"] == pytest.approx(
        PRESETS[target]["H0"] - PRESETS[baseline]["H0"]
    )

    summary = _summary(result)
    assert "σ" not in summary
    assert "not independent measurements" in summary


def test_same_publication_pair_is_explained_in_the_summary() -> None:
    summary = _summary(_compare("planck18", "planck18_bao"))

    assert "σ" not in summary
    assert "not independent measurements" in summary
    assert PRESETS["planck18"]["bibcode"] in summary


def test_independent_anchors_still_report_the_naive_separation() -> None:
    result = _compare("planck18", "riess22_shoes")

    planck, shoes = PRESETS["planck18"], PRESETS["riess22_shoes"]
    expected = abs(shoes["H0"] - planck["H0"]) / math.hypot(shoes["H0_err"], planck["H0_err"])
    anchor = result["anchor_comparison"]
    assert anchor["anchors_not_independent"] is None
    assert anchor["naive_independent_gaussian_tension_sigma"] == pytest.approx(expected, abs=1e-6)
    assert "naive independent-Gaussian separation" in _summary(result)


def test_summary_never_prints_a_sigma_for_a_declared_dependent_pair() -> None:
    # Defence in depth: even a result that carried both fields prints no sigma.
    result = _compare("planck18", "riess22_shoes")
    result["anchor_comparison"]["anchors_not_independent"] = "declared dependent"

    summary = _summary(result)

    assert "σ" not in summary
    assert "declared dependent" in summary


def test_preset_declaration_agrees_with_the_dataset_registry() -> None:
    assert preset_non_independence("riess22_shoes", "freedman21_trgb")
    assert preset_non_independence("freedman21_trgb", "riess22_shoes")
    assert preset_non_independence("planck18", "riess22_shoes") is None
    for members, reason in PRESET_SHARED_DATA:
        assert members <= set(PRESETS) and len(members) == 2 and reason
    # The registry relation the preset declaration mirrors must still exist,
    # in both directions.
    shoes = _REGISTRY["shoes_h0_riess22"]
    trgb_partners = {"trgb_h0_freedman19", "cchp_h0_freedman24"} & set(shoes.do_not_combine_with)
    assert trgb_partners
    for partner in trgb_partners:
        assert "shoes_h0_riess22" in _REGISTRY[partner].do_not_combine_with


def test_research_task_refuses_the_dependent_ladder_pair() -> None:
    with pytest.raises(ValidationError, match="not independent"):
        AnchorInputs(baseline_cosmology="freedman21_trgb", target_cosmology="riess22_shoes")
    # The default, independent pair is unaffected.
    assert AnchorInputs().target_cosmology == "riess22_shoes"
