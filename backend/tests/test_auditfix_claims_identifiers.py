"""Audit A4: digits inside identifiers are not measurements.

String values in tool results used to be tokenised with a bare float regex,
so "desi_dr2_bao", "planck2018", a registry date, a version, a URL or a file
name each contributed standalone numbers (2, 2018, 12, 4.0, 30 ...) that then
"supported" fabricated significances, counts and redshifts.  Numbers a tool
actually printed or returned as numeric strings must stay claimable.
"""
from __future__ import annotations

import pytest

from app.services.claim_validator import (
    _iter_numeric_values,
    _model_input_numbers,
    validate_claims,
)

_IDENTIFIER_RESULT = {
    "analysis_status": "COMPLETED",
    "datasets": [
        {"key": "desi_dr2_bao", "release": "DR2", "version": "v4.0.2"},
        {"key": "planck2018_compressed", "retrieved": "2026-03-12"},
        {"key": "pantheon_plus_2022", "updated_at": "2026-03-12T10:44:07Z"},
    ],
    "likelihood": "union3_full_30",
    "homepage": "https://data.desi.lbl.gov/public/dr2/bao-6.0/table_12.fits",
    "run_id": "3f2b6c1e-4a5d-4e6f-8a9b-0c1d2e3f4a5b",
    "released": "14 March 2018",
    "host": "NGC 4258",
    "chain_files": ["chain_1.txt", "chain_2.txt", "chain_12.txt"],
}
_IDENTIFIER_TURN = [
    {"tool": "list_cosmology_datasets", "input": {}, "result": _IDENTIFIER_RESULT}
]


def test_identifier_strings_contribute_no_numbers():
    assert set(_iter_numeric_values(_IDENTIFIER_RESULT)) == set()


@pytest.mark.parametrize(
    "reply",
    [
        "The DESI BAO result is in 4.0 sigma tension with the Planck prior.",
        "This is a 6.0σ detection of new physics.",
        "The combined data deviate from the baseline at 12 sigma.",
        "Adding dark energy freedom improves chi-squared by -30.0.",
        "The fit used 2018 supernovae.",
        "The fit used 2026 galaxies.",
        "The source is at z = 2.0.",
        "The sample contains 4258 galaxies.",
    ],
)
def test_identifier_digits_cannot_ground_a_claim(reply):
    result = validate_claims(reply, _IDENTIFIER_TURN)
    assert result.claims, "the probe reply must contain a claim"
    assert not result.ok
    assert result.uncited


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("v_rot = 322.3 km/s", {322.3}),
        ("ESS=45 and R-1=0.008", {45.0, 0.008}),
        ("name,z\nM31,-0.001\nM33,-0.0006", {-0.001, -0.0006}),
        ("67.4", {67.4}),
        ("tension = 4.2 sigma; chi2 = 1034.2", {4.2, 1034.2}),
        ("r_d = 147.09Mpc and a 5σ offset", {147.09, 5.0}),
        ("1.5e-9", {1.5e-9}),
    ],
)
def test_printed_and_numeric_string_values_stay_in_the_universe(text, expected):
    assert set(_iter_numeric_values({"stdout": text})) == expected


def test_stdout_measurement_still_supports_the_reply():
    turn = [
        {
            "tool": "run_python",
            "input": {"code": "print(v)"},
            "result": {"success": True, "stdout": "v_rot = 322.3 km/s\nN = 45 stars\n"},
        }
    ]
    result = validate_claims("The rotation velocity is 322.3 km/s from 45 stars.", turn)
    assert result.ok, [(claim.label, claim.value) for claim in result.uncited]


def test_anti_echo_subtraction_still_reads_identifier_digits_in_inputs():
    # The structural anti-echo keeps the broad tokenisation: a number the
    # model smuggles into an argument string is still subtracted.
    turn = [
        {
            "tool": "audit_published_constraint",
            "input": {"paper_ref": "claimed_h0_73.04_run"},
            "result": {"success": True, "echo": {"measured": 73.04}},
        }
    ]
    assert 73.04 in _model_input_numbers(turn)
    assert not validate_claims("The measured rate is 73.04 km/s/Mpc.", turn).ok
