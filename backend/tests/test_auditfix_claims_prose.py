"""Audit A1: parameter values and significances stated in prose are claims.

Before the fix only the "SYMBOL = VALUE" spelling of a cosmological parameter
was extracted, so the same fabricated number written as prose, a list item, a
table cell, bold text, LaTeX or with typographic characters produced no claim
and passed the zero-fabrication gate untouched.  Every rejected form below has
a legitimate twin that must keep passing when a tool produced the value.
"""
from __future__ import annotations

import pytest

from app.services.claim_validator import extract_claims, validate_claims

_CHAIN = [
    {
        "tool": "run_cosmology_likelihood_chain",
        "result": {
            "parameters": {
                "H0": {"median": 67.4, "std": 0.5, "hdi_94": [66.5, 68.3]},
                "omegam": {"median": 0.315, "std": 0.007},
                "sigma8": {"median": 0.811, "std": 0.006},
                "S8": {"median": 0.832, "std": 0.013},
                "w0": {"median": -0.84, "std": 0.06},
                "wa": {"median": -0.75, "std": 0.27},
            },
            "tension": {"n_sigma": 4.2},
        },
    }
]
# A turn whose only tool output carries no parameter value at all.
_NO_VALUES = [
    {"tool": "list_cosmology_datasets", "result": {"datasets": [{"key": "desi_dr2_bao"}]}}
]

_FABRICATED_PROSE = [
    ("prose_is", "The Hubble constant is 67.4 km/s/Mpc.", "cosmology_h0", 67.4),
    ("prose_of", "We find a Hubble constant of 67.4 km/s/Mpc.", "cosmology_h0", 67.4),
    ("prose_roughly", "The fit gives H0 of roughly 67.4.", "cosmology_h0", 67.4),
    ("prose_equals_word", "H0 equals 67.4 km/s/Mpc in this fit.", "cosmology_h0", 67.4),
    ("parenthetical", "The expansion rate today (H0) comes out at 67.4.", "cosmology_h0", 67.4),
    ("matter_density_words", "The matter density parameter is 0.315.", "cosmology_om0", 0.315),
    ("unicode_symbol_prose", "Ωm is about 0.315 for this chain.", "cosmology_om0", 0.315),
    ("bold_value", "**H0**: **67.4** km/s/Mpc", "cosmology_h0", 67.4),
    ("list_item", "- H0: 67.4\n- sigma8: 0.811", "cosmology_sigma8", 0.811),
    ("html_subscript", "H<sub>0</sub> = 67.4 km/s/Mpc", "cosmology_h0", 67.4),
    ("latex", r"$H_0 = 67.4 \pm 0.5\ \mathrm{km\,s^{-1}\,Mpc^{-1}}$", "cosmology_h0", 67.4),
    ("latex_sigma8", r"$\sigma_8 \approx 0.811$", "cosmology_sigma8", 0.811),
    ("unicode_subscript", "H₀ = 67.4 km/s/Mpc", "cosmology_h0", 67.4),
    ("thin_space", "H0 = 67.4 km/s/Mpc", "cosmology_h0", 67.4),
    ("zero_width", "H0 = 6​7.4 km/s/Mpc", "cosmology_h0", 67.4),
    ("fullwidth", "H0 ＝ 67．4 km/s/Mpc", "cosmology_h0", 67.4),
    ("arabic_indic_digits", "H0 = ٦٧.٤ km/s/Mpc", "cosmology_h0", 67.4),
    ("unicode_minus", "The fit prefers w0 = −0.84.", "cosmology_w0", -0.84),
    ("inline_code_value", "The fit gives `H0 = 67.4`.", "cosmology_h0", 67.4),
    ("table_row", "| Parameter | Value |\n|---|---|\n| H0 | 67.4 |\n| Ωm | 0.315 |", "cosmology_h0", 67.4),
    ("table_column", "| Model | H0 | Ωm |\n|---|---|---|\n| ΛCDM | 67.4 | 0.315 |", "cosmology_om0", 0.315),
    ("reverse_form", "We obtain 67.4 km/s/Mpc for the Hubble constant.", "cosmology_h0", 67.4),
    ("list_binding", "H0, Ωm and σ8 are 67.4, 0.315 and 0.811 respectively.", "cosmology_sigma8", 0.811),
]


@pytest.mark.parametrize(
    ("reply", "label", "value"),
    [case[1:] for case in _FABRICATED_PROSE],
    ids=[case[0] for case in _FABRICATED_PROSE],
)
def test_prose_parameter_value_is_extracted_and_blocked(reply, label, value):
    claims = extract_claims(reply)
    assert any(
        claim.label == label and claim.value == pytest.approx(value) for claim in claims
    ), [(claim.label, claim.value) for claim in claims]
    for tool_results in ([], _NO_VALUES):
        result = validate_claims(reply, tool_results)
        assert not result.ok
        assert any(claim.value == pytest.approx(value) for claim in result.uncited)


@pytest.mark.parametrize(
    "reply",
    [case[1] for case in _FABRICATED_PROSE],
    ids=[case[0] for case in _FABRICATED_PROSE],
)
def test_prose_parameter_value_from_a_tool_result_still_passes(reply):
    result = validate_claims(reply, _CHAIN)
    assert result.ok, [(claim.label, claim.value, claim.raw) for claim in result.uncited]


def test_prose_value_cannot_borrow_another_parameters_number():
    # 0.315 is the chain's Ωm; a prose σ8 statement must not be grounded by it.
    result = validate_claims("The clustering amplitude sigma8 is 0.315.", _CHAIN)
    assert not result.ok
    assert [claim.label for claim in result.uncited] == ["cosmology_sigma8"]


_FABRICATED_SIGMA = [
    ("hyphen_sigma", "This is a 4.2-sigma tension with the local value.", 4.2),
    ("latex_sigma", r"The tension reaches $4.2\sigma$.", 4.2),
    ("standard_deviations", "The two values differ by 4.2 standard deviations.", 4.2),
    ("spelled_number", "The discrepancy is a five sigma detection.", 5.0),
    ("bold_sigma", "The tension is **4.2σ**.", 4.2),
]


@pytest.mark.parametrize(
    ("reply", "value"),
    [case[1:] for case in _FABRICATED_SIGMA],
    ids=[case[0] for case in _FABRICATED_SIGMA],
)
def test_significance_spellings_are_extracted_and_blocked(reply, value):
    result = validate_claims(reply, _NO_VALUES)
    assert not result.ok
    assert any(
        claim.label == "significance_sigma" and claim.value == pytest.approx(value)
        for claim in result.uncited
    ), [(claim.label, claim.value) for claim in result.claims]


@pytest.mark.parametrize(
    "reply",
    [
        "This is a 4.2-sigma tension with the local value.",
        r"The tension reaches $4.2\sigma$.",
        "The two values differ by 4.2 standard deviations.",
    ],
)
def test_significance_spellings_from_a_tool_result_still_pass(reply):
    result = validate_claims(reply, _CHAIN)
    assert result.ok, [(claim.label, claim.value) for claim in result.uncited]


@pytest.mark.parametrize(
    "reply",
    [
        "Planck 2018 and DESI DR2 are the two datasets used here.",
        "See Section 3 and Figure 2 for the H0 discussion.",
        "H0 is not determined by my tools.",
        "A flat ΛCDM model assumes w = -1 and Ω_k = 0.",
        "The S8 definition is S8 = σ8 (Ωm/0.3)^0.5.",
        "By definition H0 = 100h km/s/Mpc.",
        "Run `SELECT TOP 10 ra, dec FROM gaiadr3.gaia_source` to fetch rows.",
        # Round-1 review item 3: a top-level `H0 = 67.4` in a fence is now a
        # claim (the reader sees it); call arguments stay interface text.
        "```python\ncosmo = FlatLambdaCDM(H0=67.4, Om0=0.3)\nprint(cosmo)\n```",
        "The 1-sigma contour is shown in blue and the 2-sigma contour in grey.",
        "No tool in this turn returned a value for H0, Ωm or σ8.",
    ],
    ids=[
        "survey_years",
        "section_figure",
        "abstention",
        "definitional_model_values",
        "s8_definition",
        "little_h_definition",
        "inline_sql",
        "python_call_arguments",
        "coverage_contours",
        "bare_parameter_names",
    ],
)
def test_non_claims_stay_non_claims(reply):
    result = validate_claims(reply, _NO_VALUES)
    assert result.ok, [(claim.label, claim.value, claim.raw) for claim in result.uncited]
